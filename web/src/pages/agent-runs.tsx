import { notifyError, notifySuccess } from '../components/tips';
import { defineComponent, onBeforeUnmount, onMounted, ref, shallowRef } from 'vue';
import { useAuth } from '../auth';
import { PAGE_SIZE, AccessPagination, shanghaiTime } from '../components/model-access';
import { Badge, Button, DetailLink, ErrorNotice, FilterActions } from '../components/ui';
import { agentRead, agentSave, can, canResource } from '../lib/api';
import { requestKey } from '../lib/request-key';

interface Run {
    id:string; version_id:string; status:string; cancel_requested:boolean; error_code:string;
    created_at:string; deadline_at:string;
}
interface Snapshot extends Run {
    input:{request:string}; steps:{node:string;stage?:string;attempt_id?:string;step_id?:string;status?:number;duration_ms?:number;output:unknown;completed_at:string}[];
    events:{sequence:number;type:string;payload:Record<string,unknown>;created_at:string}[];
    workflow_trace?:{id:string;title:string;layer:number;active:boolean;branch?:string;duration_ms:number}[];
    answer?:string; skipped?:string[]; costs?:{attempt_id:string;status:number;currency:number;cost:string;reserved:string;tokens:number}[];
}
interface VersionCosts {
    tasks:number;succeeded:number;currencies:{currency:number;settled:string;pending:string;
        pending_attempts:number;cost_per_success:string|null}[];
}
interface Version {id:string;version_no:number}
interface Page<T> {items:T[];total:number}
export const states:Record<string,string> = {queued:'排队中',running:'执行中',succeeded:'已完成',failed:'失败',cancelled:'已取消',waiting_approval:'等待审批',waiting_external:'等待执行',reconciling:'结果核验中'};
const eventNames:Record<string,string> = {'run.created':'任务创建','run.started':'开始或接管执行',
    'checkpoint.saved':'状态已保存','step.completed':'步骤完成','run.completed':'任务完成',
    'run.failed':'任务失败','run.cancel_requested':'已请求取消','run.cancelled':'任务已取消'};

import { ProcessSteps,DetailTabs,DetailPageHeader,ExecutionTimeline } from '../components/agent-process';

export const AgentRuns = defineComponent((props:{onSubmitted?:(id:string)=>void;guided?:boolean;agentId:string;onBusy:(busy:boolean)=>void;formal?:boolean;debug?:boolean;conversationId?:string;initialRunId?:string}) => {
    const tab=ref(0),confirming=ref(false);
    const auth=useAuth(), mode=ref<'list'|'submit'|'detail'|'cancel'|'reconcile'>('list');
    const page=ref(1), total=ref(0), status=ref(''), items=ref<Run[]>([]), loading=ref(false), busy=ref(false);
    const error=shallowRef<unknown>(null), detail=ref<Snapshot|null>(null);
    const versionCosts=ref<VersionCosts|null>(null);
    const versions=ref<Version[]>([]), versionPage=ref(1), versionTotal=ref(0), versionId=ref('');
    const input=ref(''), submissionKey=ref(''), attempted=ref(false);
    let controller:AbortController|undefined, mutation:AbortController|undefined, source:EventSource|undefined;
    let alive=true;
    const base=`/${props.agentId}/${props.formal?'runs':'sandbox-runs'}`;
    const runnable=()=>can(auth.user,'agent:run')&&canResource(auth.user,'agent',props.agentId,'run');
    const active=(run:Run)=>['queued','running','waiting_approval','waiting_external'].includes(run.status);
    function stopStream(){source?.close();source=undefined;}
    onBeforeUnmount(()=>{alive=false;controller?.abort();mutation?.abort();stopStream();});

    async function read(operation:(signal:AbortSignal)=>Promise<void>) {
        controller?.abort();const current=new AbortController();controller=current;
        loading.value=true;error.value=null;
        try{await operation(current.signal);}
        catch(failure){if(!current.signal.aborted)error.value=failure;}
        finally{if(!current.signal.aborted)loading.value=false;}
    }
    async function list() {
        stopStream();mode.value='list';detail.value=null;items.value=[];
        await read(async signal=>{
            const result=await agentRead<Page<Run>>(`${base}?page=${page.value}${status.value?`&status=${status.value}`:''}`,signal);
            if(!signal.aborted){items.value=result.items;total.value=result.total;}
        });
    }
    async function choices() {
        if(props.formal){versionId.value='published';return;}
        await read(async signal=>{
            const result=await agentRead<Page<Version>>(`/${props.agentId}/versions?page=${versionPage.value}`,signal);
            if(!signal.aborted){versions.value=result.items;versionTotal.value=result.total;versionId.value=result.items[0]?.id??'';}
        });
    }
    async function create() {
        stopStream();mode.value='submit';versionPage.value=1;input.value='';
        submissionKey.value=requestKey();attempted.value=false;await choices();
    }
    async function show(id:string) {
        stopStream();mode.value='detail';detail.value=null;versionCosts.value=null;
        await read(async signal=>{
            const value=await agentRead<Snapshot>(`${base}/${id}`,signal);
            if(!signal.aborted){detail.value=value;if(active(value))subscribe(id);}
        });
    }
    async function showVersionCosts(versionId:string) {
        await read(async signal=>{
            const costs=await agentRead<VersionCosts>(`${base}/cost-summary?version_id=${encodeURIComponent(versionId)}`,signal);
            if(!signal.aborted)versionCosts.value=costs;
        });
    }
    function subscribe(id:string) {
        const events=new EventSource(`/api/v1/agents${base}/${id}/events`);source=events;
        let failures=0;
        events.onopen=()=>{failures=0;};
        events.addEventListener('run.snapshot',event=>{
            if(source!==events)return;
            try{
                const value=JSON.parse((event as MessageEvent<string>).data) as Snapshot;
                detail.value=value;
                if(!active(value)){
                    stopStream();
                    if(value.status==='succeeded'||value.status==='cancelled') notifySuccess('任务'+states[value.status]);
                    else notifyError('任务'+(states[value.status] ?? '未完成'));
                }
            }catch{stopStream();error.value='任务进度格式异常，请刷新任务。';}
        });
        events.addEventListener('access.revoked',()=>{
            if(source!==events)return;
            stopStream();detail.value=null;items.value=[];error.value='登录、权限或沙箱配置已变化，请重新打开任务。';
        });
        events.onerror=()=>{
            if(source!==events)return;
            if(events.readyState===EventSource.CLOSED||++failures>=3){
                stopStream();error.value='进度连接已断开，请刷新任务；不会重复提交任务。';
            }
        };
    }
    async function submit(event:SubmitEvent) {
        event.preventDefault();if(busy.value)return;
        if(props.guided&&!confirming.value){confirming.value=true;return;}
        attempted.value=true;busy.value=true;props.onBusy(true);error.value=null;
        const current=new AbortController();mutation=current;
        try{
            const result=await agentSave<{id:string}>(base,{...(props.formal?{conversation_id:props.conversationId||'0'}:{version_id:versionId.value}),request:input.value,
                request_key:submissionKey.value},'POST',current.signal);
            if(alive){notifySuccess('任务已提交');if(props.onSubmitted)props.onSubmitted(result.id);else await show(result.id);}
        }catch(failure){if(alive)error.value=failure;}
        finally{if(alive){busy.value=false;props.onBusy(false);}}
    }
    async function cancel() {
        if(busy.value||!detail.value)return;
        busy.value=true;props.onBusy(true);error.value=null;
        const current=new AbortController();mutation=current;
        try{
            const result=await agentSave<Snapshot>(`${base}/${detail.value.id}/cancel`,{},'POST',current.signal);
            if(alive){notifySuccess('取消请求已处理');detail.value=result;mode.value='detail';if(!active(result))stopStream();}
        }catch(failure){if(alive)error.value=failure;}
        finally{if(alive){busy.value=false;props.onBusy(false);}}
    }
    async function reconcile(){
        if(busy.value||!detail.value)return;
        busy.value=true;props.onBusy(true);error.value=null;
        try{const result=await agentSave<Snapshot>(`${base}/${detail.value.id}/reconcile`,{},'POST');
            if(alive){notifySuccess('任务核对完成');stopStream();detail.value=result;mode.value='detail';}}
        catch(failure){if(alive)error.value=failure;}
        finally{if(alive){busy.value=false;props.onBusy(false);}}
    }
    onMounted(()=>void (props.initialRunId?show(props.initialRunId):props.debug&&runnable()?create():list()));
    return ()=><div class="space-y-4 text-sm">
        <p class="text-muted">{props.formal?'正式任务固定当前发布版本，模型用量计入本人预算，业务工具只读。':'沙箱仅验证任务执行与恢复，不调用模型或业务工具。'}离开页面不会取消任务。</p>
        <ErrorNotice error={error.value}/>
        {mode.value==='list'?<>
            {runnable()&&<div class="page-actions flex"><Button disabled={loading.value} onClick={()=>void create()}>新增</Button></div>}
            <form class="system-filter-bar" onReset={event=>{event.preventDefault();status.value='';page.value=1;void list();}} onSubmit={event=>{event.preventDefault();page.value=1;void list();}}>
                {!props.formal&&<label>任务状态<select class="ui-select" value={status.value} onChange={event=>status.value=(event.currentTarget as HTMLSelectElement).value}>
                    <option value="">全部</option>{['queued','running','succeeded','failed','cancelled'].map((name,index)=><option key={name} value={String(index+1)}>{states[name]}</option>)}
                </select></label>}
                <FilterActions disabled={loading.value}/>
            </form>
            <div class="table-scroll"><table class="ui-table"><thead><tr><th>序号</th><th>任务ID</th><th>创建时间</th><th>状态</th></tr></thead>
                <tbody>{items.value.map((run,index)=><tr key={run.id}><td class="table-index">{(page.value-1)*PAGE_SIZE+index+1}</td><td><DetailLink onClick={()=>void show(run.id)}>{run.id}</DetailLink></td><td>{shanghaiTime(run.created_at)}</td>
                    <td class="table-status"><Badge>{run.cancel_requested&&active(run)?'取消处理中':states[run.status]}</Badge></td></tr>)}</tbody></table></div>
            {!items.value.length&&<p role="status">{loading.value?'正在读取…':error.value?'读取失败，请重试':'暂无本人任务'}</p>}
            <AccessPagination page={page.value} total={total.value} loading={loading.value} onPage={value=>{page.value=value;void list();}}/>
        </>:mode.value==='submit'?<form class="space-y-4" onSubmit={submit}>
            <Button type="button" variant="secondary" disabled={busy.value} onClick={()=>void list()}>返回任务列表</Button>
            {props.guided&&<ProcessSteps labels={['选择 Agent','填写任务','确认提交','执行任务']} current={confirming.value?2:1} actions={[undefined,()=>confirming.value=false]}/>}
            <fieldset class="space-y-4" disabled={busy.value||attempted.value||confirming.value}>
                {!props.formal&&<><label class="block">候选版本<select class="ui-select mt-1" required value={versionId.value} onChange={event=>versionId.value=(event.currentTarget as HTMLSelectElement).value}>
                    <option value="">请选择版本</option>{versions.value.map(version=><option key={version.id} value={version.id}>候选 v{version.version_no}</option>)}
                </select></label>
                <AccessPagination page={versionPage.value} total={versionTotal.value} loading={loading.value} onPage={value=>{versionPage.value=value;void choices();}}/></>}
                <label class="block">{props.formal?'任务要求':'沙箱输入'}<textarea class="ui-textarea mt-1" required rows={4} maxlength={8000} value={input.value} onInput={event=>input.value=(event.currentTarget as HTMLTextAreaElement).value}/></label>
            </fieldset>
            {attempted.value&&<p>提交已尝试；重试沿用相同版本、输入和请求号，避免重复创建。修改内容请返回列表后重新创建。</p>}
            <Button type="submit" busy={busy.value} disabled={loading.value||!versionId.value||!input.value.trim()}>{attempted.value?'重试提交':props.guided&&!confirming.value?'下一步':props.formal?'提交Agent任务':'提交沙箱任务'}</Button>
        </form>:mode.value==='cancel'?<>
            <p>确认请求取消此任务？Worker 将停止提交后续结果；已经发生的调用与费用保留。</p>
            <Button busy={busy.value} onClick={()=>void cancel()}>确认取消</Button>
            <Button variant="secondary" disabled={busy.value} onClick={()=>mode.value='detail'}>返回详情</Button>
        </>:mode.value==='reconcile'?<>
            <p>确认关闭结果未知的任务？此操作保留原始费用与事件，不会重新调用模型或工具。仍有未知用量时须先核对费用。</p>
            <Button busy={busy.value} onClick={()=>void reconcile()}>确认关闭未知任务</Button>
            <Button variant="secondary" disabled={busy.value} onClick={()=>mode.value='detail'}>返回详情</Button>
        </>:<>
            {props.formal&&detail.value&&<>
                <DetailPageHeader code={detail.value.id} status={states[detail.value.status]}/>
                <ProcessSteps labels={['创建任务','等待调度','执行分析',...(detail.value.steps.some(s=>s.node==='summary')?['汇总结果']:[]),
                    detail.value.status==='cancelled'?'已取消':detail.value.status==='failed'?'执行失败':'执行完成']}
                    current={detail.value.status==='queued'?1:active(detail.value)||detail.value.status==='reconciling'?2:detail.value.status==='succeeded'?5:detail.value.steps.some(s=>s.node==='summary')?4:3}
                    issue={detail.value.status==='failed'?'failed':detail.value.status==='running'?'running':detail.value.status==='reconciling'?'expired':undefined}
                    actions={[()=>tab.value=0,()=>tab.value=4,()=>tab.value=1,...(detail.value.steps.some(s=>s.node==='summary')?[()=>tab.value=1]:[]),()=>tab.value=0]}/>
                <DetailTabs labels={['任务详情','执行过程','工具调用','费用明细','运行日志']} active={tab.value} select={i=>tab.value=i}/>
            </>}
            <div class="flex flex-wrap gap-2">{!props.initialRunId&&<Button variant="secondary" onClick={()=>void list()}>返回任务列表</Button>}
                {detail.value&&<Button variant="secondary" disabled={loading.value} onClick={()=>void show(detail.value!.id)}>刷新任务</Button>}
                {detail.value&&['queued','running','waiting_approval','waiting_external'].includes(detail.value.status)&&!detail.value.cancel_requested&&runnable()&&<Button variant="secondary" onClick={()=>mode.value='cancel'}>取消任务</Button>}
                {props.formal&&detail.value?.status==='reconciling'&&runnable()&&<Button variant="secondary" onClick={()=>mode.value='reconcile'}>关闭未知结果任务</Button>}
            </div>
            {loading.value?<p role="status">正在读取…</p>:detail.value&&<>
                <p class="break-all">任务：{detail.value.id} · 版本：{detail.value.version_id}</p>
                {props.formal&&<Button variant="secondary" onClick={()=>void showVersionCosts(detail.value!.version_id)}>查看此版本成本</Button>}
                {versionCosts.value&&<section class="space-y-1">
                    <h3>本人正式任务成本</h3>
                    <p>任务 {versionCosts.value.tasks} 项，成功 {versionCosts.value.succeeded} 项</p>
                    {versionCosts.value.currencies.map(row=><p key={row.currency}>
                        {row.currency===1?'CNY':'USD'} 已结算 {row.settled} · 待核对预占 {row.pending}（{row.pending_attempts} 笔）
                        {row.cost_per_success!==null&&` · 每项成功任务 ${row.cost_per_success}`}
                    </p>)}
                    {!versionCosts.value.currencies.length&&<p>暂无模型用量记录。</p>}
                </section>}
                <p role="status">状态：{detail.value.cancel_requested&&active(detail.value)?'取消处理中':states[detail.value.status]} · 截止：{shanghaiTime(detail.value.deadline_at)}</p>
                {detail.value.cancel_requested&&active(detail.value)&&<p>已请求取消，等待 Worker 收尾；Worker 停止时将在恢复运行后处理。</p>}
                {detail.value.error_code&&<p>结果代码：{detail.value.error_code}</p>}
                <div hidden={tab.value!==0}>
                {detail.value.answer&&<section><h3>任务结果</h3><p class="whitespace-pre-wrap break-words">{detail.value.answer}</p></section>}
                </div><div hidden={tab.value!==3}>
                {detail.value.costs?.length? <section><h3>模型用量与成本</h3>{detail.value.costs.map(cost=><p key={cost.attempt_id}>尝试 {cost.attempt_id} · {cost.tokens} tokens · {cost.currency===1?'CNY':'USD'} {cost.cost}{cost.status===1?`（待核验，保留预占 ${cost.reserved}）`:''}</p>)}</section>:null}
                </div><div hidden={tab.value!==0}><details open><summary>任务输入</summary><pre class="whitespace-pre-wrap break-words">{detail.value.input.request}</pre></details></div>
                <div hidden={tab.value!==1&&tab.value!==2}>
                {tab.value===1&&!!detail.value.workflow_trace?.length&&<section class="space-y-2"><h3>工作流执行路径</h3>
                    {[...new Set(detail.value.workflow_trace.map(step=>step.layer))].map(layer=><div key={layer} class="flex flex-wrap items-center gap-2">
                        <strong>第 {layer} 层</strong>{detail.value?.workflow_trace?.filter(step=>step.layer===layer).map(step=>
                            <span key={step.id} class={['rounded border border-line px-3 py-2',step.active?'text-brand':'text-muted']}>
                                {step.id} · {step.title} · {step.active?step.duration_ms+'ms':'跳过'}{step.branch&&(step.branch==='yes'?' · 命中':' · 未命中')}
                            </span>)}
                    </div>)}
                </section>}
                <h3>{tab.value===2?'工具调用':'执行步骤'}</h3>
                {tab.value===2&&!detail.value.steps.some(item=>item.node==='tool')&&<p>暂无工具调用</p>}
                {tab.value===1&&!!detail.value.skipped?.length&&<p>未满足条件，已跳过：{detail.value.skipped.join('、')}</p>}
                {tab.value===1&&!detail.value.steps.length&&<p>暂无已完成步骤</p>}
                {detail.value.steps.filter(item=>tab.value!==2||item.node==='tool').map((item,index)=><div key={item.step_id||item.node} class="border-l-2 border-line py-2 pl-3">
                    <p class="text-brand">第 {index+1} 步 {item.stage}</p>
                    {detail.value?.costs?.filter(c=>c.attempt_id===item.attempt_id).map(c=><p key={c.attempt_id}>{c.tokens} tokens · {c.currency===1?'CNY':'USD'} {c.status===1?'预占 '+c.reserved:c.cost}</p>)}
                    <p>{{facts:'输入处理',summary:'结果汇总',model:'模型调用',tool:'工具查询'}[item.node]||item.node} · {shanghaiTime(item.completed_at)}{item.status?` · ${item.status===2?'已完成':'待确认'} · ${item.duration_ms}ms`:''}</p>{item.output!==null&&<pre class="whitespace-pre-wrap break-all">{JSON.stringify(item.output,null,2)}</pre>}</div>)}
                </div><div hidden={tab.value!==4}><h3>执行事件（最近100条）</h3>
                <ExecutionTimeline entries={detail.value.events.map(item=>shanghaiTime(item.created_at)+' · '+(eventNames[item.type]??item.type)+(item.payload.resumed?'（中断后接管）':''))}/></div>
            </>}
        </>}
    </div>;
}, {name:'AgentRuns',props:['onSubmitted','guided','agentId','onBusy','formal','debug','conversationId','initialRunId']});

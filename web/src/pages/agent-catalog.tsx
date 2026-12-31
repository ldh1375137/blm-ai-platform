import {computed,defineComponent,ref,shallowRef,watch,onBeforeUnmount} from 'vue';
import {useRoute,useRouter,onBeforeRouteLeave,onBeforeRouteUpdate} from 'vue-router';
import {useAuth} from '../auth';
import {agentRead,agentSave,can,canResource} from '../lib/api';
import {AccessPagination,shanghaiTime} from '../components/model-access';
import {Badge,Button,ErrorNotice,FilterActions,Modal,PageHeader,Panel} from '../components/ui';
import {EditorPage} from '../components/editor-page';
import {DetailPageHeader,ProcessSteps,DetailTabs,useAgentMenu} from '../components/agent-process';
import {notifySuccess} from '../components/tips';
import {compareVersions} from './agent-coordination';
import {AgentGovernance} from './agent-governance';

interface CaseResult {
    name:string;run_id:string;passed?:boolean;error_code?:string;
    assertions?:{expected_tools:string[];actual_tools:string[];outcome_matches:boolean};
}
export interface CatalogRow {
    id:string;agent_id:string;name:string;version_no:number;status:number;release:number;
    published_version_id:string;created_at:string;report_id?:string;evaluation_status:number|null;
    evaluated_at?:string;valid_until?:string;results?:{cases:CaseResult[];error_code?:string};
    duration_seconds?:number;
    costs?:{run_id:string;currency:number;amount:string;pending:boolean}[];
    cases?:{name:string;expected_tools:string[];request:string;expected_text:string;expected_error:string}[];
}
interface Choice {id:string;name:string;lock_version:number}
type Page<T>={items:T[];total:number};
const evaluations=['未评测','评测中','评测通过','评测失败','评测失效'];
const releases=['未发布','当前发布','历史版本'];
const versions='/agents/versions', assessments='/agents/evaluations';
export const versionLink=(id:string,section='info')=>({path:versions,query:{record:id,form:'detail',section}});
export const evalLink=(id:string,section='evaluate')=>({path:assessments,query:{record:id,form:'detail',section}});

function SnapshotFields({data}:{data:Record<string,unknown>}){
    const model=data.model as {model_code?:string}|undefined;
    const skills=data.skills as {name?:string;title?:string}[]|undefined;
    const tools=data.tools as {name:string;contract?:{title?:string;description?:string}}[]|undefined;
    return <div class="grid gap-4 py-4 sm:grid-cols-2">
        <label>模型<input class="ui-input" readonly value={model?.model_code||'—'}/></label>
        <label>用途说明<input class="ui-input" readonly value={String(data.description||'—')}/></label>
        <section>引用 Skill（{skills?.length||0}）<div class="flex flex-wrap gap-2 py-2">{skills?.map(s=><Badge>{s.name||s.title||'未记录名称'}</Badge>)}</div></section>
        <section>只读 MCP 工具（{tools?.length||0}）<div class="flex flex-wrap gap-2 py-2">{tools?.map(t=><Badge>{t.contract?.title||t.contract?.description||t.name}</Badge>)}</div></section>
    </div>;
}

export const AgentCatalog=defineComponent(()=>{
    const route=useRoute(),router=useRouter(),auth=useAuth(),menu=useAgentMenu();
    const assessment=computed(()=>route.path===assessments);
    const section=computed(()=>String(route.query.section||''));
    const record=computed(()=>String(route.query.record||''));
    const reports=computed(()=>assessment.value&&(!section.value||section.value==='report'));
    const choosing=computed(()=>['generate','cases','suite'].includes(section.value));
    const rows=ref<CatalogRow[]>([]),choices=ref<Choice[]>([]),total=ref(0),page=ref(1);
    const busy=ref(false),loading=ref(false),error=shallowRef<unknown>(),tab=ref(0);
    const version=ref<Record<string,unknown>>(),baseline=ref<Record<string,unknown>>();
    const candidate=ref<Choice>(),filters=ref(''),base=ref<CatalogRow>();
    const edit=()=>can(auth.user,'agent:edit'),publish=()=>can(auth.user,'agent:publish');
    const evidence=()=>edit()||publish();
    const allowed=(id:string,action:string)=>can(auth.user,'agent:'+action)&&canResource(auth.user,'agent',id,action);
    const go=(path:string,section='',agent='')=>router.push({path,query:{section:section||undefined,agent:agent||undefined}});
    function back(){
        if(section.value==='suite'&&route.query.from)return router.push(evalLink(String(route.query.from)));
        if(section.value==='suite')return go(assessments,'cases');
        if(section.value==='evaluate')return go(assessments,'pick');
        return go(route.path,'',String(route.query.agent||''));
    }
    let controller:AbortController|undefined;
    onBeforeUnmount(()=>controller?.abort());
    onBeforeRouteLeave(()=>!busy.value);
    onBeforeRouteUpdate(()=>!busy.value);
    async function load(next=1){
        controller?.abort();
        const current=controller=new AbortController();
        const read=<T,>(url:string)=>agentRead<T>(url,current.signal);
        loading.value=true;page.value=next;error.value=null;rows.value=[];choices.value=[];total.value=0;
        version.value=baseline.value=undefined;
        try{
            if(assessment.value&&!evidence())return;
            const params=new URLSearchParams(filters.value);
            params.set('page',String(next));
            if(choosing.value){
                if(record.value)choices.value=[await read<Choice>('/'+record.value)];
                else {const data=await read<Page<Choice>>('?'+params);choices.value=data.items;total.value=data.total;}
                return;
            }
            if(route.query.version)params.set('version_id',String(route.query.version));
            if(route.query.agent)params.set('agent_id',String(route.query.agent));
            if(reports.value)params.set('reports','true');
            if(record.value)params.set(reports.value?'report_id':'version_id',record.value);
            const data=await read<Page<CatalogRow>>('/catalog?'+params);
            if(current.signal.aborted)return;
            rows.value=data.items;total.value=data.total;
            const row=data.items[0];
            if(record.value&&row&&!assessment.value){
                const snapshot=async(id:string)=>(await read<{artifact:Record<string,unknown>}>('/'+row.agent_id+'/versions/'+id)).artifact;
                const other=String(route.query.base||row.published_version_id);
                const [value,previous]=await Promise.all([snapshot(row.id),other!=='0'&&other!==row.id?snapshot(other):undefined]);
                if(!current.signal.aborted){version.value=value;baseline.value=previous;}
            }
        }catch(e){if(!current.signal.aborted)error.value=e;}
        finally{if(!current.signal.aborted)loading.value=false;}
    }
    watch(()=>route.fullPath,()=>{tab.value=section.value==='release'?2:section.value==='compare'?1:0;filters.value='';base.value=undefined;void load();},{immediate:true});
    async function generate(item:Choice){
        busy.value=true;error.value=null;
        try{
            const result=await agentSave<{id:string}>('/'+item.id+'/versions',{draft_lock_version:item.lock_version},'POST',controller!.signal);
            candidate.value=undefined;notifySuccess('候选版本已生成');busy.value=false;
            await router.push(versionLink(result.id));
        }catch(e){error.value=e;}finally{busy.value=false;}
    }
    function report(row:CatalogRow){
        const cases=row.results?.cases||[],status=row.evaluation_status??0;
        const done=cases.filter(c=>c.passed!==undefined).length;
        return <>
            <DetailPageHeader code={row.report_id!} status={evaluations[status]} actions={<>
                <Button variant="secondary" onClick={()=>void load()}>刷新</Button>
                {status===2&&menu(versions)&&allowed(row.agent_id,'publish')&&<Button onClick={()=>router.push(versionLink(row.id,'release'))}>前往发布</Button>}
                {status!==1&&edit()&&<Button variant="secondary" onClick={()=>router.push(evalLink(row.id))}>重新评测</Button>}
            </>}/>
            <ProcessSteps labels={['选择版本','确认用例','执行评测','校验结果','生成报告']} current={status===2?5:status===4?4:status===3?3:2}
                issue={status===3?'failed':status===4?'expired':status===1?'running':undefined}
                actions={[menu(versions)?()=>router.push(versionLink(row.id)):undefined,()=>tab.value=1,undefined,()=>tab.value=1,()=>tab.value=0]}/>
            <DetailTabs labels={['评测概况','用例明细','工具调用','费用明细']} active={tab.value} select={i=>tab.value=i}/>
            {tab.value===0?<div class="space-y-3"><p>已检查 {done} / {cases.length}　通过 {cases.filter(c=>c.passed).length}　失败 {cases.filter(c=>c.passed===false).length}</p>
                <p>通过率 {cases.length?Math.round(100*cases.filter(c=>c.passed).length/cases.length)+'%':'—'}　耗时 {row.duration_seconds==null?'—':row.duration_seconds+' 秒'}</p>
                <p>创建时间 {shanghaiTime(row.evaluated_at!)}　有效至 {shanghaiTime(row.valid_until!)}</p><p>{row.results?.error_code}</p></div>:
                tab.value===3?<>{!row.costs?'仅评测发起人可查看费用':!row.costs.length?'暂无模型用量记录':row.costs.map((cost,i)=><p key={i} class="py-2">
                    {cases.find(c=>c.run_id===cost.run_id)?.name} · {cost.currency===1?'CNY':'USD'} {cost.amount}{cost.pending?'（待核对）':''}</p>)}</>:
                cases.map(c=>{const expected=row.cases?.find(x=>x.name===c.name);return <section key={c.name} class="border-b border-line py-3">
                    <strong>{c.name} · {c.passed===undefined?'待完成':c.passed?'通过':'失败'}</strong>
                    {tab.value===1?<><p>{expected?.request}</p><p>预期 {expected?.expected_text||expected?.expected_error}</p>
                        <p>{c.error_code|| (c.assertions?.outcome_matches===false?'结果与预期不符':'')}</p></>:
                        <p>预期工具 {(c.assertions?.expected_tools??expected?.expected_tools)?.join('、')||'无'}　实际请求 {c.assertions?c.assertions.actual_tools.join('、')||'无':c.passed?'与预期一致':'暂无明细'}</p>}
                </section>})}
        </>;
    }
    function detail(row:CatalogRow){
        if(reports.value)return report(row);
        const state=row.evaluation_status,live=row.release===1;
        const run=live&&menu('/agents/tasks')&&allowed(row.agent_id,'run');
        const evaluate=menu(assessments)&&allowed(row.agent_id,'edit');
        const start=()=>router.push({path:'/agents/tasks',query:{form:'new',parent:row.agent_id}});
        const assess=()=>router.push(evalLink(row.id));
        const suite=()=>router.push({path:assessments,query:{...evalLink(row.agent_id,'suite').query,from:row.id}});
        if(assessment.value)return <>
            <ProcessSteps labels={['选择版本','确认用例','执行评测','校验结果','生成报告']} current={1}
                actions={[()=>go(assessments,'pick'),suite]}/>
            <Button variant="secondary" onClick={suite}>维护评测用例</Button>
            <AgentGovernance panel="evaluate" agentId={row.agent_id} version={row} onBusy={v=>busy.value=v}
                onReport={id=>{busy.value=false;void router.push(evalLink(id,'report'));}} onChanged={()=>{busy.value=false;void load();}}/>
        </>;
        return <>
            <DetailPageHeader code={'v'+row.version_no} status={releases[row.release]+' · '+(state===null?'无评测查看权限':evaluations[state])} actions={<>
                {run&&<Button onClick={start}>新增任务</Button>}
                {evaluate&&<Button variant={live?'secondary':undefined} onClick={assess}>执行评测</Button>}
                {!live&&allowed(row.agent_id,'publish')&&<Button onClick={()=>tab.value=2}>{row.release===2?'回滚':'发布'}</Button>}
            </>}/>
            <ProcessSteps labels={['配置 Agent','生成版本','执行评测','正式发布','执行任务']} current={live?4:state===2?3:2}
                issue={live?undefined:state===3?'failed':state===4?'expired':state===1?'running':undefined}
                actions={[menu('/agents')?()=>router.push({path:'/agents',query:{form:'detail',record:row.agent_id}}):undefined,
                    ()=>go(versions,'',row.agent_id),menu(assessments)&&row.report_id?()=>router.push(evalLink(row.report_id!,'report')):evaluate?assess:undefined,
                    allowed(row.agent_id,'publish')&&(live||state===2)?()=>tab.value=2:undefined,run?start:undefined]}/>
            <DetailTabs labels={['版本信息','版本对比',allowed(row.agent_id,'publish')?'发布管理':'',menu(assessments)&&evidence()?'评测记录':'',menu('/agents')?'操作日志':'']}
                active={tab.value} select={i=>i===3?router.push({path:assessments,query:{version:row.id}}):i===4?router.push({path:'/agents',query:{form:'detail',record:row.agent_id,section:'logs'}}):tab.value=i}/>
            {tab.value===0?<><p>生成时间 {shanghaiTime(row.created_at)}</p>
                <p class="my-3 whitespace-pre-wrap">{String(version.value?.instructions||'')}</p>
                {version.value&&<SnapshotFields data={version.value}/>}
                <details><summary>查看固化配置</summary><pre class="whitespace-pre-wrap break-all">{JSON.stringify(version.value,null,2)}</pre></details></>:
                tab.value===1?baseline.value&&version.value?<><p>仅显示差异 · 左侧为基准版本，右侧为当前查看版本</p>{compareVersions(baseline.value,version.value)}</>:<p>请在版本列表中先设定另一个版本为基准。</p>:
                allowed(row.agent_id,'publish')&&<AgentGovernance panel="release" agentId={row.agent_id} version={row} onBusy={v=>busy.value=v} onChanged={()=>{busy.value=false;void load();}}/>}
        </>;
    }
    return ()=>{
        const row=rows.value[0],choice=choices.value[0];
        const title=assessment.value?'评测管理':'版本管理';
        if(record.value)return <EditorPage title={choice?choice.name+' · 评测用例':row?row.name+' · v'+row.version_no+' · '+(reports.value?'评测报告':assessment.value?'新增评测':'版本详情'):title}
            busy={busy.value} onClose={back}><ErrorNotice error={error.value}/>
            {loading.value?'正在读取…':choice?<AgentGovernance panel="suite" agentId={choice.id} version={{id:'0',version_no:0}} onBusy={v=>busy.value=v} onChanged={()=>{busy.value=false;void load();}}/>:
                row?detail(row):'记录不存在或无权查看'}</EditorPage>;
        const pick=section.value==='pick';
        return <>
            <PageHeader title={title} eyebrow="AGENTS" action={edit()&&<Button onClick={()=>go(assessment.value?assessments:versions,assessment.value?'pick':'generate')}>{assessment.value?'新增评测':'生成版本'}</Button>}/>
            <ErrorNotice error={error.value}/>
            <Panel>
            {assessment.value?<DetailTabs labels={['评测任务',edit()?'评测用例':'',edit()?'选择评测版本':'']} active={pick?2:choosing.value?1:0} select={i=>go(assessments,['','cases','pick'][i])}/>:
                <DetailTabs labels={['版本列表',edit()?'选择草稿':'']} active={choosing.value?1:0} select={i=>go(versions,i?'generate':'')}/>}
            {(route.query.agent||route.query.version)&&<Button variant="ghost" onClick={()=>go(route.path,section.value)}>清除关联筛选</Button>}
            <form key={route.fullPath} class="system-filter-bar" onReset={()=>{filters.value='';void go(route.path,section.value);void load();}} onSubmit={event=>{
                event.preventDefault();const query=new URLSearchParams();new FormData(event.currentTarget as HTMLFormElement).forEach((v,k)=>{if(String(v).trim())query.set(k,String(v).trim());});
                filters.value=query.toString();void load();
            }}>
                <label>Agent 名称<input class="ui-input" name="name" maxlength={100}/></label>
                {!choosing.value&&<><label>版本号<input class="ui-input" name="version_no" type="number" min={1}/></label>
                    {evidence()&&<label>评测状态<select class="ui-select" name="status"><option value="">全部</option>{evaluations.map((s,i)=>(i||!reports.value)?<option value={i}>{s}</option>:null)}</select></label>}
                    {!reports.value&&<label>发布状态<select class="ui-select" name="release"><option value="">全部</option>{releases.map((s,i)=><option value={i}>{s}</option>)}</select></label>}</>}
                <FilterActions disabled={loading.value}/>
            </form>
            <div class="table-scroll"><table class="ui-table">
                <thead><tr><th>序号</th>{reports.value&&<th>评测编号</th>}<th>Agent 名称</th>
                    {!choosing.value&&<><th>版本</th><th>{reports.value?'评测时间':'生成时间'}</th><th>评测状态</th><th>{reports.value?'通过 / 总数':'发布状态'}</th></>}<th>操作</th></tr></thead>
                <tbody>{choosing.value?choices.value.map((item,i)=><tr key={item.id}><td>{(page.value-1)*10+i+1}</td><td>{item.name}</td>
                    <td><Button variant="ghost" disabled={!allowed(item.id,'edit')} onClick={()=>assessment.value?router.push(evalLink(item.id,'suite')):candidate.value=item}>{assessment.value?'维护评测用例':'生成版本'}</Button></td></tr>):
                rows.value.map((r,i)=><tr key={reports.value?r.report_id:r.id}><td>{(page.value-1)*10+i+1}</td>{reports.value&&<td>{r.report_id}</td>}
                    <td><Button variant="ghost" onClick={()=>router.push(reports.value?evalLink(r.report_id!,'report'):pick?evalLink(r.id):versionLink(r.id))}>{r.name}</Button></td>
                    <td>v{r.version_no}</td><td>{shanghaiTime(r.evaluated_at||r.created_at)}</td><td>{r.evaluation_status===null?'—':evaluations[r.evaluation_status]}</td>
                    <td><Badge>{reports.value?r.results?.cases.filter(c=>c.passed).length+' / '+r.results?.cases.length:releases[r.release]}</Badge></td>
                    <td class="table-action">{reports.value?<Button variant="ghost" onClick={()=>router.push(evalLink(r.report_id!,'report'))}>查看报告</Button>:<>
                        {edit()&&menu(assessments)&&<Button variant="ghost" onClick={()=>router.push(evalLink(r.id))}>评测</Button>}
                        {!pick&&<><Button variant="ghost" onClick={()=>base.value=base.value?.id===r.id?undefined:r}>{base.value?.id===r.id?'取消基准':'设为基准'}</Button>
                        {base.value&&base.value.agent_id===r.agent_id&&base.value.id!==r.id&&<Button variant="ghost" onClick={()=>router.push({path:versions,query:{...versionLink(r.id,'compare').query,base:base.value!.id}})}>对比</Button>}
                        {publish()&&<Button variant="ghost" onClick={()=>router.push(versionLink(r.id,'release'))}>{['发布','停用','回滚'][r.release]}</Button>}</>}
                    </>}</td></tr>)}</tbody>
            </table></div>
            {!total.value&&<p class="p-6 text-center text-muted">{loading.value?'正在读取…':assessment.value&&!evidence()?'需要 Agent 编辑或发布权限':'暂无记录'}</p>}
            <AccessPagination page={page.value} total={total.value} loading={loading.value} onPage={v=>void load(v)}/>
            </Panel>
            {candidate.value&&<Modal title="生成候选版本" busy={busy.value} onClose={()=>candidate.value=undefined}>
                <p>确认固化「{candidate.value.name}」当前草稿？生成版本不会调用模型或工具。</p>
                <Button busy={busy.value} onClick={()=>void generate(candidate.value!)}>确认生成候选</Button></Modal>}
        </>;
    };
},{name:'AgentCatalog'});

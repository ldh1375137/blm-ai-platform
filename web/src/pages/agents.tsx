import { useRouter } from 'vue-router';
import { DetailPageHeader,DetailTabs,ProcessSteps,useAgentMenu } from '../components/agent-process';
import { evalLink,versionLink,type CatalogRow } from './agent-catalog';
import { AgentResourcePicker } from './agent-resource-picker';
import { useEditorRoute } from '../components/editor-page';
import { notifySuccess } from '../components/tips';
import { dictionaryLabel } from '../lib/dictionaries';
import { computed, defineComponent, onBeforeUnmount, ref, shallowRef, watch } from 'vue';
import { useAuth } from '../auth';
import { PAGE_SIZE, AccessPagination, shanghaiTime } from '../components/model-access';
import { Badge, Button, DetailLink, ErrorNotice, Field, FilterActions, Modal, PageHeader, Panel } from '../components/ui';
import { agentRead, agentSave, can, canResource } from '../lib/api';
import { CoordinationEditor, compareVersions, defaults, modes } from './agent-coordination';
import type { Coordination, Member } from './agent-coordination';
import { AgentRuns } from './agent-runs';
import { AgentGovernance } from './agent-governance';

interface Limits {
    max_model_calls:number|null; max_tool_calls:number|null; parallel_reads:number|null; parallel_writes:1;
    max_tokens:number|null; max_cost:string|null; currency:1|2|null;
    run_timeout_seconds:number|null; node_timeout_seconds:number|null; approval_ttl_seconds:number|null;
}
interface Draft {
    coordination?:Coordination;
    template:'readonly-tools-v1'; instructions:string; model_product_id:string;
    skill_version_ids:string[]; tools:string[]; limits:Limits;
}
interface Agent {
    id:string; code:string; name:string; description:string; status:number; mode?:Coordination["mode"]; model_name?:string; version_no?:number; lock_version:number;
    published_version_id:string; updated_at:string; draft?:Draft; references?:Options;
}
interface Version { id:string;version_no:number;artifact_hash:string;created_at:string }
interface Audit { id:string;action:string;actor:string;created_at:string;request_id:string;before:unknown;after:unknown }
interface Options {
    members?:Member[];
    default_limits?:Limits;
    models:{id:string;name:string}[]; skills:{id:string;name:string;version:number}[]; tools:{name:string;title:string}[];
}
interface Page<T> {items:T[];total:number}
type Dialog = 'debug'|'create'|'edit'|'detail'|'candidate'|'versions'|'audits'|'delete'|null;
const titles = {debug:'在线调试 · 当前发布版本',create:'新增 Agent',edit:'编辑 Agent 草稿',detail:'Agent 草稿详情',candidate:'生成候选版本',versions:'版本管理',audits:'操作日志',delete:'删除 Agent'};
const limitFields = [
    ['max_model_calls','模型调用上限',8], ['max_tool_calls','工具调用上限',20], ['parallel_reads','并行只读节点上限',2],
    ['max_tokens','任务token上限',1000000], ['run_timeout_seconds','任务总时限（秒）',86400],
    ['node_timeout_seconds','节点时限（秒）',3600], ['approval_ttl_seconds','审批有效期（秒）',86400],
] as const;

interface Impact {
    agent_id:string; name:string; version:number|null; via:string;
    dependency:string; fixed:string; current:string; reason:string;
}

const AgentImpacts = defineComponent((props:{onClose:()=>void;onEdit:(id:string)=>void})=>{
    const result=ref<Page<Impact> & {runtime_enabled:boolean}>();
    const error=shallowRef<unknown>();
    const page=ref(1), loading=ref(false);
    let filter='', controller:AbortController|undefined;
    async function load(next:number){
        controller?.abort();
        const current=controller=new AbortController();
        loading.value=true;error.value=null;result.value=undefined;page.value=next;
        try {
            const data=await agentRead<Page<Impact> & {runtime_enabled:boolean}>(`/impacts?page=${next}&${filter}`,current.signal);
            if(!current.signal.aborted)result.value=data;
        } catch(failure){if(!current.signal.aborted)error.value=failure;}
        finally{if(!current.signal.aborted)loading.value=false;}
    }
    onBeforeUnmount(()=>controller?.abort());
    void load(1);
    return ()=><Modal title="发布依赖影响" onClose={props.onClose} error={error.value}>
        <form class="system-filter-bar" onSubmit={event=>{
            event.preventDefault();
            const data=new FormData(event.currentTarget as HTMLFormElement);
            filter=new URLSearchParams({search:String(data.get('search')??''),changed_only:String(data.get('changed_only'))}).toString();
            void load(1);
        }} onReset={()=>{filter='';void load(1);}}>
            <label>使用方或依赖<input name="search" class="ui-input" maxlength={100}/></label>
            <label>范围<select name="changed_only" class="ui-select">
                <option value="true">仅异常与变化</option><option value="false">全部依赖（变更前预览）</option>
            </select></label>
            <FilterActions disabled={loading.value}/>
        </form>
        {loading.value&&<p role="status">正在核对发布快照…</p>}
        {result.value&&<>
            {!result.value.runtime_enabled&&<p>Agent 运行开关已关闭，Chat 暂不可选。</p>}
            <p class="text-sm text-muted">仅核对已发布版本。本人缺权请核实授权。依赖变化时先恢复成员，再更新主管草稿、生成候选、确认费用并评测、确认发布。</p>
            <div class="table-scroll"><table class="ui-table">
                <thead><tr><th>序号</th><th>使用方</th><th>依赖对象</th><th>固定版本或摘要</th><th>当前</th><th>核对结果</th></tr></thead>
                <tbody>{result.value.items.map((row,i)=><tr key={i}>
                    <td>{(page.value-1)*PAGE_SIZE+i+1}</td>
                    <td><Button variant="ghost" onClick={()=>props.onEdit(row.agent_id)}>{row.name}{row.version!=null&&' v'+row.version}</Button>
                        {row.via&&' → '+row.via}</td>
                    <td>{row.dependency}</td><td>{row.fixed}</td><td>{row.current}</td>
                    <td>{row.reason||'一致'}</td>
                </tr>)}</tbody>
            </table></div>
            {!result.value.total&&<p role="status">当前范围没有匹配记录。</p>}
            <AccessPagination page={page.value} total={result.value.total} loading={loading.value} onPage={next=>void load(next)}/>
        </>}
    </Modal>;
},{props:['onClose','onEdit']});

export const AgentsPage = defineComponent(() => {
    const impactsOpen=ref(false);
    const router=useRouter(),menu=useAgentMenu();
    const step=ref(0),latest=ref<CatalogRow>(),publishedNo=ref<number>();
    const stages=['基本信息','任务说明','能力配置','执行设置','确认配置'];
    const versionsPath='/agents/versions',assessmentPath='/agents/evaluations';
    function revealInvalid(event:Event){
        const section=(event.target as HTMLElement).closest<HTMLElement>('[data-step]');
        if(section){step.value=Number(section.dataset.step);section.hidden=false;}
    }
    function stepTo(i:number){
        if(i>step.value){
            const invalid=document.querySelector<HTMLInputElement>('#agent-draft :is(input,select,textarea):invalid');
            if(invalid&&invalid.offsetParent){invalid.reportValidity();return;}
        }
        step.value=i;
    }
    function detailHead(item:Agent){
        const row=latest.value, state=row?.evaluation_status,live=row?.release===1;
        const edit=can(auth.user,'agent:edit')&&canResource(auth.user,'agent',item.id,'edit');
        const publish=can(auth.user,'agent:publish')&&canResource(auth.user,'agent',item.id,'publish');
        const run=item.status===1&&menu('/agents/tasks')&&can(auth.user,'agent:run')&&canResource(auth.user,'agent',item.id,'run');
        const generate=()=>void open('candidate',item);
        const versions=()=>router.push({path:versionsPath,query:{agent:item.id}});
        const assess=()=>router.push(evalLink(row!.id));
        const release=()=>router.push(versionLink(row!.id,'release'));
        const start=()=>router.push({path:'/agents/tasks',query:{form:'new',parent:item.id}});
        return <>
            <DetailPageHeader code={item.code} status={(item.status===1?'线上版本 '+(publishedNo.value?'v'+publishedNo.value:'已发布'):item.status===2?'已停用':'未发布')+(row?' · 最新版本 v'+row.version_no:'')} actions={<>
                {edit&&<Button variant="secondary" onClick={()=>editPage(item.id)}>编辑</Button>}
                {edit&&<Button variant="secondary" onClick={generate}>生成版本</Button>}
                {row&&!live&&state!==2&&edit&&menu(assessmentPath)&&<Button onClick={assess}>执行评测</Button>}
                {row&&!live&&state===2&&publish&&menu(versionsPath)&&<Button onClick={release}>确认发布</Button>}
                {run&&<Button onClick={start}>新增任务</Button>}
            </>}/>
            <ProcessSteps labels={['配置 Agent','生成版本','执行评测','正式发布','执行任务']} current={!row?1:live?4:state===2?3:2}
                issue={live?undefined:state===3?'failed':state===4?'expired':state===1?'running':undefined}
                actions={[()=>step.value=0,row&&menu(versionsPath)?versions:edit?generate:undefined,
                    row&&menu(assessmentPath)&&row.report_id?()=>router.push(evalLink(row.report_id!,'report')):row&&edit&&menu(assessmentPath)?assess:undefined,
                    row&&menu(versionsPath)&&(live||state===2)?release:undefined,live&&run?start:undefined]}/>
            <DetailTabs labels={['基本信息','能力配置','执行设置',menu(versionsPath)?'版本记录':'',menu(assessmentPath)&&(edit||publish)?'评测记录':'',menu('/agents/tasks')?'运行记录':'','操作日志']}
                active={step.value} select={i=>{
                    if(i<3)step.value=i;
                    else if(i===6)void open('audits',item);
                    else void router.push({path:[versionsPath,assessmentPath,'/agents/tasks'][i-3],query:{agent:item.id}});
                }}/>
        </>;
    }
    const auth = useAuth(), page = ref(1), total = ref(0), query = ref('');
    const items = ref<Agent[]>([]), loading = ref(false), busy = ref(false), dialogLoading = ref(false);
    const error = shallowRef<unknown>(null), modalError = shallowRef<unknown>(null);
    const dialog = ref<Dialog>(null), selected = ref<Agent|null>(null);
    const viewing = computed(() => dialog.value === 'detail');
    const options = ref<Options>({models:[],skills:[],tools:[]});
    const skills = computed(() => options.value.skills.map(skill => ({
        id: skill.id, label: skill.name, detail: 'v' + skill.version,
    })));
    const tools = computed(() => options.value.tools.map(tool => ({
        id: tool.name, label: viewing.value && (!tool.title || tool.title===tool.name) ? '工具名称不可用' : tool.title, detail: viewing.value ? '' : tool.name,
    })));
    const historyPage = ref(1), historyTotal = ref(0), versions = ref<Version[]>([]), audits = ref<Audit[]>([]);
    const snapshot = ref<Record<string,unknown>|null>(null);
    const baseline = ref<Version>();
    const comparison = ref<{before:Record<string,unknown>;after:Record<string,unknown>;target:number}>();
    const preview = ref<string[]>([]);
    const managing = ref<Version>();
    let controller:AbortController|undefined, dialogController:AbortController|undefined, mutationController:AbortController|undefined;
    let alive = true;
    onBeforeUnmount(() => {alive=false;controller?.abort();dialogController?.abort();mutationController?.abort();});

    async function load() {
        controller?.abort(); const current = new AbortController();controller=current;
        if (!can(auth.user,'agent:read')) return;
        loading.value=true;error.value=null;items.value=[];
        try {
            const result = await agentRead<Page<Agent>>(`?page=${page.value}&${query.value}`,current.signal);
            if (!current.signal.aborted) {items.value=result.items;total.value=result.total;}
        } catch (failure) {if(!current.signal.aborted) error.value=failure;}
        finally {if(!current.signal.aborted) loading.value=false;}
    }
    function search(value:string){
        if(page.value===1&&query.value===value)void load();
        else {page.value=1;query.value=value;}
    }
    watch([page,query],()=>void load(),{immediate:true});
    function close() {if(!busy.value){dialogController?.abort();dialog.value=null;snapshot.value=null;managing.value=undefined;}}
    async function history() {
        dialogController?.abort();const current=new AbortController();dialogController=current;
        dialogLoading.value=true;modalError.value=null;snapshot.value=null;versions.value=[];audits.value=[];
        try {
            const path=`/${selected.value!.id}/${dialog.value}?page=${historyPage.value}`;
            if(dialog.value==='versions') {
                const result=await agentRead<Page<Version>>(path,current.signal);
                if(!current.signal.aborted){versions.value=result.items;historyTotal.value=result.total;}
            } else {
                const result=await agentRead<Page<Audit>>(path,current.signal);
                if(!current.signal.aborted){audits.value=result.items;historyTotal.value=result.total;}
            }
        } catch(failure){if(!current.signal.aborted) modalError.value=failure;}
        finally{if(!current.signal.aborted) dialogLoading.value=false;}
    }
    async function open(mode:Dialog,item?:Agent) {
        dialogController?.abort();const current=new AbortController();dialogController=current;
        step.value=0;latest.value=undefined;publishedNo.value=item?.version_no;
        baseline.value=undefined;comparison.value=undefined;preview.value=[];
        dialog.value=mode;selected.value=item??null;modalError.value=null;snapshot.value=null;
        dialogLoading.value=false;
        historyPage.value=1;historyTotal.value=0;
        if(mode==='versions'||mode==='audits'){await history();return;}
        if(mode!=='create'&&(!item||['debug','delete'].includes(mode!)))return;
        dialogLoading.value=true;
        try {
            const [detail,choices]=await Promise.all([item?agentRead<Agent>(`/${item.id}${mode==='detail'?'?references=true':''}`,current.signal):Promise.resolve(null),
                mode==='create'||mode==='edit'?agentRead<Options>('/options',current.signal):Promise.resolve(null)]);
            if(!current.signal.aborted){
                selected.value=detail??{id:'',code:'',name:'',description:'',status:0,lock_version:0,published_version_id:'0',updated_at:'',
                    draft:{template:'readonly-tools-v1',instructions:'',model_product_id:'0',skill_version_ids:[],tools:[],limits:{
                        max_model_calls:null,max_tool_calls:null,parallel_reads:null,parallel_writes:1,max_tokens:null,max_cost:null,
                        currency:null,run_timeout_seconds:null,node_timeout_seconds:null,approval_ttl_seconds:null}}};
                if(mode==='detail') {
                    if(menu(versionsPath)){
                        const data=await agentRead<Page<CatalogRow>>('/catalog?agent_id='+item!.id,current.signal);
                        if(current.signal.aborted)return;
                        latest.value=data.items[0];
                        if(detail?.status===1&&!publishedNo.value&&detail.published_version_id!=='0'){
                            const published=await agentRead<Page<CatalogRow>>('/catalog?version_id='+detail.published_version_id,current.signal);
                            if(current.signal.aborted)return;
                            publishedNo.value=published.items[0]?.version_no;
                        }
                    }
                    options.value=detail?.references ?? {models:[],skills:[],tools:[]};
                    if(!detail?.references && (can(auth.user,'agent:create') || can(auth.user,'agent:edit'))) {
                        const legacy = await agentRead<Options>('/options',current.signal);
                        if(!current.signal.aborted)options.value=legacy;
                    }
                } else if(choices)options.value=choices;
                if(selected.value.draft)selected.value.draft.coordination??=defaults();
            }
        } catch(failure){if(!current.signal.aborted)modalError.value=failure;}
        finally{if(!current.signal.aborted)dialogLoading.value=false;}
    }
    async function act(operation:(signal:AbortSignal)=>Promise<unknown>,message:string) {
        if(busy.value)return;
        const current=new AbortController();mutationController=current;busy.value=true;modalError.value=null;
        try {
            await operation(current.signal);
            if(alive){dialog.value=null;notifySuccess(message);await load();}
        } catch(failure){if(alive)modalError.value=failure;}
        finally{if(alive)busy.value=false;}
    }
    function create(event:SubmitEvent) {
        event.preventDefault();const form=new FormData(event.currentTarget as HTMLFormElement);
        const generate=(event.submitter as HTMLButtonElement)?.value==='version';
        void act(async signal=>{
            const row=selected.value!;
            const created=await agentSave<{id:string;lock_version:number}>('',{code:String(form.get('code')),name:row.name,
                description:row.description,draft:row.draft},'POST',signal);
            if(generate){
                try{await agentSave('/'+created.id+'/versions',{draft_lock_version:created.lock_version},'POST',signal);}
                catch(failure){
                    if(alive){dialog.value=null;notifySuccess('草稿已保存，请在版本管理核对生成结果');await load();error.value=failure;}
                    throw failure;
                }
            }
        },generate?'Agent 已新增并生成版本。':'Agent已新增，可继续编辑草稿。');
    }
    let savedDraft: {id:string;lock:number;payload:string}|undefined;
    const effectiveCurrency = computed(() => selected.value?.draft?.limits.currency ?? options.value.default_limits?.currency ?? 1);
    const missingLimits=computed(()=>{
        const limits=selected.value?.draft?.limits, defaults=options.value.default_limits;
        if(!limits||viewing.value)return [];
        const missing=limitFields.filter(([key])=>['max_tokens','run_timeout_seconds','node_timeout_seconds','approval_ttl_seconds'].includes(key)
            &&limits[key]==null&&defaults?.[key]==null).map(([,label])=>String(label));
        if(!limits.max_cost&&(effectiveCurrency.value!==defaults?.currency||!defaults.max_cost))missing.push('任务金额上限');
        return missing;
    });
    function save(event:SubmitEvent) {
        event.preventDefault();const row=selected.value!;
        const version=(event.submitter as HTMLButtonElement)?.value==='version';
        void act(async signal=>{
            const draft={name:row.name,description:row.description,draft:row.draft};
            const payload=JSON.stringify(draft);
            if(!version||savedDraft?.id!==row.id||savedDraft.lock!==row.lock_version||savedDraft.payload!==payload){
                const saved=await agentSave<{lock_version:number}>(`/${row.id}/draft`,{lock_version:row.lock_version,...draft},'PUT',signal);
                row.lock_version=saved.lock_version;
                savedDraft={id:row.id,lock:saved.lock_version,payload};
            }
            if(version)await agentSave(`/${row.id}/versions`,{draft_lock_version:row.lock_version},'POST',signal);
        },version?'版本已保存，相同内容复用已有版本。':'草稿已保存。');
    }
    const editPage = useEditorRoute({
        ready: () => !loading.value,
        active: () => dialog.value === 'create' || dialog.value === 'edit' || dialog.value === 'detail' || dialog.value === 'candidate' || dialog.value === 'audits' || dialog.value === 'versions',
        detail(id, _parent, section) {
            const item = items.value.find(row => row.id === id) ?? (/^[1-9]\d*$/.test(id)?{id} as Agent:undefined);
            if (!item || !can(auth.user, 'agent:read')) return false;
            void open(section==='versions'?'versions':section==='logs'?'audits':'detail', item);
            return true;
        },
        busy: () => busy.value, close,
        open(id) {
            if (!can(auth.user,'agent:read')) return false;
            const item = items.value.find(row => row.id === id);
            if (id ? !item || !can(auth.user,'agent:edit') || !canResource(auth.user,'agent',id,'edit')
                : !can(auth.user,'agent:create')) return false;
            void open(id ? 'edit' : 'create', item);
            return true;
        },
    });

    async function showSnapshot(version:Version, compare=false) {
        dialogController?.abort();const current=new AbortController();dialogController=current;
        dialogLoading.value=true;modalError.value=null;
        try {
            const read=(v:Version)=>agentRead<{artifact:Record<string,unknown>}>(`/${selected.value!.id}/versions/${v.id}`,current.signal);
            if(compare&&baseline.value){
                const [a,b]=await Promise.all([read(baseline.value),read(version)]);
                if(!current.signal.aborted)comparison.value={before:a.artifact,after:b.artifact,target:version.version_no};
            }else{
                const result=await read(version);
                if(!current.signal.aborted)snapshot.value=result.artifact;
            }
        } catch(failure){if(!current.signal.aborted)modalError.value=failure;}
        finally{if(!current.signal.aborted)dialogLoading.value=false;}
    }
    async function validateDraft(){
        const row=selected.value!;
        const current=new AbortController();mutationController=current;
        busy.value=true;modalError.value=null;preview.value=[];
        try{
            const result=await agentSave<{steps:string[]}>('/preview',{id:row.id||'0',name:row.name,description:row.description,draft:row.draft},'POST',current.signal);
            if(alive){preview.value=result.steps;notifySuccess('配置检查通过');}
        }catch(failure){if(alive)modalError.value=failure;}
        finally{if(alive)busy.value=false;}
    }

    return () => <>
        <PageHeader eyebrow="AGENTS" title="Agent配置" action={<div class="flex gap-2">
            {can(auth.user,'agent:read')&&can(auth.user,'agent:edit')&&
                <Button variant="secondary" onClick={()=>impactsOpen.value=true}>依赖影响</Button>}
            {can(auth.user,'agent:create')&&<Button onClick={()=>editPage()}>新增</Button>}
        </div>}/>
        {impactsOpen.value&&<AgentImpacts onClose={()=>impactsOpen.value=false}
            onEdit={id=>{impactsOpen.value=false;editPage(id);}}/>}
        <ErrorNotice error={error.value}/>
        {!can(auth.user,'agent:read')?<ErrorNotice error="没有Agent查看能力。"/>:<Panel>
            <form class="system-filter-bar" onReset={()=>search('')} onSubmit={event=>{
                event.preventDefault();const params=new URLSearchParams();
                new FormData(event.currentTarget as HTMLFormElement).forEach((v,key)=>{if(String(v).trim())params.set(key,String(v).trim());});
                search(params.toString());
            }}>
                <label>Agent名称<input class="ui-input" name="name" maxlength={100}/></label>
                <label>执行模式<select class="ui-select" name="mode"><option value="">全部</option>{Object.entries(modes).map(([key,title])=><option value={key}>{title}</option>)}</select></label>
                <label>状态<select class="ui-select" name="status"><option value="">全部</option>{[0,1,2].map(status=><option value={status}>{dictionaryLabel('agent_status',status)}</option>)}</select></label>
                <FilterActions disabled={loading.value}/>
            </form>
            <div class="table-scroll"><table class="ui-table"><thead><tr><th>序号</th><th>名称</th><th>编码</th><th>执行模式</th><th>使用模型</th><th>发布版本</th><th>更新时间</th><th>状态</th><th>操作</th></tr></thead>
                <tbody>{items.value.map((item,index)=><tr key={item.id}>
                    <td class="table-index">{(page.value-1)*PAGE_SIZE+index+1}</td><td><DetailLink to={editPage.detailTo(item.id)}>{item.name}</DetailLink></td><td>{item.code}</td><td>{modes[item.mode??"single"]}</td><td>{item.model_name||'—'}</td><td>{item.version_no ? "v"+item.version_no : "未发布"}</td><td>{shanghaiTime(item.updated_at)}</td>
                    <td class="table-status"><Badge>{dictionaryLabel('agent_status', item.status)}</Badge></td>
                    <td class="table-action"><div class="inline-flex gap-1">
                        {can(auth.user,'agent:edit')&&canResource(auth.user,'agent',item.id,'edit')&&
                            <Button variant="ghost" onClick={()=>editPage(item.id)}>编辑</Button>}
                        {item.status===1&&can(auth.user,'agent:run')&&canResource(auth.user,'agent',item.id,'run')&&
                            <Button variant="ghost" onClick={()=>void open('debug',item)}>调试</Button>}
                        <Button variant="ghost" onClick={()=>menu(versionsPath)?router.push({path:versionsPath,query:{agent:item.id}}):editPage.detail(item.id,undefined,'versions')}>版本</Button>
                        <Button variant="ghost" onClick={()=>void open('audits',item)}>日志</Button>
                        {can(auth.user,'agent:edit')&&canResource(auth.user,'agent',item.id,'edit')&&
                            <Button variant="ghost" disabled={item.status===1} title={item.status===1?'请先停用已发布的 Agent':undefined}
                                onClick={()=>void open('delete',item)}>删除</Button>}
                    </div></td>
                </tr>)}</tbody></table></div>
            {!items.value.length&&<p role="status" class="p-6 text-center text-sm text-muted">{loading.value?'正在读取…':error.value?'读取失败，请重试':'暂无可见 Agent。'}</p>}
            <AccessPagination page={page.value} total={total.value} loading={loading.value} onPage={value=>page.value=value}/>
        </Panel>}
        {dialog.value&&<Modal page={dialog.value==='create'||dialog.value==='edit'||dialog.value==='detail'||dialog.value==='versions'} title={viewing.value&&selected.value?.name?selected.value.name:dialog.value==='versions'?'版本管理 · '+selected.value?.name:titles[dialog.value]} busy={busy.value} error={modalError.value} onClose={close}
            v-slots={dialog.value==='create'||dialog.value==='edit' ? { footer: () => !dialogLoading.value && selected.value?.draft && <>
                {step.value>0&&<Button variant="secondary" onClick={()=>stepTo(step.value-1)}>上一步</Button>}
                {step.value<4&&<Button onClick={()=>stepTo(step.value+1)}>下一步</Button>}
                <Button type="button" variant="secondary" disabled={busy.value} onClick={()=>void validateDraft()}>校验并预览</Button>
                {dialog.value==='create'&&step.value===4&&can(auth.user,'agent:edit')&&<Button type="submit" form="agent-draft" value="version" busy={busy.value}>保存并生成版本</Button>}
                {dialog.value==='edit' && <Button type="submit"  form="agent-draft" value="draft" variant="secondary" busy={busy.value}>仅存草稿</Button>}
                <Button type="submit" form="agent-draft" value={dialog.value==='edit'?'version':'create'} busy={busy.value}>
                    {dialog.value==='edit'?'保存版本':'保存'}
                </Button>
            </> } : {}}>
            {dialog.value==='debug'&&selected.value?<AgentRuns agentId={selected.value.id} debug formal onBusy={value=>busy.value=value}/>:dialogLoading.value?<p role="status">正在读取…</p>:(dialog.value==='create'||dialog.value==='edit'||viewing.value)&&selected.value?.draft?<>{viewing.value?detailHead(selected.value):<ProcessSteps labels={stages} current={step.value} actions={stages.map((_,i)=>()=>stepTo(i))}/>}
            <form id="agent-draft" ref={el=>{if(el instanceof HTMLFormElement)el.addEventListener('invalid',revealInvalid,true);}} class="space-y-4" onInput={()=>preview.value=[]} onSubmit={viewing.value?event=>event.preventDefault():dialog.value==='create'?create:save}>
                <fieldset disabled={busy.value||viewing.value} class="space-y-4">
                    <div data-step="0" class="space-y-4" hidden={step.value!==0}>
                    {viewing.value&&<Field label="编码" defaultValue={selected.value.code}/>}
                    {dialog.value==='create'&&<Field label="编码" name="code" required pattern="[a-z][a-z0-9\-]{0,99}" maxlength={100}
                        onInput={event=>selected.value!.code=(event.target as HTMLInputElement).value} placeholder="例如：test-agent-001" hint="1–100 个字符，以小写字母开头，只能包含小写字母、数字和连字符（-）。"/>}
                    <Field label="名称" required maxlength={100} defaultValue={selected.value.name} onInput={event=>selected.value!.name=(event.target as HTMLInputElement).value}/>
                    <Field label="用途说明" maxlength={2000} defaultValue={selected.value.description} onInput={event=>selected.value!.description=(event.target as HTMLInputElement).value}/>
                    </div>
                    <label data-step="1" hidden={viewing.value?step.value!==0:step.value!==1} class="block">任务说明<textarea class="ui-textarea mt-1" rows={6} maxlength={8000} value={selected.value.draft.instructions} onInput={event=>selected.value!.draft!.instructions=(event.currentTarget as HTMLTextAreaElement).value}/></label>
                    <div data-step="0" hidden={step.value!==0}><label class="block">模型<select class="ui-select mt-1" required={dialog.value==='create'} value={dialog.value==='create'&&selected.value.draft.model_product_id==='0'?'':selected.value.draft.model_product_id} onChange={event=>selected.value!.draft!.model_product_id=(event.currentTarget as HTMLSelectElement).value||'0'}>
                        <option value={dialog.value==='create'?'':'0'}>{dialog.value==='create'?'请选择模型':'暂不选择'}</option>{options.value.models.map(model=><option key={model.id} value={model.id}>{model.name}</option>)}
                        {selected.value.draft.model_product_id!=='0'&&!options.value.models.some(model=>model.id===selected.value!.draft!.model_product_id)&&<option value={selected.value.draft.model_product_id}>{viewing.value?'模型不可用或无权限':'原模型已不可用，请重新选择'}</option>}
                    </select></label></div>
                    <div data-step="3" hidden={step.value!==(viewing.value?2:3)}><CoordinationEditor readonly={viewing.value} config={selected.value.draft.coordination!} choices={options.value.members??[]} parent={selected.value.id} model={selected.value.draft.model_product_id}
                        models={options.value.models} tools={options.value.tools.filter(t=>selected.value!.draft!.tools.includes(t.name))} onBusy={value=>busy.value=value}/></div>
                </fieldset>
                <fieldset data-step="2" hidden={step.value!==(viewing.value?1:2)} disabled={busy.value} class="agent-pickers">
                        <AgentResourcePicker readonly={viewing.value} title="引用 Skill" hint="仅显示当前发布版本" placeholder="搜索 Skill 名称或版本"
                            choices={skills.value} selected={selected.value.draft.skill_version_ids}
                            onSelect={ids => selected.value!.draft!.skill_version_ids = ids}/>
                        <AgentResourcePicker readonly={viewing.value} title="只读 MCP 工具" hint="不选择时不调用工具" placeholder="搜索工具名称或标识"
                            choices={tools.value} selected={selected.value.draft.tools}
                            onSelect={ids => selected.value!.draft!.tools = ids}/>
                </fieldset>
                <fieldset data-step="3" hidden={step.value!==(viewing.value?2:3)} disabled={busy.value||viewing.value} class="space-y-4">
                    <p>生效上限：{selected.value.draft.limits.max_cost??(effectiveCurrency.value===options.value.default_limits?.currency?options.value.default_limits?.max_cost:null)??'待配置'} {effectiveCurrency.value===1?'CNY':'USD'}，任务 {selected.value.draft.limits.run_timeout_seconds??options.value.default_limits?.run_timeout_seconds??'待配置'} 秒。留空参数继承平台策略。</p>{missingLimits.value.length>0&&<p class="text-sm text-muted">生成版本前还需设置：{missingLimits.value.join('、')}</p>}
                    <details id="agent-limits"><summary>高级运行限制</summary><div class="grid gap-3 sm:grid-cols-2">{limitFields.map(([key,label,max])=><Field key={key} label={label} type="number" min={key==='max_tool_calls'?0:1} max={max} step={1} defaultValue={selected.value!.draft!.limits[key]??''}
                        onInput={event=>{const value=(event.target as HTMLInputElement).value;Object.assign(selected.value!.draft!.limits,{[key]:value===''?null:Number(value)});}}/>)}
                        <Field label="任务金额上限" inputmode="decimal" defaultValue={selected.value.draft.limits.max_cost??''} onInput={event=>selected.value!.draft!.limits.max_cost=(event.target as HTMLInputElement).value||null}/>
                        <label>币种<select class="ui-select mt-1" value={selected.value.draft.limits.currency??''} onChange={event=>{
                            const value=(event.currentTarget as HTMLSelectElement).value;
                            selected.value!.draft!.limits.currency=value===''?null:Number(value) as 1|2;
                        }}><option value="">继承平台币种</option><option value="1">CNY</option><option value="2">USD</option></select></label>
                    </div></details>{viewing.value?<p>更新时间：{shanghaiTime(selected.value.updated_at)} · {selected.value.published_version_id && selected.value.published_version_id!=='0'?'已有发布版本':'尚未发布'}</p>:<p class="text-sm text-muted">草稿可暂缺配置；保存版本前须填写说明和模型，平台策略缺失的限额需补齐。引用配置不授予运行或业务权限。</p>}
                </fieldset>
                {step.value===4&&<section class="space-y-3">
                    <h3>{selected.value.name} · {options.value.models.find(m=>m.id===selected.value?.draft?.model_product_id)?.name||'未选择模型'}</h3>
                    <p class="whitespace-pre-wrap">{selected.value.draft.instructions||'未填写任务说明'}</p>
                    <p>引用 Skill {selected.value.draft.skill_version_ids.length} 个 · 只读 MCP 工具 {selected.value.draft.tools.length} 个 · {modes[selected.value.draft.coordination!.mode]}</p>
                    {missingLimits.value.length>0&&<p>生成版本前还需设置：{missingLimits.value.join('、')}
                        <Button type="button" variant="ghost" onClick={()=>{
                            step.value=3;
                            const limits=document.querySelector<HTMLDetailsElement>('#agent-limits');
                            if(limits)limits.open=true;
                        }}>补充运行限制</Button></p>}
                    <p>可点击上方步骤修改配置，或使用“校验并预览”检查当前配置。</p>
                </section>}
                    {preview.value.length>0&&<p role="status" class="text-sm text-brand">{preview.value.join(' → ')}（仅检查配置，不发起模型或业务调用）</p>}
            </form></>:dialog.value==='delete'&&selected.value?<div class="space-y-4 text-sm">
                <p>确认删除“{selected.value.name}”（{selected.value.code}）？历史版本、运行记录和审计保留。</p>
                <Button busy={busy.value} onClick={()=>void act(signal=>agentSave(`/${selected.value!.id}/delete`,{
                    lock_version:selected.value!.lock_version},'POST',signal),'Agent 已删除。')}>确认删除</Button>
            </div>
            :dialog.value==='candidate'&&selected.value?.draft?<div class="space-y-4 text-sm">
                <p>为“{selected.value.name}”固化当前草稿及其引用配置。后续编辑草稿不会改变候选内容。</p>
                <p>生成候选不会发布、调用模型或执行工具。</p>
                <Button busy={busy.value} onClick={()=>void act(signal=>agentSave(`/${selected.value!.id}/versions`,{draft_lock_version:selected.value!.lock_version},'POST',signal),'候选版本已生成，可在版本列表查看。')}>确认生成候选</Button>
            </div>:['versions','audits'].includes(dialog.value)?<div class="space-y-3 text-sm">
                {dialog.value==='versions'?comparison.value?<><Button variant="secondary" onClick={()=>comparison.value=undefined}>返回版本列表</Button>
                    <h3>版本差异 · 左侧 v{baseline.value?.version_no} → 右侧 v{comparison.value.target}</h3>
                    {compareVersions(comparison.value.before,comparison.value.after)}</>:snapshot.value?<><Button variant="secondary" onClick={()=>snapshot.value=null}>返回版本列表</Button><pre class="whitespace-pre-wrap break-all">{JSON.stringify(snapshot.value,null,2)}</pre></>:<div class="table-scroll"><table class="ui-table">
                    <thead><tr><th>版本号</th><th>保存时间</th><th>发布状态</th><th>操作</th></tr></thead>
                    <tbody>{versions.value.map(version=><tr key={version.id}>
                        <td>v{version.version_no}</td><td>{shanghaiTime(version.created_at)}</td>
                        <td><Badge>{selected.value?.published_version_id===version.id?'当前发布':'非当前版本'}</Badge></td>
                        <td class="table-action">
                            <Button variant="ghost" onClick={()=>void showSnapshot(version)}>查看固化配置</Button>
                            <Button variant="ghost" onClick={()=>baseline.value=baseline.value?.id===version.id?undefined:version}>{baseline.value?.id===version.id?'取消基准':'设为基准'}</Button>
                            {baseline.value&&baseline.value.id!==version.id&&<Button variant="ghost" onClick={()=>void showSnapshot(version,true)}>与 v{baseline.value.version_no} 对比</Button>}
                            {['edit','publish'].some(action=>can(auth.user,'agent:'+action)&&canResource(auth.user,'agent',selected.value!.id,action))&&
                                <Button variant="ghost" onClick={()=>managing.value=version}>评测与发布</Button>}
                        </td>
                    </tr>)}</tbody>
                </table></div>:audits.value.map(audit=><details key={audit.id}><summary>{({'agent:create':'创建','agent:edit':'编辑草稿','agent:candidate':'生成候选'} as Record<string,string>)[audit.action]||audit.action} · {audit.actor} · {shanghaiTime(audit.created_at)}</summary>
                    <p class="break-all">请求ID：{audit.request_id}</p><pre class="whitespace-pre-wrap break-all">{JSON.stringify({before:audit.before,after:audit.after},null,2)}</pre></details>)}
                {!historyTotal.value&&<p role="status">暂无记录</p>}
                {!snapshot.value&&!comparison.value&&<AccessPagination page={historyPage.value} total={historyTotal.value} loading={dialogLoading.value||busy.value} onPage={value=>{historyPage.value=value;void history();}}/>}
            </div>:null}
        </Modal>}
        {managing.value && selected.value && <Modal title={'评测与发布 · v'+managing.value.version_no} busy={busy.value} onClose={()=>managing.value=undefined}>
            <AgentGovernance agentId={selected.value.id} version={managing.value} onBusy={value=>busy.value=value}
                onChanged={id=>{selected.value!.published_version_id=id;void load();}}/>
        </Modal>}
    </>;
}, {name:'AgentsPage'});

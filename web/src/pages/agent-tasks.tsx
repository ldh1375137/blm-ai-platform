import { defineComponent, onBeforeUnmount, onMounted, ref, shallowRef } from 'vue';
import { useRoute,useRouter } from 'vue-router';
import { useAuth } from '../auth';
import { agentRead, can } from '../lib/api';
import { useEditorRoute } from '../components/editor-page';
import { AccessPagination, PAGE_SIZE, shanghaiTime } from '../components/model-access';
import { Badge, Button, DetailLink, ErrorNotice, FilterActions, Modal, PageHeader, Panel } from '../components/ui';
import { AgentRuns, states } from './agent-runs';
import { AgentChatEntry } from './agent-chat-entry';

interface Task {
    id:string; source?:string; conversation_id?:string; parent_run_id?:string; request?:string; agent_id:string; agent_name:string; version_no:number; initiator:string;
    status:string; created_at:string; duration_seconds:number|null; cancel_requested:boolean;
    costs:{currency:number; amount:string; pending:boolean}[];
}

export const AgentTasksPage = defineComponent(() => {
    const auth = useAuth(),route=useRoute(),router=useRouter();
    const direct=ref<Task>();
    const rows = ref<Task[]>([]), page = ref(1), total = ref(0);
    const loading = ref(true), busy = ref(false), creating = ref(false);
    const error = shallowRef<unknown>(), selected = ref<Task>();
    let filters = new URLSearchParams(), request:AbortController|undefined;
    async function load(next = page.value) {
        request?.abort();
        const current = new AbortController();
        request = current;
        loading.value = true;
        error.value = null;
        page.value = next;
        try {
            const scope=route.query.agent?'agent_id='+encodeURIComponent(String(route.query.agent))+'&':'';
            const result = await agentRead<{items:Task[];total:number}>(`/tasks?page=${next}&${scope}${filters}`, current.signal);
            if (!current.signal.aborted) {
                rows.value = result.items;
                if(route.query.form==='detail'&&route.query.record&&!result.items.some(r=>r.id===route.query.record)){
                    const detail=await agentRead<{items:Task[]}>('/tasks?run_id='+encodeURIComponent(String(route.query.record)),current.signal);
                    if(!current.signal.aborted)direct.value=detail.items[0];
                }
                total.value = result.total;
            }
        } catch (failure) {
            if (!current.signal.aborted) { error.value = failure; rows.value = []; total.value = 0; }
        } finally {
            if (!current.signal.aborted) loading.value = false;
        }
    }
    function search(event:SubmitEvent) {
        event.preventDefault();
        const data = new FormData(event.currentTarget as HTMLFormElement);
        filters = new URLSearchParams();
        data.forEach((raw,key) => {
            const value = String(raw).trim();
            if (value) filters.set(key, key === 'start' || key === 'end' ? new Date(value).toISOString() : value);
        });
        void load(1);
    }
    async function submitted(id:string){
        busy.value=false;loading.value=true;
        await router.replace({path:'/agents/tasks',query:{form:'detail',record:id}});
    }
    function close() {
        creating.value = false;
        selected.value = undefined;
        void load();
    }
    const editor = useEditorRoute({
        ready: () => !loading.value, active: () => !!selected.value||creating.value,
        open(){creating.value=can(auth.user,'agent:run');return creating.value;}, busy: () => busy.value, close,
        detail(id) {
            selected.value = rows.value.find(row => row.id === id)??(direct.value?.id===id?direct.value:undefined);
            return !!selected.value;
        },
    });
    onMounted(() => void load());
    onBeforeUnmount(() => request?.abort());
    return () => <>
        <PageHeader title="任务管理" eyebrow="AGENTS" action={can(auth.user,'agent:run') ?
            <Button onClick={()=>editor(undefined,route.query.agent?String(route.query.agent):undefined)}>新增</Button> : undefined}/>
        <ErrorNotice error={error.value}/>
        <Panel>
            {route.query.agent&&<Button variant="ghost" onClick={()=>router.push('/agents/tasks').then(()=>load(1))}>清除 Agent 筛选</Button>}
            <form class="system-filter-bar"  onSubmit={search} onReset={()=>{filters=new URLSearchParams();void load(1);}}>
                <label>Agent 名称<input class="ui-input" name="name" maxlength={100}/></label>
                <label>任务编号<input class="ui-input" name="run_id" inputmode="numeric" pattern="[1-9][0-9]{0,18}"/></label>
                <label>状态<select class="ui-select" name="status"><option value="">全部</option>
                    {Object.values(states).map((label,i)=><option key={label} value={i+1}>{label}</option>)}</select></label>
                <label>创建时间从<input type="datetime-local" step="1" class="ui-input" name="start"/></label>
                <label>至<input type="datetime-local" step="1" class="ui-input" name="end"/></label>
                <FilterActions disabled={loading.value}/>
            </form>
            <div class="table-scroll"><table class="ui-table">
                <thead><tr>{['序号','任务编号','Agent 名称','任务内容','来源','关联会话','上级任务','版本','发起人','状态','创建时间','耗时','费用'].map(title=><th key={title}>{title}</th>)}</tr></thead>
                <tbody>{rows.value.map((row,index)=><tr key={row.id}>
                    <td>{(page.value-1)*PAGE_SIZE+index+1}</td>
                    <td><DetailLink to={editor.detailTo(row.id)}>{row.id}</DetailLink></td>
                    <td>{row.agent_name}</td><td class="max-w-64 truncate" title={row.request}>{row.request||'—'}</td>
                    <td>{row.source==='chat'?'Chat':'任务管理'}</td>
                    <td>{row.conversation_id&&row.conversation_id!=='0'?<button class="text-brand" onClick={()=>router.push('/chat/'+row.conversation_id)}>{row.conversation_id}</button>:'—'}</td>
                    <td>{row.parent_run_id||'—'}</td><td>v{row.version_no}</td><td>{row.initiator}</td>
                    <td><Badge>{row.cancel_requested && ['queued','running'].includes(row.status)?'取消处理中':states[row.status]}</Badge></td>
                    <td>{shanghaiTime(row.created_at)}</td><td>{row.duration_seconds==null?'—':row.duration_seconds+' 秒'}</td>
                    <td>{row.costs.map(c=>(c.currency===1?'CNY ':'USD ')+c.amount+(c.pending?'（待核对）':'')).join('、')||'—'}</td>
                </tr>)}</tbody>
            </table></div>
            {!rows.value.length&&<p class="p-6 text-center text-muted">{loading.value?'正在读取…':error.value?'读取失败，请重试':'暂无本人正式任务'}</p>}
            <AccessPagination page={page.value} total={total.value} loading={loading.value} onPage={v=>void load(v)}/>
        </Panel>
        {creating.value&&<Modal page title="新增 Agent 任务" busy={busy.value} onClose={close}>
            <AgentChatEntry onSubmitted={submitted} conversationId="0" initialAgentId={String(route.query.parent||'')} createOnly onBusy={value=>busy.value=value}/>
        </Modal>}
        {selected.value&&<Modal page title={'任务详情 · '+selected.value.agent_name+' · v'+selected.value.version_no} busy={busy.value} onClose={close}>
            <AgentRuns formal agentId={selected.value.agent_id} initialRunId={selected.value.id} onBusy={value=>busy.value=value}/>
        </Modal>}
    </>;
}, {name:'AgentTasksPage'});

import { ProcessSteps } from '../components/agent-process';
import { defineComponent, onBeforeUnmount, onMounted, ref, shallowRef } from 'vue';
import { useAuth } from '../auth';
import { agentRead, canResource } from '../lib/api';
import { Button, ErrorNotice } from '../components/ui';
import { AgentRuns } from './agent-runs';
import { AccessPagination } from '../components/model-access';

export const AgentChatEntry=defineComponent((props:{onSubmitted?:(id:string)=>void;createOnly?:boolean;conversationId:string;onBusy:(value:boolean)=>void;initialAgentId?:string;initialRunId?:string})=>{
    const auth=useAuth(), busy=ref(false);
    const items=ref<{id:string;name:string;version_no?:number;description?:string}[]>([]), selected=ref(props.initialAgentId||''),page=ref(1),total=ref(0),loading=ref(false);
    const error=shallowRef<unknown>(null);const controller=new AbortController();let alive=true;
    onBeforeUnmount(()=>{alive=false;controller.abort();});
    async function load(){
        loading.value=true;error.value=null;
        try{const result=await agentRead<{items:{id:string;name:string}[];total:number}>(`?status=1&page=${page.value}`,controller.signal);
            if(alive){items.value=result.items;total.value=result.total;}}
        catch(failure){if(alive)error.value=failure;}finally{if(alive)loading.value=false;}
    }
    onMounted(()=>void load());
    return ()=><div class="space-y-4"><ErrorNotice error={error.value}/>{selected.value?<>
        <Button variant="secondary" disabled={busy.value} onClick={()=>selected.value=''}>返回Agent列表</Button>
        {props.createOnly&&items.value.filter(i=>i.id===selected.value).map(i=><p>{i.name} · v{i.version_no}　{i.description}</p>)}
        <AgentRuns onSubmitted={props.onSubmitted} key={selected.value} agentId={selected.value} formal guided={props.createOnly} debug={props.createOnly} conversationId={props.conversationId} initialRunId={selected.value===props.initialAgentId?props.initialRunId:undefined} onBusy={v=>{busy.value=v;props.onBusy(v);}}/>
    </>:<>{props.createOnly&&<ProcessSteps labels={['选择 Agent','填写任务','确认提交','执行任务']} current={0}/>}<p>{props.createOnly?'选择已发布的 Agent 创建任务。':'选择已发布的Agent，查看本人任务或创建新任务。对话消息不会自动作为Agent输入。'}</p>
        {items.value.map(item=><Button disabled={props.createOnly&&(!canResource(auth.user,'agent',item.id,'run')||!canResource(auth.user,'agent',item.id,'view'))} key={item.id} variant="secondary" onClick={()=>selected.value=item.id}>{item.name}</Button>)}
        {!loading.value&&!items.value.length&&<p>暂无可见的已发布Agent</p>}
        <AccessPagination page={page.value} total={total.value} loading={loading.value} onPage={value=>{page.value=value;void load();}}/>
    </>}</div>;
},{name:'AgentChatEntry',props:['onSubmitted','createOnly','conversationId','onBusy','initialAgentId','initialRunId']});

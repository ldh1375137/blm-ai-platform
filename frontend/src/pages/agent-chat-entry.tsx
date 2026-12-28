import { defineComponent, onBeforeUnmount, onMounted, ref, shallowRef } from 'vue';
import { agentRead } from '../lib/api';
import { Button, ErrorNotice } from '../components/ui';
import { AgentRuns } from './agent-runs';
import { AccessPagination } from '../components/model-access';

export const AgentChatEntry=defineComponent((props:{conversationId:string;onBusy:(value:boolean)=>void;initialAgentId?:string;initialRunId?:string})=>{
    const items=ref<{id:string;name:string}[]>([]), selected=ref(props.initialAgentId||''),page=ref(1),total=ref(0),loading=ref(false);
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
        <Button variant="secondary" onClick={()=>selected.value=''}>返回Agent列表</Button>
        <AgentRuns key={selected.value} agentId={selected.value} formal conversationId={props.conversationId} initialRunId={selected.value===props.initialAgentId?props.initialRunId:undefined} onBusy={props.onBusy}/>
    </>:<><p>选择已发布的Agent，查看本人任务或创建新任务。对话消息不会自动作为Agent输入。</p>
        {items.value.map(item=><Button key={item.id} variant="secondary" onClick={()=>selected.value=item.id}>{item.name}</Button>)}
        {!loading.value&&!items.value.length&&<p>暂无可见的已发布Agent</p>}
        <AccessPagination page={page.value} total={total.value} loading={loading.value} onPage={value=>{page.value=value;void load();}}/>
    </>}</div>;
},{name:'AgentChatEntry',props:['conversationId','onBusy','initialAgentId','initialRunId']});

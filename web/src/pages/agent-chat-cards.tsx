import { defineComponent, onBeforeUnmount, onMounted, ref, shallowRef } from 'vue';
import { agentConversationRead } from '../lib/api';
import { Badge, Button, ErrorNotice } from '../components/ui';
import { PAGE_SIZE, AccessPagination, shanghaiTime } from '../components/model-access';

interface TaskCard {
    id:string;agent_id:string;version_id:string;status:string;answer:string;created_at:string;
    steps:{step_id:string;node:string;duration_ms:number}[];
    costs:{attempt_id:string;status:number;cost:string;currency:number}[];
}
const states:Record<string,string>={queued:'排队中',running:'执行中',succeeded:'已完成',failed:'失败',
    cancelled:'已取消',reconciling:'结果核验中',waiting_approval:'等待审批',waiting_external:'等待外部结果'};

export const AgentChatCards=defineComponent((props:{conversationId:string;onOpen:(agentId:string,runId:string)=>void})=>{
    const items=ref<TaskCard[]>([]),page=ref(1),total=ref(0),loading=ref(false),error=shallowRef<unknown>(null);
    let controller:AbortController|undefined,timer:ReturnType<typeof setTimeout>|undefined,alive=true;
    onBeforeUnmount(()=>{alive=false;controller?.abort();clearTimeout(timer);});
    async function load(){
        controller?.abort();clearTimeout(timer);const current=new AbortController();controller=current;
        loading.value=true;error.value=null;
        try{
            const value=await agentConversationRead<{items:TaskCard[];total:number}>(props.conversationId,page.value,current.signal);
            if(alive&&!current.signal.aborted){items.value=value.items;total.value=value.total;
                if(items.value.some(v=>['queued','running','waiting_approval','waiting_external'].includes(v.status)))timer=setTimeout(()=>void load(),4000);}
        }catch(failure){if(alive&&!current.signal.aborted){items.value=[];error.value=failure;}}
        finally{if(alive&&!current.signal.aborted)loading.value=false;}
    }
    onMounted(()=>void load());
    return ()=><section aria-label="会话Agent任务" class="space-y-3">
        <ErrorNotice error={error.value}/>
        {items.value.map(task=><article key={task.id} class="rounded-lg border border-line bg-white p-4 space-y-2">
            <div class="flex flex-wrap items-center justify-between gap-2"><strong>Agent任务 · {task.id}</strong><Badge>{states[task.status]}</Badge></div>
            <p class="text-xs text-muted">版本 {task.version_id} · {shanghaiTime(task.created_at)}</p>
            {task.answer&&<p class="whitespace-pre-wrap break-words line-clamp-6">{task.answer}</p>}
            {task.status==='reconciling'&&<p>结果或用量待核验，系统不会自动重发调用。</p>}
            {task.status==='waiting_approval'&&<p>提案尚未执行，需由有权的独立审批人处理。</p>}
            <details><summary>执行证据与费用</summary>
                {task.steps.map(step=><p key={step.step_id}>步骤 {step.step_id} · {step.node} · {step.duration_ms}ms</p>)}
                {task.costs.map(cost=><p key={cost.attempt_id}>尝试 {cost.attempt_id} · {cost.currency===1?'CNY':'USD'} {cost.cost}{cost.status===1?'（待核验）':''}</p>)}
                {!task.steps.length&&!task.costs.length&&<p>暂无执行证据。</p>}
            </details>
            <Button variant="secondary" onClick={()=>props.onOpen(task.agent_id,task.id)}>查看任务详情</Button>
        </article>)}
        {total.value>PAGE_SIZE&&<AccessPagination page={page.value} total={total.value} loading={loading.value} onPage={value=>{page.value=value;void load();}}/>}
        {!!error.value&&<Button variant="secondary" onClick={()=>void load()}>重新读取任务卡</Button>}
    </section>;
},{name:'AgentChatCards',props:['conversationId','onOpen']});

import { nextTick, onBeforeUnmount, ref, shallowRef, watch, type Ref, type VNode } from 'vue';
import { agentConversationRead, agentSave, can, canResource } from '../lib/api';
import { useAuth } from '../auth';
import { Badge, Button, ErrorNotice } from '../components/ui';
import { notifySuccess,notifyError } from '../components/tips';
import { PAGE_SIZE, AccessPagination, shanghaiTime } from '../components/model-access';
import { states } from './agent-runs';

export interface TaskCard {
    id:string;agent_id:string;agent_name?:string;version_no?:number;version_id:string;status:string;answer:string;created_at:string;
    request_mode?:string;parent_run_id?:string;input:{request:string};cancel_requested:boolean;error_code?:string;
    steps:{step_id:string;node:string;stage:string;duration_ms:number}[];
    costs:{attempt_id:string;status:number;cost:string;currency:number}[];
}
const active=(task:TaskCard)=>['queued','running'].includes(task.status);

export function useAgentCards(conversation:Ref<string>,revision:Ref<number>,box:Ref<HTMLElement|null>){
    const auth=useAuth();
    const items=ref<TaskCard[]>([]),page=ref(1),total=ref(0),loading=ref(false),error=shallowRef<unknown>();
    const cancelling=ref(''),confirming=ref('');
    let controller:AbortController|undefined,timer:ReturnType<typeof setTimeout>|undefined;
    let stream:EventSource|undefined;
    function stop(){controller?.abort();clearTimeout(timer);stream?.close();stream=undefined;}
    onBeforeUnmount(stop);
    function follow(force=false){
        const el=box.value;
        if(el&&(force||el.scrollHeight-el.scrollTop-el.clientHeight<120))
            void nextTick(()=>el.scrollTo({top:el.scrollHeight}));
    }
    function subscribe(task:TaskCard){
        const source=stream=new EventSource('/api/v1/agents/'+task.agent_id+'/runs/'+task.id+'/events');
        source.addEventListener('run.snapshot',event=>{
            if(source!==stream)return;
            try{
                const value=JSON.parse((event as MessageEvent).data) as TaskCard;
                if(value.id!==task.id||value.agent_id!==task.agent_id)return;
                Object.assign(task,value);follow();
                if(!active(task)){
                    source.close();stream=undefined;
                    if(task.status==='succeeded'||task.status==='cancelled')notifySuccess('Agent 任务'+states[task.status]);
                    else notifyError('Agent 任务'+(states[task.status]||'执行异常'));
                    if(items.value.some(active))void load(page.value);
                }
            }catch{void load(page.value);}
        });
        source.addEventListener('access.revoked',()=>{
            if(source===stream){stop();items.value=[];notifyError('任务访问权限已变化，请重新打开会话');}
        });
        source.onerror=()=>{
            if(source!==stream)return;
            source.close();stream=undefined;
            timer=setTimeout(()=>void load(page.value),2500);
        };
    }
    async function load(next=1,scroll=false){
        stop();const current=controller=new AbortController();
        page.value=next;loading.value=true;error.value=null;
        try{
            const value=await agentConversationRead<{items:TaskCard[];total:number}>(conversation.value,next,current.signal);
            if(current.signal.aborted)return;
            items.value=value.items;total.value=value.total;
            if(scroll)follow(true);
            const running=items.value.filter(active);
            if(running.length===1)subscribe(running[0]);
            else if(running.length>1)timer=setTimeout(()=>void load(next),2000);
        }catch(e){if(!current.signal.aborted){items.value=[];error.value=e;}}
        finally{if(!current.signal.aborted)loading.value=false;}
    }
    watch([conversation,revision,()=>can(auth.user,'agent:read')],([id,,read])=>{
        stop();items.value=[];total.value=0;error.value=null;confirming.value='';
        if(id&&read)void load(1,true);
    },{immediate:true});
    async function cancel(task:TaskCard){
        if(cancelling.value)return;
        const id=conversation.value;
        cancelling.value=task.id;
        try{
            await agentSave('/'+task.agent_id+'/runs/'+task.id+'/cancel',{},'POST');
            if(id===conversation.value){confirming.value='';notifySuccess('已提交停止请求');await load(page.value);}
        }catch(e){if(id===conversation.value)error.value=e;}
        finally{cancelling.value='';}
    }
    function controls(){
        return <><ErrorNotice error={error.value}/>
            {!!error.value&&<Button variant="secondary" onClick={()=>void load(page.value)}>重新读取任务卡</Button>}
            {total.value>PAGE_SIZE&&<AccessPagination page={page.value} total={total.value} loading={loading.value} onPage={n=>void load(n)}/>}</>;
    }
    function card(task:TaskCard,answer:VNode|null,onOpen:()=>void,followUp:()=>void,locked:boolean,copy:()=>void){
        const running=active(task);
        return <section key={'task-'+task.id} aria-label="会话Agent任务">
            <article class="chat-message chat-message--user"><div class="chat-message-body">{task.input?.request}</div>
                <time class="chat-message-time">{shanghaiTime(task.created_at)}（北京时间）</time></article>
            <article class="chat-message chat-message--assistant">
                <div class="chat-assistant-heading"><strong>{task.agent_name||'Agent任务'}</strong>
                    {task.version_no&&<span>v{task.version_no}</span>}
                    {task.request_mode==='auto'&&<Badge>智能匹配</Badge>}
                    {task.parent_run_id&&<Badge>追问</Badge>}
                    <Badge>{running&&task.cancel_requested?'取消处理中':states[task.status]}</Badge>
                </div>
                {running&&<p role="status">{task.status==='queued'?'等待调度…':'正在执行…'} 已记录 {task.steps.length} 个步骤</p>}
                {task.status==='failed'&&<p role="alert">任务执行失败 {task.error_code}</p>}
                {task.status==='reconciling'&&<p>结果或用量待核验，系统不会自动重发调用。</p>}
                {answer}
                <details class="chat-agent-steps" open={running}><summary>执行过程与费用 · {task.steps.length} 步</summary>
                    {task.steps.map((step,i)=><p key={step.step_id}>{i+1}. {step.stage|| (step.node==='model'?'模型分析':'工具调用')} · {step.duration_ms} ms</p>)}
                    {task.costs.map(cost=><p key={cost.attempt_id}>{cost.currency===1?'CNY':'USD'} {cost.cost}{cost.status===1?'（待核验）':''}</p>)}
                    {!task.steps.length&&!task.costs.length&&<p>暂无执行记录</p>}
                </details>
                <div class="flex flex-wrap items-center gap-2">
                    {task.status==='succeeded'&&canResource(auth.user,'agent',task.agent_id,'run')&&
                        <Button variant="ghost" disabled={locked} onClick={followUp}>继续追问</Button>}
                    {task.answer&&<Button variant="ghost" onClick={copy}>复制回答</Button>}
                    <Button variant="ghost" onClick={onOpen}>查看任务详情</Button>
                    {running&&!task.cancel_requested&&can(auth.user,'agent:run')&&canResource(auth.user,'agent',task.agent_id,'run')&&
                        (confirming.value===task.id?<><span>停止后保留已产生的费用。</span>
                            <Button busy={cancelling.value===task.id} onClick={()=>void cancel(task)}>确认停止</Button>
                            <Button variant="ghost" onClick={()=>confirming.value=''}>取消</Button></>:
                            <Button variant="secondary" onClick={()=>confirming.value=task.id}>停止任务</Button>)}
                </div>
            </article>
        </section>;
    }
    return {items,controls,card};
}

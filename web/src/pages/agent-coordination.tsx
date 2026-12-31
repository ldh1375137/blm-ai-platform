import { WorkflowCanvas } from './agent-workflow';
import type { Graph } from './agent-workflow';
import { defineComponent, ref } from 'vue';
import { ArrowDown, ArrowUp, Bot, CheckCheck, GitBranch, ListChecks, Trash2 } from '@lucide/vue';

interface Node { agent_id:string; goal:string; when_contains:string }
export interface Member { id:string; name:string; specialty:string; version:number; model_id:string }
export interface Coordination {
    mode:'single'|'team'|'flow'|'graph'; workflow?:Graph|null; specialty:string; delegatable:boolean; review:boolean; nodes:Node[];
}
export const defaults = ():Coordination => ({mode:'single',specialty:'',delegatable:false,review:false,nodes:[]});
export const modes = {single:'普通 Agent', team:'协同 Agent', flow:'固定工作流', graph:'可视化工作流'};

export const CoordinationEditor = defineComponent((props:{
    models:{id:string;name:string}[]; tools:{name:string;title:string}[]; onBusy:(busy:boolean)=>void;
    readonly?:boolean; config:Coordination; choices:Member[]; parent:string; model:string;
}) => {
    const dragged = ref<number>();
    let savedGraph:Graph|undefined;
    let savedNodes:Node[]=[];
    function move(from:number, to:number) {
        const nodes=props.config.nodes;
        if (!nodes[from] || !nodes[to] || from===to) return;
        nodes.splice(to,0,nodes.splice(from,1)[0]);
        nodes[0].when_contains='';
    }
    return ()=>{
        const c=props.config;
        const candidates=props.choices.filter(m=>m.id!==props.parent);
        return <section class="space-y-3 rounded border border-line p-3 text-sm">
            <label class="block">执行模式<select aria-label="执行模式" class="ui-select mt-1" value={c.mode} onChange={event=>{
                if(c.workflow)savedGraph=c.workflow;
                if(c.nodes.length)savedNodes=c.nodes;
                c.mode=(event.target as HTMLSelectElement).value as Coordination['mode'];
                c.workflow=c.mode==='graph'?(savedGraph??{nodes:[],edges:[]}):null;
                if(c.mode==='single'||c.mode==='graph'){c.nodes=[];c.review=false;c.delegatable=false;}
                else c.nodes=savedNodes;
                if(c.mode!=='single')c.delegatable=false;
                if(c.mode==='team')c.nodes.forEach(n=>n.when_contains='');
            }}>{Object.entries(modes).map(([key,label])=><option key={key} value={key}>{label}</option>)}</select></label>
            <label class="block">擅长领域<input class="ui-input mt-1" value={c.specialty} maxlength={300} required={c.delegatable}
                placeholder="例如：分析库存分配与缺货原因" onInput={event=>c.specialty=(event.target as HTMLInputElement).value}/></label>
            {c.mode==='graph'&&c.workflow?<WorkflowCanvas readonly={props.readonly} graph={c.workflow} members={props.choices.filter(m=>m.id!==props.parent)}
                models={props.models} tools={props.tools} model={props.model} onBusy={props.onBusy}/>:c.mode==='single'?<label><input type="checkbox" checked={c.delegatable} onChange={event=>c.delegatable=(event.target as HTMLInputElement).checked}/> 允许其他 Agent 在授权范围内调用发布版本</label>:<>
                <p class="text-muted">仅列出已开放协同且有权运行的成员，沿用各自发布模型。最多 5 个，主任务需覆盖成员工具，预算不能超过成员限制。</p>
                <div class="flex items-center gap-2 text-brand">{c.mode==='team'?<ListChecks size={16}/>:<GitBranch size={16}/>}
                    {c.mode==='team'?'自动规划 · 按问题选择成员和执行顺序':props.readonly?'顺序执行':'顺序执行 · 拖动节点或用箭头排序'}</div>
                {c.nodes.map((node,index)=>{
                    const member=candidates.find(m=>m.id===node.agent_id);
                    return <div key={node.agent_id} class="space-y-2 rounded border border-line p-3"
                        draggable={!props.readonly&&c.mode==='flow'} onDragstart={()=>dragged.value=index} onDragend={()=>dragged.value=undefined}
                        onDragover={event=>event.preventDefault()} onDrop={event=>{event.preventDefault();if(dragged.value!==undefined)move(dragged.value,index);}}>
                        <div class="flex items-center gap-2"><Bot size={16}/><strong class="grow">{index+1}. {member?member.name+' · v'+member.version:props.readonly?'成员不可用或无权限':'成员不可用，请移除'}</strong>
                            {!props.readonly&&c.mode==='flow'&&<>
                                <button type="button" aria-label="上移" disabled={!index} onClick={()=>move(index,index-1)}><ArrowUp size={16}/></button>
                                <button type="button" aria-label="下移" disabled={index===c.nodes.length-1} onClick={()=>move(index,index+1)}><ArrowDown size={16}/></button>
                            </>}
                            {!props.readonly&&<button type="button" aria-label="移除成员" onClick={()=>{c.nodes.splice(index,1);if(c.nodes.length)c.nodes[0].when_contains='';}}><Trash2 size={16}/></button>}
                        </div>
                        <input class="ui-input" aria-label="节点职责" required maxlength={500} placeholder="节点职责" value={node.goal} onInput={event=>node.goal=(event.target as HTMLInputElement).value}/>
                        {index>0&&c.mode==='flow'&&<label class="block">上一执行节点的回答包含<input class="ui-input mt-1" placeholder="留空始终执行，不匹配则跳过" maxlength={100}
                            value={node.when_contains} onInput={event=>node.when_contains=(event.target as HTMLInputElement).value}/></label>}
                    </div>;
                })}
                {!props.readonly&&<select class="ui-select" aria-label="添加成员" disabled={c.nodes.length>=5} required={!c.nodes.length} value="" onChange={event=>{
                    const field=event.target as HTMLSelectElement;
                    const member=candidates.find(m=>m.id===field.value);
                    if(member)c.nodes.push({agent_id:member.id,goal:member.specialty,when_contains:''});
                    field.value='';
                }}><option value="" disabled>添加已发布成员</option>{candidates.filter(m=>!c.nodes.some(n=>n.agent_id===m.id)).map(m=>
                    <option key={m.id} value={m.id}>{m.name} · {m.specialty}</option>)}</select>}
                <label class="block"><input type="checkbox" checked={c.review} onChange={e=>c.review=(e.target as HTMLInputElement).checked}/> 汇总前复核证据（额外调用一次模型）</label>
                <div class="flex items-center gap-2 text-brand"><CheckCheck size={16}/>{c.review?'复核 → ':''}汇总回答</div>
            </>}
        </section>;
    };
},{name:'CoordinationEditor',props:['readonly','config','choices','parent','model','tools','models','onBusy']});

const labels:Record<string,string>={name:'名称',description:'用途',instructions:'任务说明',model:'模型路由',skills:'技能',tools:'工具',limits:'运行限制',coordination:'协同与工作流',graph:'执行图'};
export function compareVersions(before:Record<string,unknown>, after:Record<string,unknown>){
    const keys=[...new Set([...Object.keys(before),...Object.keys(after)])].filter(key=>JSON.stringify(before[key])!==JSON.stringify(after[key]));
    return keys.length?<div class="space-y-3">{keys.map(key=><section key={key}><strong>{labels[key]||key}</strong>
        <div class="grid gap-2 sm:grid-cols-2">{[before,after].map((row,i)=><pre key={i} class="whitespace-pre-wrap break-all rounded border border-line p-2">{JSON.stringify(row[key],null,2)??'未设置'}</pre>)}</div>
    </section>)}</div>:<p>两个版本的配置一致</p>;
}

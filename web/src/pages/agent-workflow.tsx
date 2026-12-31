import { notifyError, notifySuccess } from '../components/tips';
import { computed, defineComponent, ref, shallowRef, watch } from 'vue';
import { Bot, BrainCircuit, GitBranch, Merge, Play, Trash2, Wrench, X } from '@lucide/vue';
import { agentSave } from '../lib/api';
import { Button, ErrorNotice } from '../components/ui';
import type { Member } from './agent-coordination';

const types = {
    agent: ['Agent', Bot], model: ['模型', BrainCircuit], tool: ['MCP 工具', Wrench],
    condition: ['条件判断', GitBranch], merge: ['结果汇聚', Merge],
} as const;
type Kind = keyof typeof types;
interface Node {
    id:string; title:string; kind:Kind; target:string; mapping:string; match:string; x:number; y:number;
}
type Branch = 'always'|'yes'|'no';
interface Edge { source:string; target:string; branch:Branch }
export interface Graph { nodes:Node[]; edges:Edge[] }
interface Trace { id:string; active:boolean; branch?:Branch; input:unknown; output:unknown }
const branches = {yes:'命中', no:'未命中', always:'输出'};
const kinds = Object.keys(types) as Kind[];
const ports = (node:Node):Branch[] => node.kind==='condition'?['yes','no']:['always'];
const portY = (branch:Branch) => branch==='yes'?28:branch==='no'?58:43;

export const WorkflowCanvas = defineComponent((props:{
    graph:Graph; members:Member[]; models:{id:string; name:string}[]; model:string;
    readonly?:boolean; tools:{name:string;title:string}[]; onBusy:(value:boolean)=>void;
})=>{
    const viewport=ref<HTMLDivElement>();
    const activeId=ref(props.graph.nodes[0]?.id??'');
    const link=ref<Omit<Edge,'target'>>();
    const error=shallowRef<unknown>();
    const trial=ref(false), busy=ref(false), question=ref(''), samples=ref<Record<string,string>>({});
    const trace=ref<Trace[]>([]);
    const find=(id:string)=>props.graph.nodes.find(n=>n.id===id);
    const selected=computed(()=>find(activeId.value));
    const size=computed(()=>({
        width:Math.max(720,...props.graph.nodes.map(n=>n.x+236)),
        height:Math.max(390,...props.graph.nodes.map(n=>n.y+122)),
    }));
    let drag:{id:string;dx:number;dy:number}|undefined;
    watch([()=>props.graph,question,samples],()=>{trace.value=[];error.value=undefined;},{deep:true});
    function add(kind:Kind){
        const view=viewport.value!;
        let i=1;
        while(find('n'+i))i++;
        let x=Math.round(view.scrollLeft)+20,y=Math.round(view.scrollTop)+22;
        while(props.graph.nodes.some(n=>Math.abs(n.x-x)<208&&Math.abs(n.y-y)<96)){
            x+=232;
            if(x>view.scrollLeft+view.clientWidth-196){x=Math.round(view.scrollLeft)+20;y+=112;}
        }
        const node={id:'n'+i,kind,title:types[kind][0]+' '+i,x:Math.min(x,3000),y:Math.min(y,2000),
            target:kind==='model'&&props.model!=='0'?props.model:'',match:'',
            mapping:kind==='tool'?'{}':''};
        props.graph.nodes.push(node);
        notifySuccess('节点已添加');
        activeId.value=node.id;
        link.value=undefined;
        requestAnimationFrame(()=>view.scrollTo({top:Math.max(0,node.y-190),left:Math.max(0,node.x-330)}));
    }
    function connect(target:string){
        const start=link.value;
        link.value=undefined;
        if(!start){activeId.value=target;return;}
        const edges=props.graph.edges;
        if(edges.some(e=>e.source===start.source&&e.target===target)){
            notifyError('这两个节点已经连接');return;
        }
        const visited=new Set([target]);
        for(const id of visited) for(const edge of edges) if(edge.source===id)visited.add(edge.target);
        if(visited.has(start.source)){notifyError('连线会产生循环，请选择其他节点');return;}
        edges.push({...start,target});
        notifySuccess('节点已连接');
        activeId.value=target;
    }
    function remove(node:Node){
        const graph=props.graph;
        graph.edges=graph.edges.filter(e=>e.source!==node.id&&e.target!==node.id);
        graph.nodes=graph.nodes.filter(n=>n.id!==node.id);
        delete samples.value[node.id];
        notifySuccess('节点已移除');
        activeId.value=graph.nodes[0]?.id??'';
        link.value=undefined;
    }
    async function debug(){
        busy.value=true;props.onBusy(true);trace.value=[];error.value=undefined;
        try{
            const result=await agentSave<{trace:Trace[]}>('/workflow-debug',{workflow:props.graph,question:question.value,samples:samples.value});
            trace.value=result.trace; notifySuccess('模拟调试完成');
        }catch(err){error.value=err;}
        finally{busy.value=false;props.onBusy(false);}
    }
    function draw(edge:Edge){
        const from=find(edge.source)!,to=find(edge.target)!;
        const x=from.x+184,y=from.y+portY(edge.branch),tx=to.x-5,ty=to.y+43;
        const bend=Math.max(32,Math.abs(tx-x)*0.45);
        const path=`M ${x} ${y} C ${x+bend} ${y}, ${tx-bend} ${ty}, ${tx} ${ty}`;
        return <path key={edge.source+edge.target} d={path} fill="none" stroke={edge.branch==='no'?'#d46b08':'#5686df'}
            stroke-width="1.8" marker-end="url(#workflow-arrow)"/>;
    }
    function card(node:Node){
        const Icon=types[node.kind][1];
        const outcome=trace.value.find(v=>v.id===node.id);
        return <div key={node.id} class={['wf-node',node.id===activeId.value&&'is-current',outcome&&(outcome.active?'is-done':'is-skipped')]}
            style={{left:node.x+'px',top:node.y+'px'}} data-node={node.id}>
            <button type="button" class="wf-node-body" aria-label={'选择节点 '+node.id}
                onPointerdown={event=>{
                    if(link.value||event.button!==0||busy.value)return;
                    const el=event.currentTarget as HTMLElement;
                    el.setPointerCapture(event.pointerId);
                    drag={id:node.id,dx:event.clientX-node.x,dy:event.clientY-node.y};
                }}
                onPointermove={event=>{
                    if(drag?.id!==node.id||!event.buttons)return;
                    node.x=Math.max(8,Math.min(3000,Math.round(event.clientX-drag.dx)));
                    node.y=Math.max(8,Math.min(2000,Math.round(event.clientY-drag.dy)));
                }}
                onPointerup={()=>drag=undefined} onPointercancel={()=>drag=undefined} onClick={()=>connect(node.id)}>
                <span class="flex items-center gap-1 text-brand"><Icon size={15}/>{node.id} · {types[node.kind][0]}</span>
                <strong class="block truncate">{node.title}</strong>
                <span class="text-xs text-muted">{outcome?(outcome.active?'已模拟':'已跳过'):link.value?'点击接入':'拖动位置'}</span>
            </button>
            {ports(node).map(branch=><button type="button" key={branch} class="wf-port" style={{top:(portY(branch)-11)+'px'}}
                aria-label={node.id+branches[branch]} onClick={()=>link.value={source:node.id,branch}}>{branches[branch]} ›</button>)}
        </div>;
    }
    function inspector(n:Node){
        const upstream=props.graph.edges.filter(e=>e.target===n.id);
        const available=n.kind==='agent'?props.members.map(m=>({id:m.id,name:m.name+' · v'+m.version})):
            n.kind==='model'?props.models:props.tools.map(t=>({id:t.name,name:t.title}));
        const outcome=trace.value.find(v=>v.id===n.id);
        return <div class="space-y-3" key={n.id}>
            <div class="flex items-center justify-between"><strong>{props.readonly ? n.title : n.id} · 节点设置</strong>
                {!props.readonly&&<button type="button" aria-label="删除节点" onClick={()=>remove(n)}><Trash2 size={16}/></button>}</div>
            <label class="block">名称<input class="ui-input" required maxlength={60} value={n.title} onInput={e=>n.title=(e.target as HTMLInputElement).value}/></label>
            {['agent','model','tool'].includes(n.kind)&&<label class="block">选择{types[n.kind][0]}
                <select class="ui-select" required value={n.target} onChange={e=>n.target=(e.target as HTMLSelectElement).value}>
                    <option value="" disabled>{n.kind==='tool'?'先勾选下方只读工具':'请选择'}</option>
                    {available.map(v=><option key={v.id} value={v.id}>{v.name}</option>)}
                    {n.target&&!available.some(v=>v.id===n.target)&&<option value={n.target}>{props.readonly?'不可用或无权限':'已不可用，请重新选择'}</option>}
                </select></label>}
            {n.kind==='condition'&&<label class="block">包含关键词<input class="ui-input" required maxlength={200} value={n.match} onInput={e=>n.match=(e.target as HTMLInputElement).value}/></label>}
            <label class="block">{n.kind==='tool'?'工具参数（JSON）':'输入映射'}
                <textarea class="ui-textarea" rows={3} maxlength={4000} value={n.mapping} placeholder={upstream.length?'默认接收上游结果':'默认接收任务输入'}
                    onInput={e=>n.mapping=(e.target as HTMLTextAreaElement).value}/></label>
            <p class="text-xs text-muted break-all">{'用 {{input}} 引用任务，{{n1.rows.0.id}} 读取上游字段。'}</p>
            {upstream.map(e=><div key={e.source} class="flex items-center justify-between text-xs">
                <span>{props.readonly ? props.graph.nodes.find(node=>node.id===e.source)?.title : e.source} · {branches[e.branch]} → {props.readonly ? n.title : n.id}</span>
                {!props.readonly&&<button type="button" aria-label={'断开 '+e.source+' 和 '+n.id} onClick={()=>props.graph.edges.splice(props.graph.edges.indexOf(e),1)}><X size={14}/></button>}
            </div>)}
            {trial.value&&<>
                {['agent','model','tool'].includes(n.kind)&&<label class="block">模拟输出<textarea class="ui-textarea" rows={3} maxlength={8000}
                    value={samples.value[n.id]??''} placeholder="文本或 JSON" onInput={e=>samples.value[n.id]=(e.target as HTMLTextAreaElement).value}/></label>}
                {outcome&&<pre class="whitespace-pre-wrap break-all rounded bg-gray-50 p-2 text-xs">{outcome.active?JSON.stringify({输入:outcome.input,输出:outcome.output,分支:outcome.branch&&branches[outcome.branch]},null,2):'当前分支未执行'}</pre>}
            </>}
        </div>;
    }
    return ()=>props.readonly?<div class="space-y-4">{props.graph.nodes.map(n=><section key={n.id} class="space-y-2 rounded border border-line p-3">{inspector(n)}</section>)}</div>:<div class="space-y-2">
        <div class="flex flex-wrap items-center gap-2">
            {kinds.map(kind=>{const Icon=types[kind][1];return <Button type="button" key={kind} variant="secondary"
                disabled={props.graph.nodes.length>=12} onClick={()=>add(kind)}><Icon size={14}/> 添加{types[kind][0]}</Button>;})}
            <Button type="button" variant="ghost" onClick={()=>trial.value=!trial.value}>{trial.value?'退出调试':'节点调试'}</Button>
        </div>
        <p class="text-muted">{link.value?<><strong class="text-brand">{link.value.source} · {branches[link.value.branch]}，点击目标节点</strong>
            <button class="ml-3" type="button" onClick={()=>link.value=undefined}>取消连线</button></>:'点击输出端再选目标节点。无入线节点从首层开始，所有分支需连接到唯一终点。最多 12 个节点、8 层。'}</p>
        {trial.value&&<div class="flex items-center gap-2">
            <input aria-label="模拟任务" class="ui-input" maxlength={8000} placeholder="输入模拟任务，选择节点设置模拟输出，不调用模型或工具" value={question.value}
                onInput={e=>question.value=(e.target as HTMLInputElement).value}/>
            <Button type="button" disabled={!question.value.trim()||busy.value} onClick={()=>void debug()}><Play size={14}/> 模拟运行</Button>
        </div>}
        <ErrorNotice error={error.value}/>
        <div class="wf-editor">
            <div ref={viewport} class="wf-viewport">
                <div class="relative" style={{width:size.value.width+'px',height:size.value.height+'px'}}>
                    <svg width={size.value.width} height={size.value.height} aria-hidden="true" class="absolute inset-0">
                        <defs><marker id="workflow-arrow" markerWidth="6" markerHeight="6" refX="5" refY="3" orient="auto"><path d="M0 0L6 3L0 6Z" fill="#5686df"/></marker></defs>
                        {props.graph.edges.map(draw)}
                    </svg>
                    {props.graph.nodes.map(card)}
                    {!props.graph.nodes.length&&<p class="absolute left-6 top-6 text-muted">从上方添加第一个节点</p>}
                </div>
            </div>
            <aside class="wf-inspector">{selected.value?inspector(selected.value):'选中节点后配置输入与执行参数'}</aside>
        </div>
    </div>;
},{name:'WorkflowCanvas',props:['readonly','graph','members','models','model','tools','onBusy']});

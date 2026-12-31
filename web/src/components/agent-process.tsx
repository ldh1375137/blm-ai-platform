import { Check, Clock3, Copy, X, LoaderCircle, CircleAlert } from '@lucide/vue';
import { inject, ref, type VNode, type Ref } from 'vue';
import { notifyError, notifySuccess } from './tips';

export function useAgentMenu() {
    const items = inject<Ref<{path:string}[]>>('navigation',ref([]));
    return (path:string) => items.value.some(item=>item.path===path);
}

export function DetailPageHeader(props:{code:string;status?:string;actions?:VNode}) {
    async function copy(){
        try{await navigator.clipboard.writeText(props.code);notifySuccess('已复制');}
        catch{notifyError('复制失败，请手动复制');}
    }
    return <div class="agent-heading"><strong>{props.code}</strong>
        <button type="button" aria-label="复制编号" onClick={copy}><Copy size={15}/></button>
        {props.status&&<span>{props.status}</span>}<div>{props.actions}</div></div>;
}

export function ProcessSteps(props:{labels:string[];current:number;issue?:'failed'|'expired'|'running';actions?:Array<(()=>void)|undefined>;hints?:string[]}) {
    return <ol class="agent-process" aria-label="业务流程">{props.labels.map((label,i)=>{
        const state=i<props.current?'done':i===props.current?props.issue||'current':'waiting';
        const Icon=state==='done'?Check:state==='failed'?X:state==='running'?LoaderCircle:state==='expired'?CircleAlert:Clock3;
        const action=props.actions?.[i];
        return <li key={i} data-state={state} aria-current={i===props.current?'step':undefined}
            title={props.hints?.[i]||(!action&&i>props.current?'请先完成'+props.labels[props.current]:'')}>
            <button type="button" disabled={!action} onClick={action}><i><Icon size={15} class={state==='running'?'animate-spin':''}/></i>{label}</button>
        </li>;
    })}</ol>;
}

export function DetailTabs(props:{labels:string[];active:number;select:(i:number)=>void}){
    return <nav class="agent-tabs">{props.labels.map((label,i)=>label&&<button type="button" key={label}
        aria-current={props.active===i?'page':undefined} onClick={()=>props.select(i)}>{label}</button>)}</nav>;
}

export function ExecutionTimeline(props:{entries:string[]}){
    return <ol class="agent-timeline">{props.entries.map((entry,i)=><li key={i}>{entry}</li>)}</ol>;
}

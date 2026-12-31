import { computed, nextTick, onMounted, onBeforeUnmount, ref, watch, type Ref } from 'vue';
import { Bot, ChevronDown, Sparkles, X, Check } from '@lucide/vue';
import { agentRead, api, type SkillVersion } from '../lib/api';
import { AccessPagination, PAGE_SIZE } from '../components/model-access';
import { notifyError } from '../components/tips';
import { ErrorNotice } from '../components/ui';
import { modes } from './agent-coordination';

export interface AgentOption {
    id:string; name:string; code:string; description:string; mode:keyof typeof modes; version_no:number;
}

export function useChatAgent(draft:Ref<string>, enabled:Ref<boolean>, locked:Ref<boolean>,
    skillId:Ref<string>, skill:Ref<SkillVersion|undefined>, selectSkill:(id:string)=>void,
    changeMode:(mode:'skill'|'agent'|'chat')=>void){
    type Kind = 'Skill' | 'Agent';
    const kind = ref<Kind>('Agent');
    const selected=ref<AgentOption>(),open=ref(false),query=ref(''),options=ref<(AgentOption|SkillVersion)[]>([]);
    const page=ref(1),total=ref(0),cursor=ref(0),loading=ref(false),error=ref<unknown>();
    const mention=computed(()=>/^\s*[/／]/.test(draft.value)?'Skill':
        enabled.value && /^\s*[@＠]/.test(draft.value)?'Agent':null);
    let controller:AbortController|undefined,timer:ReturnType<typeof setTimeout>|undefined;
    function close(){
        controller?.abort();clearTimeout(timer);open.value=false;loading.value=false;
    }
    function outside(event:PointerEvent){
        if(open.value && event.target instanceof Element && !event.target.closest('.chat-agent-panel,.chat-agent-trigger'))close();
    }
    onMounted(()=>document.addEventListener('pointerdown',outside));
    onBeforeUnmount(()=>{close();document.removeEventListener('pointerdown',outside);});
    function reset(){close();selected.value=undefined;}
    function focus(){void nextTick(()=>document.querySelector<HTMLTextAreaElement>('#chat-content')?.focus());}
    function load(value:string,next=1,type:Kind=kind.value){
        kind.value=type;
        controller?.abort();clearTimeout(timer);
        const current=controller=new AbortController();
        open.value=true;query.value=value;page.value=next;options.value=[];cursor.value=0;
        error.value=null;loading.value=true;
        timer=setTimeout(async()=>{
            try{
                const result=type==='Skill' ? await api.availableSkills(next,current.signal,value) :
                    await agentRead<{items:AgentOption[];total:number}>('/chat-options?page='+next+'&name='+encodeURIComponent(value),current.signal);
                if(!current.signal.aborted){options.value=result.items;total.value=result.total;}
            }catch(e){if(!current.signal.aborted)error.value=e;}
            finally{if(!current.signal.aborted)loading.value=false;}
        },value?160:0);
    }
    function input(value:string){
        draft.value=value;
        if(mention.value)load(value.trimStart().slice(1).split(/\s/)[0].slice(0,100),1,mention.value);
        else close();
    }
    function choose(item:AgentOption|SkillVersion){
        if(locked.value)return;
        if(mention.value===kind.value){
            const raw=draft.value.trimStart().slice(1);
            const name=[item.name,item.code].find(key=>raw.startsWith(key));
            draft.value=(name?raw.slice(name.length):raw.replace(/^\S+/, '')).trimStart();
        }
        if('version' in item){changeMode('skill');selectSkill(item.id);}
        else {changeMode('agent');selected.value=item;}
        close();focus();
    }
    function key(event:KeyboardEvent){
        if (event.target instanceof Element && !event.target.matches('#chat-content,.chat-agent-panel input.ui-input') && event.key!=='Escape') return false;
        if(!open.value||event.isComposing||event.keyCode===229)return false;
        if(event.key==='Escape'){close();focus();}
        else if(event.key==='ArrowDown'||event.key==='ArrowUp'){
            const length=options.value.length;
            if(length)cursor.value=(cursor.value+(event.key==='ArrowDown'?1:-1)+length)%length;
            void nextTick(()=>document.querySelector('.chat-agent-list .is-current')?.scrollIntoView({block:'nearest'}));
        }else if(event.key==='Enter'&&!event.shiftKey){
            const choice=options.value[cursor.value];
            if(choice&&!event.repeat)choose(choice);
        }else return false;
        event.preventDefault();return true;
    }
    watch(enabled,allowed=>{if(!allowed)reset();});
    function trigger(type:Kind='Agent'){
        const isAgent=type==='Agent';
        if(isAgent&&!enabled.value)return null;
        const item=isAgent?selected.value:skill.value;
        const active=isAgent?!!item:!!skillId.value;
        const expanded=open.value&&kind.value===type;
        const label=item?(isAgent?'@':'')+item.name+' · v'+('version' in item?item.version:item.version_no):active?'Skill 待核对':type;
        return <div class="chat-agent-trigger">
            <button type="button" id={isAgent?'chat-agent':'chat-skill'} aria-label={'选择 '+type} aria-haspopup="listbox"
                title={!isAgent&&item?label+'：'+item.description:label} class={['chat-selector',active&&'is-selected']}
                disabled={locked.value} aria-expanded={expanded} onClick={()=>{
                    if(expanded){close();focus();return;}
                    load('',1,type);
                    void nextTick(()=>document.querySelector<HTMLInputElement>('.chat-agent-panel input')?.focus());
                }}>
                {isAgent?<Bot size={16}/>:<Sparkles size={16}/>}<span>{label}</span><ChevronDown size={14} aria-hidden="true"/>
            </button>
            {active&&<button type="button" class="chat-icon" aria-label={'退出 '+type} disabled={locked.value}
                onClick={()=>{changeMode('chat');focus();}}><X size={16}/></button>}
        </div>;
    }
    function panel(){
        const type=kind.value;
        if(!open.value||(type==='Agent'&&!enabled.value))return null;
        return <div class="chat-agent-panel" onKeydown={key}>
            <div class="flex items-center gap-2">
                <input id={type==='Agent'?'chat-agent-search':'chat-skill-search'} class="ui-input" aria-label={'搜索 '+type} placeholder={type==='Skill'?'按 Skill 名称前缀搜索':'搜索 Agent 名称或编码'} maxlength={100}
                    value={query.value} onInput={e=>load((e.target as HTMLInputElement).value)}/>
                <button type="button" class="chat-icon" aria-label={'关闭 '+type+' 列表'} onClick={()=>{close();focus();}}><X size={16}/></button>
            </div>
            <ErrorNotice error={error.value}/>
            <div class="chat-agent-list" role="listbox" aria-label={'已发布 '+type}>
                {options.value.map((item,i)=><button type="button" role="option" class={i===cursor.value?'is-current':''} aria-selected={item.id===(type==='Agent'?selected.value?.id:skillId.value)} key={item.id}
                    onMouseenter={()=>cursor.value=i} onClick={()=>choose(item)}>
                    <strong>{item.name} · v{'version' in item?item.version:item.version_no}</strong>
                    {'mode' in item&&<span>{modes[item.mode]}</span>}
                    {item.id===(type==='Agent'?selected.value?.id:skillId.value)&&<Check size={15}/>}
                </button>)}
                {!options.value.length&&<p class="p-3 text-muted">{loading.value?'正在读取…':error.value?'读取失败，请重新搜索':'没有匹配的可用 '+type}</p>}
            </div>
            {total.value>PAGE_SIZE&&<AccessPagination page={page.value} total={total.value} loading={loading.value} onPage={n=>load(query.value,n)}/>}
        </div>;
    }
    function unresolved(){
        if(!mention.value)return false;
        notifyError('请从列表选择 '+mention.value+'，或移除快捷指令');input(draft.value);return true;
    }
    return {selected,reset,input,key,panel,trigger,unresolved,close,open};
}

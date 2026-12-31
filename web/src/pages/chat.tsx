import { useEditorRoute } from '../components/editor-page';
import { notifyError, notifySuccess } from '../components/tips';
import { dictionaryLabel } from '../lib/dictionaries';
import { formatMoney } from '../lib/money';
import { computed, defineComponent, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue';
import { RouterLink, useRoute, useRouter } from 'vue-router';
import { Plus, Bot, Sparkles, BookOpen, WandSparkles, ArrowUp, ChevronDown, Square, Pencil, Trash2, RotateCcw, History, MessageSquare, Copy, Check, ArrowDown, Plug, Search, Atom } from '@lucide/vue';

import { Badge, Button, ErrorNotice, Field, Modal, SelectValue } from '../components/ui';
import { AccessPagination, shanghaiTime } from '../components/model-access';
import { api, ApiError } from '../lib/api';
import type { ChatMode, ChatConversation, ChatDetail, ChatMessage, ChatModel, ChatRun, ChatRunInput, Paged, SkillVersion } from '../lib/api';
import { requestKey } from '../lib/request-key';
import { useAuth } from '../auth';
import MarkdownIt from 'markdown-it';
import { AgentChatEntry } from './agent-chat-entry';
import { useAgentCards,type TaskCard } from './agent-chat-cards';
import { useChatAgent,type AgentOption } from './chat-agent-picker';
import { agentSave,agentRead,can } from '../lib/api';

const modeLabels = {
    auto:{name:'智能模式',icon:WandSparkles,hint:'自动匹配能力，Agent 执行前确认'},
    chat:{name:'普通对话',icon:MessageSquare,hint:'通用问答、翻译与内容生成'},
    skill:{name:'Skill 模式',icon:Sparkles,hint:'按指定技能的规则处理问题'},
    agent:{name:'Agent 模式',icon:Bot,hint:'分步执行任务，支持继续追问'},
    knowledge:{name:'知识库模式',icon:BookOpen,hint:'依据授权资料回答并标注来源'},
};
const modeKeys=Object.keys(modeLabels) as ChatMode[];
const markdown = new MarkdownIt({ html: false, breaks: true, linkify: true });
// 仅允许正文中的换行标签，代码块和其他原始HTML仍按文本显示
markdown.renderer.rules.text = (tokens, index) => markdown.utils.escapeHtml(tokens[index].content)
    .replace(/&lt;br\s*\/?&gt;/gi, '<br>');
markdown.renderer.rules.table_open = () => '<div class="chat-table-scroll"><table>';
markdown.renderer.rules.table_close = () => '</table></div>';

const running = (state?: string) => state === 'created' || state === 'running';
const chatOutputTokenLimit = 1024;
const stateName = (state: string) => dictionaryLabel('chat_run_status', state);

const StreamingAnswer = defineComponent({
    props: { content: { type: String, required: true }, streaming: Boolean },
    emits: ['progress'],
    setup(props, { emit }) {
        const visible = ref(props.streaming ? '' : props.content);
        const html = computed(() => markdown.render(visible.value));
        let frame: number | null = null;
        let lastPaint = 0;
        function advance(time: number) {
            frame = null;
            if (time - lastPaint >= 25) {
                const remaining = Array.from(props.content.slice(visible.value.length));
                emit('progress');
                // 按积压量调整展示速度，避免长回答逐字播放造成持续延迟
                visible.value += remaining.slice(0, Math.max(1, Math.ceil(remaining.length / 8))).join('');
                lastPaint = time;
            }
            if (visible.value !== props.content) frame = requestAnimationFrame(advance);
        }
        watch(() => props.content, content => {
            if (!content.startsWith(visible.value)) {
                if (frame !== null) cancelAnimationFrame(frame);
                frame = null;
                visible.value = content;
            } else if (content !== visible.value && frame === null) frame = requestAnimationFrame(advance);
        }, { immediate: true });
        onBeforeUnmount(() => { if (frame !== null) cancelAnimationFrame(frame); });
        return () => <div class="chat-message-body chat-markdown" innerHTML={html.value} />;
    },
});

export const ChatPage = defineComponent(() => {
    const auth = useAuth();
    const route = useRoute(); const router = useRouter();
    const selectedId = computed(() => String(route.params.conversationId ?? ''));
    const page = ref(1); const history = ref<Paged<ChatConversation> | null>(null);
    const detail = ref<ChatDetail | null>(null); const models = ref<ChatModel[]>([]);
    const model = ref(''); const draft = ref('');
    const skillId = ref(''), selectedSkill = ref<SkillVersion>();
    const skillError = shallowRef<unknown>(null);
    const selectedModel = computed(() => models.value.find(item => item.code === model.value));
    const snapshot = ref<ChatRun | null>(null); const usageDetail = ref<ChatRun | null>(null);
    const activeRun = computed(() => {
        const active = detail.value?.active_run_id;
        if (snapshot.value && (!active || snapshot.value.id === active)) return running(snapshot.value.status) ? snapshot.value.id : null;
        return active;
    });
    const loading = ref(false); const listLoading = ref(false); const pending = ref(false); const moreLoading = ref(false);
    const error = ref<unknown>(null); const listError = ref<unknown>(null); const modalError = ref<unknown>(null);
    const dialog = ref<'rename' | 'delete' | 'regenerate' | 'stop' | 'usage' | 'trace' | null>(null);
    const dialogTitle = ref(''); const modalBusy = ref(false);
    // 网络结果不明时保留原参数与幂等键，恢复按钮只重放原提交。
    const uncertain = ref<{ conversationId: string; body: ChatRunInput } | null>(null);
    const messagesBox = shallowRef<HTMLElement | null>(null);
    const historyOpen = ref(false);
    const agentTasksOpen = ref(false), agentTasksBusy = ref(false);
    const agentCardRevision=ref(0),agentCardTarget=ref<{agentId:string;runId:string}|null>(null);
    const cards=useAgentCards(selectedId,agentCardRevision,messagesBox);
    const timeline=computed(()=>[...(detail.value?.messages??[]),...cards.items.value.slice().reverse()]
        .sort((a,b)=>Date.parse(a.created_at||'')-Date.parse(b.created_at||'')));
    const canUseAgent=computed(()=>can(auth.user,'agent:read')&&can(auth.user,'agent:run'));
    const mode = ref<ChatMode>('chat');
    const historyQuery=ref(''), historyMode=ref('');
    const bases=ref<{id:string;name:string}[]>([]), base=ref(''), knowledgeNotice=ref('');
    const parent=ref(''), routing=ref(false);
    const proposal=ref<{agent:AgentOption;attempt:string;parent:string}>();
    const lastTask=computed(()=>cards.items.value[0]);
    const agentBusy=computed(()=>cards.items.value.some(task=>['queued','running'].includes(task.status)));
    const agentRetry=ref<{conversation:string;agent:AgentOption;request:string;key:string;parent:string;mode:ChatMode;attempt:string}>();
    const agentLocked=computed(()=>routing.value||agentBusy.value||modalBusy.value||loading.value||!!activeRun.value||pending.value||!!uncertain.value||!!agentRetry.value);
    const picker=useChatAgent(draft,canUseAgent,agentLocked,skillId,selectedSkill,selectSkill,changeMode);
    const chosen=picker.selected;
    const modeOpen=ref(false);
    const unavailable=computed(()=>mode.value==='agent'?!chosen.value:!selectedModel.value ||
        (mode.value==='skill'&&!selectedSkill.value)||(mode.value==='knowledge'&&!base.value));
    function changeMode(next:ChatMode){
        modeOpen.value=false;
        picker.reset();
        parent.value='';
        void selectSkill('');
        mode.value=next;
        if(next==='knowledge')void readBases();
    }
    async function readBases(saved=''){
        const id=selectedId.value;
        bases.value=[];base.value='';knowledgeNotice.value='正在读取知识库…';
        try{
            const result=await api.knowledgeBases(detailController?.signal);
            if(!alive||id!==selectedId.value||mode.value!=='knowledge')return;
            bases.value=result.items;
            base.value=result.items.find(item=>item.id===saved)?.id??'';
            knowledgeNotice.value=!result.configured?'知识库服务暂未接入':!result.items.length?'暂无已授权的知识库':'';
            if(saved&&!base.value)notifyError('原知识库已不可用，请重新选择');
        }catch(e){if(id===selectedId.value&&alive){knowledgeNotice.value='无法读取知识库';error.value=e;}}
    }
    function modeSelector(){
        const Icon=modeLabels[mode.value].icon;
        return <div class="chat-mode" onKeydown={e=>{if(e.key==='Escape')modeOpen.value=false;}}
            onFocusout={e=>{if(!(e.currentTarget as HTMLElement).contains(e.relatedTarget as Node|null))modeOpen.value=false;}}>
            <button type="button" id="chat-mode" class="chat-selector" disabled={agentLocked.value} aria-expanded={modeOpen.value}
                onClick={()=>{picker.close();modeOpen.value=!modeOpen.value;}}>
                <Icon size={16}/>{modeLabels[mode.value].name}<ChevronDown size={14}/>
            </button>
            {modeOpen.value&&<div class="chat-mode-list" aria-label="对话模式">
                {modeKeys.map(key=>{
                    const {name,icon:SymbolIcon,hint}=modeLabels[key];
                    return <button type="button" key={key} aria-pressed={mode.value===key}
                        disabled={key==='agent'&&!canUseAgent.value||key==='skill'&&!can(auth.user,'skill:read')}
                        onClick={()=>changeMode(key)}>
                        <SymbolIcon size={18}/><span>{name}<small>{hint}</small></span>{mode.value===key&&<Check size={16}/>}
                    </button>;
                })}
            </div>}
        </div>;
    }
    function taskOption(task:TaskCard):AgentOption{
        return {id:task.agent_id,name:task.agent_name||'Agent',version_no:task.version_no||1,description:'',code:'',mode:'single'};
    }
    function renderTask(task:TaskCard){
        return cards.card(task,task.answer?<StreamingAnswer content={task.answer} streaming={false}/>:null,
            ()=>void chatPage.detail(task.id,task.agent_id,'task'),()=>{
                changeMode('agent');chosen.value=taskOption(task);parent.value=task.id;
                void nextTick(()=>document.querySelector<HTMLTextAreaElement>('#chat-content')?.focus());
            },agentLocked.value,()=>void copyMessage(task.id,task.answer));
    }
    async function autoRoute(){
        const conversation=selectedId.value;
        routing.value=true;error.value=null;
        try{
            const task=lastTask.value;
            if(task?.status==='succeeded'&&timeline.value.at(-1)?.id===task.id&&/^(继续|接着|上次|刚才|那|再|剩下|其中|基于|根据上|为什么)/.test(draft.value.trim())){
                proposal.value={agent:taskOption(task),attempt:'',parent:task.id};return;
            }
            const choice=await api.chatRoute(draft.value,model.value,requestKey(),detailController?.signal);
            if(!alive||selectedId.value!==conversation)return;
            if(choice.cost)notifySuccess('意图识别费用 '+choice.cost+' '+choice.currency);
            if(choice.mode==='clarify'){notifyError('请补充查询对象和目标，或手动指定 Skill / Agent');return;}
            if(choice.mode==='knowledge'){changeMode('knowledge');return;}
            if(choice.mode==='agent'&&choice.id&&choice.name){
                proposal.value={agent:{id:choice.id,name:choice.name,version_no:choice.version_no||1,code:'',description:'',mode:'single'},
                    attempt:choice.routing_attempt||'',parent:''};return;
            }
            if(choice.mode==='skill'&&!choice.id){notifyError('未能匹配 Skill');return;}
            await send(false,false,choice.id||'',choice.routing_attempt);
        }catch(e){if(alive&&selectedId.value===conversation)error.value=e;}
        finally{routing.value=false;}
    }
    async function dispatchAgent(retry=false,agent=chosen.value,attemptId='',parentId=parent.value){
        if(!selectedId.value||pending.value||activeRun.value||!canUseAgent.value||uncertain.value)return;
        const attempt=retry?agentRetry.value:agent&&{
            conversation:selectedId.value,agent,request:draft.value.trim(),key:requestKey(),
            parent:parentId,mode:mode.value,attempt:attemptId
        };
        if(!attempt||attempt.conversation!==selectedId.value||(!retry&&agentRetry.value))return;
        if(!attempt.request||attempt.request.length>8000){notifyError('请填写 1 至 8000 字的任务要求');return;}
        picker.close();pending.value=true;error.value=null;
        try{
            await agentSave('/'+attempt.agent.id+'/runs',{version_no:attempt.agent.version_no,request:attempt.request,request_key:attempt.key,conversation_id:attempt.conversation,
                parent_run_id:attempt.parent,request_mode:attempt.mode,routing_attempt:attempt.attempt});
            if(!alive)return;
            agentRetry.value=undefined;
            if(selectedId.value===attempt.conversation){draft.value='';parent.value='';agentCardRevision.value++;
                void loadDetail(attempt.conversation,detailController?.signal).catch(e=>{if(selectedId.value===attempt.conversation)error.value=e;});}
            notifySuccess('Agent 任务已提交');
        }catch(failure){
            if(!alive)return;
            if(!(failure instanceof ApiError)||failure.status===0||failure.status>=500)agentRetry.value=attempt;
            else agentRetry.value=undefined;
            if(selectedId.value===attempt.conversation)error.value=failure;
        }finally{if(alive)pending.value=false;}
    }
    let firstSendId = '';
    function submitMessage(){
        if(agentLocked.value||picker.unresolved())return;
        if(unavailable.value){notifyError('请先选择当前模式需要的能力');return;}
        picker.close();
        if (!selectedId.value) { void createConversation(true); return; }
        if(mode.value==='auto')void autoRoute();
        else if(mode.value==='agent'){
            const last=lastTask.value;
            const previous=last?.status==='succeeded'&&last.agent_id===chosen.value?.id&&timeline.value.at(-1)?.id===last.id?last.id:'';
            void dispatchAgent(false,chosen.value,'',parent.value||previous);
        }
        else void send();
    }
    const copiedId = ref('');
    const feedbackBusy = ref(false);
    const deleteTarget = ref<ChatConversation | null>(null);
    let source: EventSource | null = null; let alive = true;
    let listController: AbortController | null = null; let detailController: AbortController | null = null;
    const modelController = new AbortController();
    let skillController: AbortController | null = null;

    async function selectSkill(id: string) {
        if (id && selectedSkill.value?.id === id) return;
        skillController?.abort(); selectedSkill.value = undefined; skillId.value = id; skillError.value = null;
        if (!id) return;
        const controller = new AbortController(); skillController = controller;
        try {
            const item = await api.availableSkill(id, controller.signal);
            if (!controller.signal.aborted) selectedSkill.value = item;
        } catch (failure) {
            if (!controller.signal.aborted) {
                skillError.value = failure;
            }
        }
    }
    watch(() => route.query.skill, id => {
        if(typeof id==='string'){mode.value='skill';void selectSkill(id);}
    }, { immediate: true });

    async function loadHistory() {
        listController?.abort(); const controller = new AbortController(); listController = controller;
        listLoading.value = true; listError.value = null;
        try { const data = await api.chatConversations(page.value, controller.signal, historyQuery.value, historyMode.value); if (!controller.signal.aborted) history.value = data; }
        catch (failure) { if (!controller.signal.aborted) listError.value = failure; }
        finally { if (!controller.signal.aborted) listLoading.value = false; }
    }
    async function loadDetail(id: string, signal?: AbortSignal, scroll = false) {
        const data = await api.chatDetail(id, signal);
        if (alive && !signal?.aborted && selectedId.value === id) {
            detail.value = data;
            if (scroll) { await nextTick(); messagesBox.value?.scrollTo({ top: messagesBox.value.scrollHeight }); }
        }
        return data;
    }
    function closeStream() { source?.close(); source = null; }
    function applySnapshot(data: ChatRun) {
        if (data.conversation_id !== selectedId.value) return;
        const box = messagesBox.value;
        const follow = !box || box.scrollHeight - box.scrollTop - box.clientHeight < 100;
        if (data.status === 'succeeded') notifySuccess('回答生成完成');
        else if (data.status === 'cancelled') notifySuccess('已停止生成');
        else if (!running(data.status)) notifyError('回答未完成，' + stateName(data.status));
        snapshot.value = data;
        if (dialog.value === 'trace' && usageDetail.value?.id === data.id) usageDetail.value = data;
        const item = detail.value?.messages.find(entry => entry.id === data.message_id);
        if (item) { item.content = data.content; item.status = data.status; item.actual_model = data.actual_model; item.in_context = data.status === 'succeeded' && item.chat_config?.execution_mode !== 'knowledge'; item.fallback = data.fallback; }
        if (follow) void nextTick(() => messagesBox.value?.scrollTo({ top: messagesBox.value.scrollHeight }));
    }
    async function subscribe(id: string, signal?: AbortSignal) {
        closeStream();
        const current = await api.chatRun(id, signal);
        if (!alive || signal?.aborted || current.conversation_id !== selectedId.value) return;
        applySnapshot(current);
        if (!running(current.status)) { await loadDetail(current.conversation_id, signal); return; }
        const events = new EventSource(`/api/v1/chat/runs/${encodeURIComponent(id)}/events`); source = events;
        const update = (event: Event) => {
            if (source !== events) return;
            try {
                const data = JSON.parse((event as MessageEvent<string>).data) as ChatRun;
                applySnapshot(data);
                if (!running(data.status)) {
                    closeStream();
                    void loadDetail(data.conversation_id, detailController?.signal).catch(failure => { if (alive && selectedId.value === data.conversation_id) error.value = failure; });
                    void loadHistory();
                }
            } catch { closeStream(); error.value = '回答订阅格式异常，请重新打开会话；不会重新调用模型。'; }
        };
        for (const name of ['run.started', 'run.snapshot', 'model.selected', 'message.delta', 'usage.updated', 'run.completed', 'run.failed']) events.addEventListener(name, update);
        events.onerror = () => {
            if (source !== events) return;
            if (events.readyState === EventSource.CLOSED) { closeStream(); error.value = '运行订阅已断开，请重新打开会话；生成可能仍在继续。'; }
        };
    }
    watch(page, () => void loadHistory(), { immediate: true });
    watch(selectedId, (id, _previous, onCleanup) => {
        closeStream(); detailController?.abort();
        const controller = new AbortController(); detailController = controller;
        const firstSend = !!id && firstSendId === id;
        firstSendId = '';
        if (!firstSend) {
            proposal.value=undefined;modeOpen.value=false;parent.value='';
            picker.reset(); draft.value = '';mode.value=route.query.skill?'skill':'chat';
            if(!route.query.skill)void selectSkill('');
        }
        detail.value = null; snapshot.value = null; error.value = null; dialog.value = null;
        loading.value = !!id;
        if (id) void loadDetail(id, controller.signal, true).then(async data => {
            if (firstSend && !controller.signal.aborted && !data.active_run_id) {
                loading.value = false;
                submitMessage();
                return;
            }
            if(controller.signal.aborted)return;
            const config=data.chat_config;
            const latest = config?.model||data.messages.at(-1)?.model;
            if (!controller.signal.aborted && latest && models.value.some(item => item.code === latest)) model.value = latest;
            if(!route.query.skill){
                const savedSkill=config?.skill_id||data.messages.at(-1)?.skill?.id;
                mode.value=config?.request_mode??(savedSkill?'skill':'chat');
                if(mode.value==='skill')void selectSkill(savedSkill||'');
                if(mode.value==='knowledge')void readBases(config?.knowledge_base_id);
                if(mode.value==='agent'&&!canUseAgent.value){
                    mode.value='chat';notifyError('当前没有 Agent 调用权限，请选择其他模式');
                }
                if(mode.value==='agent'&&config?.agent_id&&canUseAgent.value){
                    const result=await agentRead<{items:AgentOption[]}>('/chat-options?name='+encodeURIComponent(config.agent_name||''),controller.signal);
                    if(controller.signal.aborted)return;
                    chosen.value=result.items.find(a=>a.id===config.agent_id);
                    if(!chosen.value)notifyError('原 Agent 已不可用，请重新选择');
                }
            }
            if (!controller.signal.aborted && data.active_run_id) await subscribe(data.active_run_id, controller.signal);
        }).catch(failure => { if (!controller.signal.aborted) error.value = failure; })
            .finally(() => { if (!controller.signal.aborted) loading.value = false; });
        onCleanup(() => { controller.abort(); closeStream(); });
    }, { immediate: true });
    onMounted(() => {
        void api.chatModels(modelController.signal).then(data => {
            if (modelController.signal.aborted) return;
            models.value = data.items;
            const latest = detail.value?.chat_config?.model||detail.value?.messages.at(-1)?.model;
            model.value = data.items.find(item => item.code === latest)?.code ?? data.items[0]?.code ?? '';
        }).catch(failure => { if (!modelController.signal.aborted) error.value = failure; });
    });
    onBeforeUnmount(() => { alive = false; closeStream(); listController?.abort(); detailController?.abort(); modelController.abort(); skillController?.abort(); });

    function openDialog(value: typeof dialog.value, target?: ChatConversation) {
        modalError.value = null; dialogTitle.value = detail.value?.title ?? '新对话';
        deleteTarget.value = value === 'delete' ? target ?? detail.value : null; dialog.value = value;
    }
    async function refresh() {
        if (!selectedId.value) return;
        loading.value = true; error.value = null;
        try { const data = await loadDetail(selectedId.value, detailController?.signal); if (data.active_run_id) await subscribe(data.active_run_id, detailController?.signal); }
        catch (failure) { if (alive) error.value = failure; }
        finally { if (alive) loading.value = false; }
    }
    async function older() {
        const id = selectedId.value; const first = detail.value?.messages[0]?.sequence;
        if (!first) return;
        moreLoading.value = true;
        try {
            const data = await api.chatDetail(id, detailController?.signal, first);
            if (selectedId.value === id && detail.value) { detail.value.messages = [...data.messages, ...detail.value.messages]; detail.value.has_more = data.has_more; }
        } catch (failure) { if (alive) error.value = failure; }
        finally { if (alive) moreLoading.value = false; }
    }
    async function send(regenerate = false, retry = false, matchedSkill='', routingAttempt='') {
        if (pending.value || !selectedId.value) return;
        if (!retry && !selectedModel.value) {
            const message = '请选择有效模型。';
            if (regenerate) modalError.value = message; else error.value = message;
            return;
        }
        if (!retry && mode.value==='skill' && (!skillId.value || !selectedSkill.value)) {
            error.value = '所选Skill暂不可用，请重新选择或明确切换为普通对话。';
            return;
        }
        const id = selectedId.value;
        const body = retry && uncertain.value?.conversationId === id ? uncertain.value.body : {
            request_key: requestKey(), model: model.value, max_tokens: Math.min(selectedModel.value!.max_tokens, chatOutputTokenLimit),
            content: regenerate ? '' : draft.value, regenerate, skill_id: matchedSkill||skillId.value,
            request_mode: mode.value, routing_attempt:routingAttempt,
            knowledge_base_id:mode.value==='knowledge'?base.value:'',
            parent_run_id:mode.value!=='knowledge'&&lastTask.value?.status==='succeeded'&&timeline.value.at(-1)?.id===lastTask.value.id?lastTask.value.id:'',
        };
        pending.value = true; error.value = null; modalError.value = null;
        let accepted = false;
        try {
            const result = await api.createChatRun(id, body); notifySuccess('消息已提交');
            accepted = true;
            uncertain.value = null;
            if (!alive || selectedId.value !== id) return;
            draft.value = ''; dialog.value = null;
            await loadDetail(id, detailController?.signal, true);
            await subscribe(result.id, detailController?.signal);
            void loadHistory();
        } catch (failure) {
            if (!alive) return;
            if (accepted || !(failure instanceof ApiError) || failure.status === 0 || failure.status >= 500) uncertain.value = { conversationId: id, body };
            if (selectedId.value === id) error.value = failure;
            if (dialog.value === 'regenerate') modalError.value = failure;
        } finally { if (alive) pending.value = false; }
    }
    async function saveDialog(event?: SubmitEvent) {
        event?.preventDefault(); if (modalBusy.value) return;
        const mode = dialog.value; const current = detail.value;
        modalBusy.value = true; modalError.value = null;
        try {
            if (current && mode === 'rename') {
                await api.renameChat(current.id, dialogTitle.value, current.version); notifySuccess('会话已重命名');
                if (alive) { dialog.value = null; await refresh(); void loadHistory(); }
            } else if (deleteTarget.value && mode === 'delete') {
                const target = deleteTarget.value;
                await api.deleteChat(target.id, target.version); notifySuccess('会话已删除');
                if (alive) {
                    dialog.value = null; deleteTarget.value = null;
                    if(agentRetry.value?.conversation===target.id)agentRetry.value=undefined;
                    if (uncertain.value?.conversationId === target.id) uncertain.value = null;
                    if (selectedId.value === target.id) await router.push('/chat');
                    if (history.value?.items.length === 1 && page.value > 1) page.value--;
                    else void loadHistory();
                }
            } else if (mode === 'stop' && activeRun.value) {
                await api.stopChatRun(activeRun.value); notifySuccess('已请求停止生成');
                if (alive) { dialog.value = null; await refresh(); }
            }
        } catch (failure) { if (alive) modalError.value = failure; }
        finally { if (alive) modalBusy.value = false; }
    }
    const chatPage = useEditorRoute({
        ready: () => !loading.value,
        active: () => dialog.value === 'usage' || dialog.value === 'trace' || !!agentCardTarget.value && agentTasksOpen.value,
        busy: () => modalBusy.value || agentTasksBusy.value,
        close() {
            dialog.value = null;
            usageDetail.value = null;
            if (agentCardTarget.value) {
                agentTasksOpen.value = false;
                agentCardTarget.value = null;
                agentCardRevision.value++;
            }
        },
        detail(id, parent, section) {
            if (!detail.value) return false;
            if (section === 'task' && can(auth.user,'agent:read') && /^\d+$/.test(parent) && /^\d+$/.test(id)) {
                agentCardTarget.value = { agentId: parent, runId: id };
                agentTasksOpen.value = true;
                return true;
            }
            if ((section !== 'usage' && section !== 'trace') ||
                !detail.value.messages.some(item => item.role === 'assistant' && item.run_id === id)) return false;
            void showUsage(id, section);
            return true;
        },
    });
    async function showUsage(id: string, mode: 'usage' | 'trace' = 'usage') {
        openDialog(mode); usageDetail.value = null; modalBusy.value = true;
        try { const data = await api.chatRun(id, detailController?.signal); if (alive && dialog.value === mode) usageDetail.value = data; }
        catch (failure) { if (alive) modalError.value = failure; }
        finally { if (alive) modalBusy.value = false; }
    }
    function usageView(data: ChatRun) {
        return <div class="grid gap-2 text-sm"><p>状态：{stateName(data.status)}</p><p>逻辑模型：{data.model}</p><p>实际模型：{data.actual_model || (data.attempt_id ? '待核对' : '尚未调用')}</p>
            {data.skill && <p>Skill：{data.skill.name} · v{data.skill.version}</p>}
            <p class="break-all">调用记录：{data.attempt_id || '未预占'}</p>
            {data.fallback && <p>已切换备用模型，原因：{data.fallback_reason}</p>}
            {!!data.attempts?.length ? data.attempts.map(attempt => <div key={attempt.id} class="grid gap-1 border-t border-line pt-2">
                <p>{attempt.routing?.fallback_reason ? '备用尝试' : '主尝试'}：{attempt.routing?.actual_deployment.provider} / {attempt.routing?.actual_deployment.model || data.actual_model}</p>
                <p>输入 {attempt.prompt_tokens} / 输出 {attempt.completion_tokens} Token</p>
                <p>{attempt.pending ? `费用待核对，保留预占 ${formatMoney(attempt.reserved_amount)} ${attempt.currency}` : `估算成本：${formatMoney(attempt.cost_amount!)} ${attempt.currency}`}</p>
                {attempt.error_code && <p>异常：{attempt.error_code}</p>}
                <p class="break-all text-muted" title={attempt.routing?.provider_request_id || undefined}>调用记录：{attempt.id}</p>
            </div>) : data.usage && <><p>输入 {data.usage.prompt_tokens} / 输出 {data.usage.completion_tokens} Token</p><p>{data.usage.pending ? '费用待核对，保留预算预占' : `估算成本：${formatMoney(data.usage.cost_amount!)} ${data.usage.currency}`}</p></>}
            {data.error_message && <ErrorNotice error={data.error_message} />}<RouterLink to="/usage" class="text-brand">查看用量账本 →</RouterLink></div>;
    }
    function traceView(data: ChatRun) {
        const steps = data.execution_trace;
        return <div class="grid gap-4 text-sm">
            {data.skill && <p>Skill：{data.skill.name} · v{data.skill.version}</p>}
            <div class="chat-trace-heading"><Badge tone={data.status === 'succeeded' ? 'success' : running(data.status) ? 'neutral' : 'warning'}>{stateName(data.status)}</Badge>
                {steps?.length ? <span class="text-muted">{steps.length} 个步骤 · 按执行顺序</span> : null}</div>
            {steps == null ? <><p>此回答未记录完整调用链路，历史 MCP 明细无法追溯。</p>
                {data.attempts?.map(attempt => <p key={attempt.id}>已记录模型：{attempt.routing?.actual_deployment.provider} / {attempt.routing?.actual_deployment.model || data.model}{attempt.routing?.fallback_reason ? '（备用）' : ''}</p>)}</>
            : !steps.length ? <p>尚无调用记录。</p> : <>
                <ol class="chat-trace-flow" aria-label="实际调用流程，箭头表示执行顺序">{steps.map((step, index) => {
                    const interrupted = step.status === 'running' && !running(data.status);
                    const Icon = step.kind === 'model' ? Atom : step.kind === 'mcp' ? Plug : Search;
                    return <li key={step.id} class="chat-trace-flow-step">
                        <div class={['chat-trace-node', (interrupted || !['running', 'succeeded'].includes(step.status)) && 'chat-trace-node--warning']}>
                            <span class="chat-trace-node-icon" aria-hidden="true"><Icon size={20} /></span>
                            <div class="chat-trace-node-content">
                                <strong>{step.kind === 'model' ? step.tool_calls === 0 ? '生成回答' : step.tool_calls ? '模型分析' : '模型生成' : step.title || step.name}</strong>
                                <p class="text-muted">{step.kind === 'model' ? `${step.name} · 第 ${step.round} 轮${step.fallback ? ' · 备用' : ''}`
                                    : step.kind === 'mcp' ? `${step.business_system || step.server} · MCP 工具` : `${step.tool_count ?? '…'} 个可用工具`}</p>
                                {step.current != null && <p class="text-muted">第 {step.current} 页 · 返回 {step.returned ?? '未知'} 条 / 共 {step.total ?? '未知'} 条</p>}
                                {step.error_code && <p class="chat-trace-error">{step.error_code}</p>}
                            </div>
                            <div class="chat-trace-node-status"><Badge tone={step.status === 'succeeded' ? 'success' : !interrupted && step.status === 'running' ? 'neutral' : 'warning'}>
                                {interrupted ? '结果未记录' : step.status === 'running' ? '执行中' : stateName(step.status)}</Badge>
                                {step.duration_ms != null && <span>{step.duration_ms < 1000 ? `${step.duration_ms} ms` : `${(step.duration_ms / 1000).toFixed(2)} s`}</span>}
                            </div>
                        </div>
                        {index < steps.length - 1 && <div class="chat-trace-arrow" aria-hidden="true"><ArrowDown size={20} /></div>}
                    </li>;
                })}</ol>
                <details class="chat-trace-details"><summary>查看详细记录</summary><ol class="chat-trace-list">{steps.map(step => {
                const interrupted = step.status === 'running' && !running(data.status);
                return <li key={step.id} class="chat-trace-step">
                    <div class="chat-trace-heading"><strong>{step.id}. {step.title || step.name}</strong>
                        <span>{interrupted ? '执行中断，结果未记录' : stateName(step.status)}</span></div>
                    <p>{step.kind === 'model' ? `模型 · 第 ${step.round} 轮 · ${step.provider} / ${step.name}${step.fallback ? ' · 备用尝试' : ''}`
                        : step.kind === 'mcp' ? `MCP · ${step.server} · ${step.name}` : 'MCP 工具发现 · tools/list'}</p>
                    {step.parent_id && <p>由步骤 {step.parent_id} 的模型调用触发</p>}
                    <p class="text-muted">开始：{shanghaiTime(step.started_at)}（北京时间）
                        {step.ended_at && <> · 结束：{shanghaiTime(step.ended_at)}</>}
                        {step.duration_ms != null && <> · 耗时：{step.duration_ms} ms</>}</p>
                    {step.tool_count != null && <p>发现 {step.tool_count} 个可用工具</p>}
                    {step.tool_calls != null && <p>{step.tool_calls ? `请求调用 ${step.tool_calls} 个工具` : '返回回答正文'}</p>}
                    {step.result_bytes != null && <p>{step.status === 'succeeded' ? '工具查询成功' : '工具返回错误'} · 响应 {step.result_bytes} 字节</p>}
                    {step.current != null && <p>第 {step.current} 页 · 本页 {step.returned ?? '未知'} 条 · 共 {step.total ?? '未知'} 条
                        {step.has_more != null && (step.has_more ? ` · 下一页 ${step.next_page}` : ' · 无下一页')}</p>}
                    {step.attempt_id && <p class="text-muted">模型调用记录：{step.attempt_id}</p>}
                    {step.error_code && <p>异常：{step.error_code}</p>}
                </li>;
                })}</ol>
                    <p class="text-muted">Agent 任务的执行记录可从对应任务卡片查看。</p>
                </details>
            </>}
        </div>;
    }
    async function rateAnswer(item: ChatMessage, rating: 1 | 2) {
        const conversationId = selectedId.value;
        if (!conversationId || feedbackBusy.value) return;
        feedbackBusy.value = true;
        error.value = null;
        const signal = detailController?.signal;
        try {
            const result = await api.rateChatMessage(conversationId, item.id,
                item.feedback_rating === rating ? 0 : rating, signal);
            if (alive && selectedId.value === conversationId) {
                const current = detail.value?.messages.find(message => message.id === item.id);
                if (current) current.feedback_rating = result.rating;
                notifySuccess('反馈已保存');
            }
        } catch (failure) {
            if (alive && !signal?.aborted && selectedId.value === conversationId) error.value = failure;
        } finally {
            feedbackBusy.value = false;
        }
    }

    async function copyMessage(id: string, content: string) {
        try {
            if (navigator.clipboard?.writeText) await navigator.clipboard.writeText(content);
            else {
                const previousFocus = document.activeElement as HTMLElement | null;
                const input = document.createElement('textarea');
                input.value = content; input.readOnly = true;
                input.style.cssText = 'position:fixed;left:-9999px;top:0';
                document.body.append(input);
                try { input.select(); if (!document.execCommand('copy')) throw new Error('Copy unavailable'); }
                finally { input.remove(); previousFocus?.focus(); }
            }
            if (alive) { copiedId.value = id; notifySuccess('消息已复制'); }
        } catch { error.value = '当前浏览器不支持复制，请选中消息正文复制。'; }
    }
    async function createConversation(firstSend = false) {
        if (pending.value || modalBusy.value) return;
        modalBusy.value = true; error.value = null;
        try {
            const created = await api.createChat('新对话'); if (!alive || (firstSend && selectedId.value)) return;
            if (firstSend) firstSendId = created.id;
            else notifySuccess('会话已创建');
            if (alive) { modalBusy.value = false; historyOpen.value = false; page.value = 1; await router.push({ path: `/chat/${created.id}`, query: {} }); void loadHistory(); }
        } catch (failure) { if (alive) error.value = failure; }
        finally { if (alive) modalBusy.value = false; }
    }
    return () => <>
        {historyOpen.value && !dialog.value && <Modal title="历史会话" onClose={() => historyOpen.value = false}>
                <form class="mb-3 flex gap-2" onSubmit={event=>{event.preventDefault();page.value=1;void loadHistory();}}>
                    <input class="ui-input" maxlength={100} placeholder="搜索会话标题" value={historyQuery.value} onInput={e=>historyQuery.value=(e.target as HTMLInputElement).value}/>
                    <select class="ui-input" aria-label="按模式筛选" value={historyMode.value} onChange={e=>{historyMode.value=(e.target as HTMLSelectElement).value;page.value=1;void loadHistory();}}>
                        <option value="">全部模式</option>{modeKeys.map(key=><option value={key}>{modeLabels[key].name}</option>)}
                    </select><Button type="submit">查询</Button>
                </form>
                <ErrorNotice error={listError.value} />
                <nav aria-label="历史会话" class="chat-history-list">
                    {history.value?.items.map(item => <div key={item.id} class={['chat-history-row', selectedId.value === item.id && 'is-active']}>
                        <RouterLink to={`/chat/${item.id}`} title={item.title}
                            aria-current={selectedId.value === item.id ? 'page' : undefined} onClick={() => historyOpen.value = false}
                            class="chat-history-link">
                            <MessageSquare size={15} aria-hidden="true" /><span>{item.title}</span><small>{modeLabels[item.chat_config?.request_mode||'chat'].name}</small>{!!item.active_run_id && <span class="chat-live-dot" aria-label="生成中" />}
                        </RouterLink>
                        <button type="button" class="chat-icon" title="删除会话" aria-label={`删除会话：${item.title}`}
                            disabled={pending.value || modalBusy.value || listLoading.value || !!item.active_run_id || (selectedId.value === item.id && !!activeRun.value)}
                            onClick={() => openDialog('delete', selectedId.value === item.id ? detail.value ?? item : item)}><Trash2 size={15} /></button>
                    </div>)}
                    {!history.value?.items.length && <p class="chat-history-empty">{listLoading.value ? '正在加载…' : '你的对话会保存在这里'}</p>}
                </nav>
                <div class="chat-history-pagination"><AccessPagination page={page.value} total={history.value?.total ?? 0} loading={listLoading.value} onPage={v=>page.value=v}/></div>
                <p class="chat-history-note">会话仅本人可见</p>
        </Modal>}
        <section class="chat-workspace" aria-label="Chat 对话">
            <div class="chat-stage">
                <header class="chat-stage-heading">
                    <div class="chat-stage-title">
                        <Button variant="ghost" disabled={pending.value || modalBusy.value || routing.value} onClick={() => void createConversation()}><Plus size={16}/>新对话</Button>
                        {detail.value && detail.value.title !== '新对话' && <h2 title={detail.value.title}>{detail.value.title}</h2>}
                    </div>
                    <div class="chat-header-actions">
                    {selectedId.value && <>
                    <button type="button" class="chat-icon" title="重命名会话" aria-label="重命名会话" disabled={!detail.value || !!activeRun.value || pending.value} onClick={() => openDialog('rename')}><Pencil size={16} /></button>
                    <button type="button" class="chat-icon" title="删除会话" aria-label="删除会话" disabled={!detail.value || !!activeRun.value || pending.value} onClick={() => openDialog('delete')}><Trash2 size={16} /></button></>}
                    <Button variant="ghost" disabled={modalBusy.value||routing.value||pending.value} onClick={() => { picker.close(); historyOpen.value = true; void loadHistory(); }}><History size={16}/>历史会话</Button>
                </div></header>
                <div class="chat-notices"><ErrorNotice error={error.value} />
                    <ErrorNotice error={skillError.value} />
                    {agentRetry.value&&<div class="chat-recovery">{agentRetry.value.conversation===selectedId.value?
                        <><p>{agentRetry.value.agent.name} 的提交结果尚未确认。恢复将使用原请求号。</p>
                        <Button busy={pending.value} onClick={()=>void dispatchAgent(true)}>恢复 Agent 提交</Button></>:
                        <RouterLink to={'/chat/'+agentRetry.value.conversation}>返回原会话恢复 Agent 提交</RouterLink>}</div>}
                    {uncertain.value && uncertain.value.conversationId !== selectedId.value && <p role="alert">有一轮提交结果尚未确认，请先 <RouterLink to={`/chat/${uncertain.value.conversationId}`} class="text-brand">返回原会话恢复提交</RouterLink>。</p>}
                </div>
                {selectedId.value && !detail.value ? <div class="chat-empty"><p>{loading.value ? '正在读取会话…' : '会话读取失败，请重新打开页面或返回历史列表。'}</p>{!loading.value && <Button variant="secondary" onClick={() => void refresh()}>重试读取</Button>}</div> : <>
                    <div ref={messagesBox} role="log" aria-label="对话消息" aria-live="off" class="chat-messages">
                        <div class="chat-reading-column">
                            {cards.controls()}
                            {detail.value?.has_more && <div class="chat-older"><Button variant="ghost" busy={moreLoading.value} onClick={() => void older()}>加载更早消息</Button></div>}
                            {!timeline.value.length && <div class="chat-conversation-empty"><h3>{mode.value==='agent'?'你想让 Agent 完成什么任务？':mode.value==='skill'?'今天想使用哪项技能？':mode.value==='knowledge'?'你想查阅什么资料？':'今天有什么可以帮你？'}</h3></div>}
                            {timeline.value.map(item => 'agent_id' in item?renderTask(item):<article key={item.id} aria-label={item.role === 'user' ? '我的问题' : '助手回答'} class={['chat-message', item.role === 'user' ? 'chat-message--user' : 'chat-message--assistant']}>
                                {item.role === 'assistant' && <div class="chat-assistant-heading"><span class="chat-assistant-mark"><Atom size={20} aria-hidden="true" /></span><strong>BLM AI</strong><span>{item.actual_model || item.model}{item.fallback ? ' · 已切换备用' : ''}</span>
                                    {item.status !== 'succeeded' && <span class={['chat-message-status', !running(item.status) && 'is-warning']}>{stateName(item.status)}</span>}
                                    {!item.in_context && item.chat_config?.execution_mode!=='knowledge' && item.status === 'succeeded' && <span>历史版本</span>}
                                    {item.chat_config&&<span>{item.chat_config.request_mode==='auto'?'智能匹配 · ':''}{modeLabels[item.chat_config.execution_mode].name}</span>}
                                    {item.skill && <span>{item.skill.name} · v{item.skill.version}</span>}
                                </div>}
                                {item.role === 'assistant' && item.content
                                    ? <StreamingAnswer content={item.content} streaming={running(item.status)} onProgress={() => {
                                        const box = messagesBox.value;
                                        if (box && box.scrollHeight - box.scrollTop - box.clientHeight < 100)
                                            void nextTick(() => box.scrollTo({ top: box.scrollHeight }));
                                    }} />
                                    : <div class="chat-message-body">{item.content || (running(item.status) ? '正在等待模型回答…' : '未返回正文')}</div>}
                                {item.created_at && <time class="chat-message-time" datetime={item.created_at}
                                    aria-label={`${item.role === 'user' ? '发送时间' : '回答创建时间'}（北京时间）：${shanghaiTime(item.created_at)}`}>
                                    {shanghaiTime(item.created_at)}（北京时间）
                                </time>}
                                {item.role==='assistant'&&item.chat_config?.sources?.map((source,index)=><p class="text-muted">[{index+1}] {source}</p>)}
                                <div class="chat-message-actions">
                                    {!!item.content && <button type="button" class="chat-icon" title={copiedId.value === item.id ? '已复制' : '复制消息'} aria-label={copiedId.value === item.id ? '已复制消息' : '复制消息'} onClick={() => void copyMessage(item.id, item.content)}>{copiedId.value === item.id ? <Check size={15} /> : <Copy size={15} />}</button>}
                                    {item.role === 'assistant' && item.id === timeline.value.at(-1)?.id && !['agent','knowledge'].includes(mode.value) && item.chat_config?.execution_mode!=='knowledge' && <button type="button" class="chat-icon" title="重新生成回答" aria-label="重新生成回答" disabled={agentLocked.value||unavailable.value} onClick={() => openDialog('regenerate')}><RotateCcw size={15} /></button>}
                                    {detail.value?.feedback_enabled && item.role === 'assistant' && item.status === 'succeeded' && <>
                                        <button type="button" class="chat-text-action" aria-pressed={item.feedback_rating === 1}
                                            disabled={feedbackBusy.value} onClick={() => void rateAnswer(item, 1)}>{item.feedback_rating === 1 ? '已标为有帮助' : '有帮助'}</button>
                                        <button type="button" class="chat-text-action" aria-pressed={item.feedback_rating === 2}
                                            disabled={feedbackBusy.value} onClick={() => void rateAnswer(item, 2)}>{item.feedback_rating === 2 ? '已标为无帮助' : '无帮助'}</button>
                                    </>}
                                    {item.role === 'assistant' && <button type="button" class="chat-text-action" onClick={() => void showUsage(item.run_id, 'usage')}>用量详情</button>}
                                    {item.role === 'assistant' && <button type="button" class="chat-text-action" onClick={() => void showUsage(item.run_id, 'trace')}>调用链路</button>}
                                </div>
                            </article>)}
                        </div>
                    </div>
                    <footer class="chat-composer-area"><div class="chat-composer-column">
                        {activeRun.value && <p role="status" class="chat-generation-state">{snapshot.value?.cancel_requested ? '已请求停止，正在保存回答及处理用量…' : '正在生成回答，离开页面后仍会继续。'}</p>}
                        {snapshot.value && !running(snapshot.value.status) && snapshot.value.error_message && <ErrorNotice error={snapshot.value.error_message} />}
                        {uncertain.value?.conversationId === selectedId.value && <div class="chat-recovery"><p>提交结果尚未确认。恢复会沿用原提交，不新增调用。</p><Button variant="secondary" busy={pending.value} onClick={() => void send(false, true)}>恢复本轮提交</Button></div>}
                        {!chosen.value&&!models.value.length && <p class="chat-model-notice">{auth.user?.admin ? '暂无可用模型，请检查发布、启用状态及费率。' : <>暂无可用模型，请联系管理员配置角色的 <RouterLink to="/model-catalog?view=usage" class="text-brand">逻辑模型</RouterLink> 权限及预算。</>}</p>}
                        {mode.value==='knowledge'&&knowledgeNotice.value&&<p class="chat-model-notice">{knowledgeNotice.value}</p>}
                        {routing.value&&<p role="status">正在匹配可用能力…</p>}
                        <div class="chat-agent-anchor">{picker.panel()}</div>
                        <form class="chat-composer" onSubmit={event => { event.preventDefault();submitMessage(); }}>
                            <label for="chat-content" class="sr-only">发送给模型的文本</label><textarea id="chat-content" class="chat-textarea" rows={2} value={draft.value} maxlength={mode.value==='agent'?8000:16000} required placeholder={chosen.value?'向 '+chosen.value.name+' 布置任务…':mode.value==='knowledge'?'请输入需要从知识库查证的问题…':mode.value==='skill'?'请输入技能需要处理的问题…':'输入问题，@ 选择 Agent，/ 使用 Skill…'} disabled={agentLocked.value} onInput={event => picker.input((event.target as HTMLTextAreaElement).value)}
                                onKeydown={event => {
                                    if(picker.key(event))return;
                                    if (event.key !== 'Enter' || event.shiftKey || event.isComposing || event.keyCode === 229) return;
                                    event.preventDefault();
                                    if (!event.repeat && !activeRun.value && !pending.value && !uncertain.value && (selectedModel.value||chosen.value) && draft.value.trim()) (event.currentTarget as HTMLTextAreaElement).form?.requestSubmit();
                                }} />
                            <div class="chat-composer-toolbar">
                                {modeSelector()}
                                {mode.value==='skill'&&picker.trigger('Skill')}
                                {mode.value==='agent'&&picker.trigger()}
                                {mode.value==='knowledge'&&<select class="chat-selector" disabled={agentLocked.value||!bases.value.length} aria-label="选择知识库" value={base.value} onChange={e=>base.value=(e.target as HTMLSelectElement).value}>
                                    <option value="">选择知识库</option>{bases.value.map(k=><option value={k.id}>{k.name}</option>)}
                                </select>}
                                {mode.value!=='agent'&&<select id="chat-model" aria-label="调用模型" class="ui-select chat-model-select"
                                    disabled={agentLocked.value||!models.value.length} value={model.value} required
                                    onChange={event=>model.value=(event.target as HTMLSelectElement).value}>
                                    <SelectValue/>
                                    {!models.value.length&&<option value="">暂无可调用模型</option>}
                                    {models.value.map(item=><option key={item.code} value={item.code}>{item.name}</option>)}
                                </select>}
                                <div class="chat-composer-controls">
                                {activeRun.value ? <button type="button" class="chat-send" title="停止生成" aria-label="停止生成" disabled={snapshot.value?.cancel_requested} onClick={() => openDialog('stop')}><Square size={17} /></button> : <>
                                    <button type="submit" class="chat-send" title="发送消息（Enter）" aria-label="发送消息" aria-busy={pending.value} disabled={agentLocked.value || unavailable.value || !draft.value.trim()}>发送<ArrowUp size={16} /></button>
                                </>}
                            </div></div>
                        </form>
                        <p class="chat-composer-hint">{mode.value==='agent'?(parent.value?'正在追问选定任务':'按发布版本执行并计费，连续提问会关联上次已完成的任务'):mode.value==='auto'?'智能匹配可能产生模型费用 · Agent 执行前确认':'Enter 发送 · Shift + Enter 换行'}</p>
                    </div></footer>
                </>}
            </div>
        </section>
        {proposal.value&&<Modal title="确认执行 Agent" onClose={()=>proposal.value=undefined}>
            <p>已匹配 {proposal.value.agent.name} · v{proposal.value.agent.version_no}。{proposal.value.parent?'本次将追问上一条任务。':''}执行将按实际用量计费。</p>
            <div class="mt-4 flex justify-end gap-2"><Button variant="secondary" onClick={()=>proposal.value=undefined}>取消</Button>
            <Button onClick={()=>{const item=proposal.value!;proposal.value=undefined;void dispatchAgent(false,item.agent,item.attempt,item.parent);}}>确认执行</Button></div>
        </Modal>}
        {agentTasksOpen.value&&<Modal page={!!agentCardTarget.value} title={agentCardTarget.value ? "Agent 任务详情" : "Agent任务"} busy={agentTasksBusy.value} onClose={()=>{if(!agentTasksBusy.value){agentTasksOpen.value=false;agentCardRevision.value++;}}}><AgentChatEntry conversationId={selectedId.value||'0'} initialAgentId={agentCardTarget.value?.agentId} initialRunId={agentCardTarget.value?.runId} onBusy={value=>agentTasksBusy.value=value}/></Modal>}
        {dialog.value && <Modal title={{ rename: '重命名会话', delete: '删除会话', regenerate: '重新生成回答', stop: '停止生成', usage: '本轮调用与用量', trace: '本轮调用链路' }[dialog.value]} busy={modalBusy.value || pending.value} error={modalError.value} onClose={() => dialog.value = null}>
            {dialog.value === 'rename' ? <form onSubmit={event => void saveDialog(event)} class="grid gap-4"><Field label="会话标题" defaultValue={detail.value?.title} required maxlength={100} onInput={event => dialogTitle.value = (event.target as HTMLInputElement).value} /><Button type="submit" busy={modalBusy.value}>保存</Button></form> : dialog.value === 'usage' || dialog.value === 'trace' ? usageDetail.value ? dialog.value === 'trace' ? traceView(usageDetail.value) : usageView(usageDetail.value) : <p>正在读取明细…</p> : <div class="grid gap-4 text-sm">
                <p>{dialog.value === 'delete' ? `确认删除“${deleteTarget.value?.title ?? '新对话'}”？删除后立即清空本会话的消息正文和标题，无法恢复；调用及费用账本继续保留。` : dialog.value === 'stop' ? '将尽力停止上游生成并保存已收到的文本。厂商可能已产生费用，无法确认用量时预算仍会保留预占。' : '使用当前所选模型重新回答最后一条用户消息，将新增一次收费调用。旧回答保留为历史版本。'}</p>
                <Button busy={modalBusy.value || pending.value} onClick={() => dialog.value === 'regenerate' ? void send(true) : void saveDialog()}>{dialog.value === 'delete' ? '确认删除' : dialog.value === 'stop' ? '确认停止' : '确认重新生成'}</Button>
            </div>}
        </Modal>}
    </>;
});

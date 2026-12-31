import { useEditorRoute } from '../components/editor-page';
import { notifyError, notifySuccess } from '../components/tips';
import { dictionaryLabel } from '../lib/dictionaries';
import { formatMoney } from '../lib/money';
import { computed, defineComponent, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue';
import { RouterLink, useRoute, useRouter } from 'vue-router';
import { Plus, ArrowUp, ChevronDown, Settings2, Square, Pencil, Trash2, RotateCcw, PanelLeft, MessageSquare, Copy, Check, X, Sparkles, ArrowDown, Plug, Search, Atom } from '@lucide/vue';

import { Badge, Button, ErrorNotice, Field, Modal } from '../components/ui';
import { AccessPagination, PAGE_SIZE, shanghaiTime } from '../components/model-access';
import { api, ApiError } from '../lib/api';
import type { ChatConversation, ChatDetail, ChatMessage, ChatModel, ChatRun, ChatRunInput, Paged, SkillVersion } from '../lib/api';
import { requestKey } from '../lib/request-key';
import { useAuth } from '../auth';
import MarkdownIt from 'markdown-it';
import { AgentChatEntry } from './agent-chat-entry';
import { AgentChatCards } from './agent-chat-cards';
import { can } from '../lib/api';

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
    const skills = ref<SkillVersion[]>([]), skillId = ref(''), skillPage = ref(0), skillTotal = ref(0);
    const skillLoading = ref(false), skillError = shallowRef<unknown>(null);
    const selectedSkill = computed(() => skills.value.find(item => item.id === skillId.value));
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
    const copiedId = ref('');
    const feedbackBusy = ref(false);
    const deleteTarget = ref<ChatConversation | null>(null);
    let source: EventSource | null = null; let alive = true;
    let listController: AbortController | null = null; let detailController: AbortController | null = null;
    const modelController = new AbortController();
    let skillController: AbortController | null = null;

    async function selectSkill(id: string) {
        skillController?.abort(); skillId.value = id; skillError.value = null;
        if (!id) return;
        const controller = new AbortController(); skillController = controller;
        try {
            const item = await api.availableSkill(id, controller.signal);
            if (!controller.signal.aborted) skills.value = [...skills.value.filter(entry => entry.id !== id), item];
        } catch (failure) {
            if (!controller.signal.aborted) {
                skills.value = skills.value.filter(item => item.id !== id); skillError.value = failure;
            }
        }
    }
    async function loadSkills(target: number) {
        if (skillLoading.value) return;
        skillLoading.value = true; skillError.value = null;
        try {
            const data = await api.availableSkills(target, modelController.signal);
            if (!modelController.signal.aborted) {
                const selected = selectedSkill.value;
                skills.value = selected && !data.items.some(item => item.id === selected.id) ? [selected, ...data.items] : data.items;
                skillPage.value = data.page; skillTotal.value = data.total;
            }
        } catch (failure) { if (!modelController.signal.aborted) skillError.value = failure; }
        finally { if (alive) skillLoading.value = false; }
    }
    watch(() => route.query.skill, id => { void selectSkill(typeof id === 'string' ? id : ''); }, { immediate: true });

    async function loadHistory() {
        listController?.abort(); const controller = new AbortController(); listController = controller;
        listLoading.value = true; listError.value = null;
        try { const data = await api.chatConversations(page.value, controller.signal); if (!controller.signal.aborted) history.value = data; }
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
        if (item) { item.content = data.content; item.status = data.status; item.actual_model = data.actual_model; item.in_context = data.status === 'succeeded'; item.fallback = data.fallback; }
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
        detail.value = null; snapshot.value = null; draft.value = ''; error.value = null; dialog.value = null;
        loading.value = !!id;
        if (id) void loadDetail(id, controller.signal, true).then(async data => {
            const latest = data.messages.at(-1)?.model;
            if (!controller.signal.aborted && latest && models.value.some(item => item.code === latest)) model.value = latest;
            if (!controller.signal.aborted && !route.query.skill) void selectSkill(data.messages.at(-1)?.skill?.id ?? '');
            if (!controller.signal.aborted && data.active_run_id) await subscribe(data.active_run_id, controller.signal);
        }).catch(failure => { if (!controller.signal.aborted) error.value = failure; })
            .finally(() => { if (!controller.signal.aborted) loading.value = false; });
        onCleanup(() => { controller.abort(); closeStream(); });
    }, { immediate: true });
    onMounted(() => {
        void loadSkills(1);
        void api.chatModels(modelController.signal).then(data => {
            if (modelController.signal.aborted) return;
            models.value = data.items;
            const latest = detail.value?.messages.at(-1)?.model;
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
    async function send(regenerate = false, retry = false) {
        if (pending.value || !selectedId.value) return;
        if (!retry && !selectedModel.value) {
            const message = '请选择有效模型。';
            if (regenerate) modalError.value = message; else error.value = message;
            return;
        }
        if (!retry && skillId.value && !selectedSkill.value) {
            error.value = '所选Skill暂不可用，请重新选择或明确切换为普通对话。';
            return;
        }
        const id = selectedId.value;
        const body = retry && uncertain.value?.conversationId === id ? uncertain.value.body : {
            request_key: requestKey(), model: model.value, max_tokens: Math.min(selectedModel.value!.max_tokens, chatOutputTokenLimit),
            content: regenerate ? '' : draft.value, regenerate, skill_id: skillId.value,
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
                    <p class="text-muted">Agent任务在独立入口查看；此处仅展示当前对话执行元数据。多Agent和RAG按后续规划接入。</p>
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
    async function createConversation() {
        if (pending.value || modalBusy.value) return;
        modalBusy.value = true; error.value = null;
        try {
            const created = await api.createChat('新对话'); notifySuccess('会话已创建');
            if (alive) { historyOpen.value = false; page.value = 1; await router.push({ path: `/chat/${created.id}`, query: skillId.value ? { skill: skillId.value } : {} }); void loadHistory(); }
        } catch (failure) { if (alive) error.value = failure; }
        finally { if (alive) modalBusy.value = false; }
    }
    return () => <>
        <section class={['chat-workspace', historyOpen.value && 'is-history-open']} aria-label="Chat 对话">
            {historyOpen.value && <button type="button" class="chat-history-backdrop" aria-label="关闭历史会话" onClick={() => historyOpen.value = false} />}
            <aside class="chat-history" aria-label="会话侧栏">
                <div class="chat-history-heading"><h1>Chat 对话</h1><button type="button" class="chat-icon chat-mobile-history" aria-label="关闭历史会话" onClick={() => historyOpen.value = false}><X size={18} /></button></div>
                <Button class="chat-new" variant="secondary" busy={modalBusy.value && !dialog.value} disabled={pending.value || modalBusy.value} onClick={() => void createConversation()}><Plus size={16} />新增</Button>
                <div class="chat-history-label"><span>历史会话</span></div>
                <ErrorNotice error={listError.value} />
                <nav aria-label="历史会话" class="chat-history-list">
                    {history.value?.items.map(item => <div key={item.id} class={['chat-history-row', selectedId.value === item.id && 'is-active']}>
                        <RouterLink to={`/chat/${item.id}`} title={item.title}
                            aria-current={selectedId.value === item.id ? 'page' : undefined} onClick={() => historyOpen.value = false}
                            class="chat-history-link">
                            <MessageSquare size={15} aria-hidden="true" /><span>{item.title}</span>{!!item.active_run_id && <span class="chat-live-dot" aria-label="生成中" />}
                        </RouterLink>
                        <button type="button" class="chat-icon" title="删除会话" aria-label={`删除会话：${item.title}`}
                            disabled={pending.value || modalBusy.value || listLoading.value || !!item.active_run_id || (selectedId.value === item.id && !!activeRun.value)}
                            onClick={() => openDialog('delete', selectedId.value === item.id ? detail.value ?? item : item)}><Trash2 size={15} /></button>
                    </div>)}
                    {!history.value?.items.length && <p class="chat-history-empty">{listLoading.value ? '正在加载…' : '你的对话会保存在这里'}</p>}
                </nav>
                <div class="chat-history-pagination"><AccessPagination page={page.value} total={history.value?.total ?? 0} loading={listLoading.value} onPage={v=>page.value=v}/></div>
                <p class="chat-history-note">会话仅本人可见</p>
            </aside>
            <div class="chat-stage">
                <header class="chat-stage-heading"><div class="chat-stage-title"><button type="button" class="chat-icon chat-mobile-history" aria-label="打开历史会话" aria-expanded={historyOpen.value} onClick={() => historyOpen.value = true}><PanelLeft size={19} /></button><h2 title={detail.value?.title}>{detail.value?.title || '新对话'}</h2></div><div class="chat-header-actions">
                    {can(auth.user,'agent:read')&&<Button variant="secondary" onClick={()=>{agentCardTarget.value=null;agentTasksOpen.value=true;}}>Agent任务</Button>}
                    {selectedId.value && <>
                    <button type="button" class="chat-icon" title="重命名会话" aria-label="重命名会话" disabled={!detail.value || !!activeRun.value || pending.value} onClick={() => openDialog('rename')}><Pencil size={16} /></button>
                    <button type="button" class="chat-icon" title="删除会话" aria-label="删除会话" disabled={!detail.value || !!activeRun.value || pending.value} onClick={() => openDialog('delete')}><Trash2 size={16} /></button></>}
                </div></header>
                <div class="chat-notices"><ErrorNotice error={error.value} />
                    <ErrorNotice error={skillError.value} />
                    {uncertain.value && uncertain.value.conversationId !== selectedId.value && <p role="alert">有一轮提交结果尚未确认，请先 <RouterLink to={`/chat/${uncertain.value.conversationId}`} class="text-brand">返回原会话恢复提交</RouterLink>。</p>}
                </div>
                {!selectedId.value ? <div class="chat-empty"><div class="chat-empty-mark"><Sparkles size={28} /></div><h2>今天有什么可以帮你？</h2><p>{selectedSkill.value ? `已选择Skill：${selectedSkill.value.name} · v${selectedSkill.value.version}，新增对话后使用。` : '请从会话列表新增对话，或继续历史会话。'}</p></div>
                : !detail.value ? <div class="chat-empty"><p>{loading.value ? '正在读取会话…' : '会话读取失败，请重新打开页面或返回历史列表。'}</p>{!loading.value && <Button variant="secondary" onClick={() => void refresh()}>重试读取</Button>}</div> : <>
                    <div ref={messagesBox} role="log" aria-label="对话消息" aria-live="off" class="chat-messages">
                        <div class="chat-reading-column">
                            {can(auth.user,'agent:read')&&<AgentChatCards key={`${selectedId.value}-${agentCardRevision.value}`} conversationId={selectedId.value!} onOpen={(agentId,runId)=>chatPage.detail(runId,agentId,'task')}/>}
                            {detail.value.has_more && <div class="chat-older"><Button variant="ghost" busy={moreLoading.value} onClick={() => void older()}>加载更早消息</Button></div>}
                            {!detail.value.messages.length && <div class="chat-conversation-empty"><Sparkles size={26} /><h3>从一个问题开始</h3></div>}
                            {detail.value.messages.map(item => <article key={item.id} aria-label={item.role === 'user' ? '我的问题' : '助手回答'} class={['chat-message', item.role === 'user' ? 'chat-message--user' : 'chat-message--assistant']}>
                                {item.role === 'assistant' && <div class="chat-assistant-heading"><span class="chat-assistant-mark"><Atom size={20} aria-hidden="true" /></span><strong>BLM AI</strong><span>{item.actual_model || item.model}{item.fallback ? ' · 已切换备用' : ''}</span>
                                    {item.status !== 'succeeded' && <span class={['chat-message-status', !running(item.status) && 'is-warning']}>{stateName(item.status)}</span>}
                                    {!item.in_context && item.status === 'succeeded' && <span>历史版本</span>}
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
                                <div class="chat-message-actions">
                                    {!!item.content && <button type="button" class="chat-icon" title={copiedId.value === item.id ? '已复制' : '复制消息'} aria-label={copiedId.value === item.id ? '已复制消息' : '复制消息'} onClick={() => void copyMessage(item.id, item.content)}>{copiedId.value === item.id ? <Check size={15} /> : <Copy size={15} />}</button>}
                                    {item.role === 'assistant' && item.id === detail.value?.messages.at(-1)?.id && <button type="button" class="chat-icon" title="重新生成回答" aria-label="重新生成回答" disabled={!!activeRun.value || !selectedModel.value || pending.value || !!uncertain.value} onClick={() => openDialog('regenerate')}><RotateCcw size={15} /></button>}
                                    {detail.value?.feedback_enabled && item.role === 'assistant' && item.status === 'succeeded' && <>
                                        <button type="button" class="chat-text-action" aria-pressed={item.feedback_rating === 1}
                                            disabled={feedbackBusy.value} onClick={() => void rateAnswer(item, 1)}>{item.feedback_rating === 1 ? '已标为有帮助' : '有帮助'}</button>
                                        <button type="button" class="chat-text-action" aria-pressed={item.feedback_rating === 2}
                                            disabled={feedbackBusy.value} onClick={() => void rateAnswer(item, 2)}>{item.feedback_rating === 2 ? '已标为无帮助' : '无帮助'}</button>
                                    </>}
                                    {item.role === 'assistant' && <button type="button" class="chat-text-action" onClick={() => chatPage.detail(item.run_id, undefined, 'usage')}>用量详情</button>}
                                    {item.role === 'assistant' && <button type="button" class="chat-text-action" onClick={() => chatPage.detail(item.run_id, undefined, 'trace')}>调用链路</button>}
                                </div>
                            </article>)}
                        </div>
                    </div>
                    <footer class="chat-composer-area"><div class="chat-composer-column">
                        {activeRun.value && <p role="status" class="chat-generation-state">{snapshot.value?.cancel_requested ? '已请求停止，正在保存回答及处理用量…' : '正在生成回答，离开页面后仍会继续。'}</p>}
                        {snapshot.value && !running(snapshot.value.status) && snapshot.value.error_message && <ErrorNotice error={snapshot.value.error_message} />}
                        {uncertain.value?.conversationId === selectedId.value && <div class="chat-recovery"><p>提交结果尚未确认。恢复会沿用原提交，不新增调用。</p><Button variant="secondary" busy={pending.value} onClick={() => void send(false, true)}>恢复本轮提交</Button></div>}
                        {!models.value.length && <p class="chat-model-notice">{auth.user?.admin ? '暂无可用模型，请检查发布、启用状态及费率。' : <>暂无可用模型，请联系管理员配置角色的 <RouterLink to="/model-catalog?view=usage" class="text-brand">逻辑模型</RouterLink> 权限及预算。</>}</p>}
                        <form class="chat-composer" onSubmit={event => { event.preventDefault(); if (!activeRun.value && !uncertain.value) void send(); }}>
                            <label for="chat-content" class="sr-only">发送给模型的文本</label><textarea id="chat-content" class="chat-textarea" rows={2} value={draft.value} maxlength={16000} required placeholder="向 BLM AI 提问…" disabled={!!activeRun.value || pending.value || !!uncertain.value} onInput={event => draft.value = (event.target as HTMLTextAreaElement).value}
                                onKeydown={event => {
                                    if (event.key !== 'Enter' || event.shiftKey || event.isComposing || event.keyCode === 229) return;
                                    event.preventDefault();
                                    if (!event.repeat && !activeRun.value && !pending.value && !uncertain.value && selectedModel.value && draft.value.trim()) (event.currentTarget as HTMLTextAreaElement).form?.requestSubmit();
                                }} />
                            <div class="chat-composer-toolbar">
                                {skillTotal.value > PAGE_SIZE && <AccessPagination page={skillPage.value} total={skillTotal.value}
                                    loading={skillLoading.value || !!activeRun.value || pending.value || !!uncertain.value} onPage={v=>void loadSkills(v)}/>}
                                <div class="chat-skill-controls">
                                    <fieldset disabled={!!activeRun.value || pending.value || !!uncertain.value} class="chat-model-field">
                                        <label for="chat-skill" class="sr-only">选择Skill</label>
                                        <div class={['chat-selector', { 'is-selected': !!skillId.value }]} title={selectedSkill.value ? `${selectedSkill.value.name} · v${selectedSkill.value.version}：${selectedSkill.value.description}` : '普通对话，可选择Skill使用专属任务指引'}>
                                            <Sparkles size={15} aria-hidden="true" />
                                            <select id="chat-skill" class="chat-skill-select" value={skillId.value} onChange={event => void selectSkill((event.target as HTMLSelectElement).value)}>
                                                <option value="">普通对话</option>
                                                {skillId.value && !selectedSkill.value && <option value={skillId.value}>所选Skill待核对或不可用</option>}
                                                {skills.value.map(item => <option key={item.id} value={item.id}>{item.name} · v{item.version}</option>)}
                                            </select>
                                            <ChevronDown size={13} aria-hidden="true" />
                                        </div>
                                    </fieldset>
                                    {skillPage.value === 0 && <button type="button" class="chat-text-action chat-skill-more" disabled={skillLoading.value} onClick={() => void loadSkills(1)}>{skillLoading.value ? '加载中…' : '重试加载Skill'}</button>}
                                    <RouterLink to="/skills" class="chat-icon chat-skill-manage" title="Skill管理" aria-label="Skill管理"><Settings2 size={16} /></RouterLink>
                                </div>
                                <div class="chat-composer-controls">
                                <fieldset disabled={!!activeRun.value || pending.value || !!uncertain.value} class="chat-model-field"><label for="chat-model" class="sr-only">调用模型</label><div class="chat-selector chat-model-selector" title={selectedModel.value ? `${selectedModel.value.name} · ${selectedModel.value.actual_model}` : '暂无可调用模型'}><select id="chat-model" class="chat-model-select" value={model.value} onChange={event => model.value = (event.target as HTMLSelectElement).value} required>
                                    {!models.value.length && <option value="">暂无可调用模型</option>}{models.value.map(item => <option key={item.code} value={item.code}>{item.name} · {item.actual_model}</option>)}
                                </select><ChevronDown size={13} aria-hidden="true" /></div></fieldset>
                                {activeRun.value ? <button type="button" class="chat-send" title="停止生成" aria-label="停止生成" disabled={snapshot.value?.cancel_requested} onClick={() => openDialog('stop')}><Square size={17} /></button> : <>
                                    <button type="submit" class="chat-send" title="发送消息（Enter）" aria-label="发送消息" aria-busy={pending.value} disabled={pending.value || !selectedModel.value || !draft.value.trim() || !!uncertain.value}><ArrowUp size={20} /></button>
                                </>}
                            </div></div>
                        </form>
                        <p class="chat-composer-hint">Enter 发送 · Shift + Enter 换行</p>
                    </div></footer>
                </>}
            </div>
        </section>
        {agentTasksOpen.value&&<Modal page={!!agentCardTarget.value} title={agentCardTarget.value ? "Agent 任务详情" : "Agent任务"} busy={agentTasksBusy.value} onClose={()=>{if(!agentTasksBusy.value){agentTasksOpen.value=false;agentCardRevision.value++;}}}><AgentChatEntry conversationId={selectedId.value||'0'} initialAgentId={agentCardTarget.value?.agentId} initialRunId={agentCardTarget.value?.runId} onBusy={value=>agentTasksBusy.value=value}/></Modal>}
        {dialog.value && <Modal page={dialog.value === 'usage' || dialog.value === 'trace'} title={{ rename: '重命名会话', delete: '删除会话', regenerate: '重新生成回答', stop: '停止生成', usage: '本轮调用与用量', trace: '本轮调用链路' }[dialog.value]} busy={modalBusy.value || pending.value} error={modalError.value} onClose={() => dialog.value = null}>
            {dialog.value === 'rename' ? <form onSubmit={event => void saveDialog(event)} class="grid gap-4"><Field label="会话标题" defaultValue={detail.value?.title} required maxlength={100} onInput={event => dialogTitle.value = (event.target as HTMLInputElement).value} /><Button type="submit" busy={modalBusy.value}>保存</Button></form> : dialog.value === 'usage' || dialog.value === 'trace' ? usageDetail.value ? dialog.value === 'trace' ? traceView(usageDetail.value) : usageView(usageDetail.value) : <p>正在读取明细…</p> : <div class="grid gap-4 text-sm">
                <p>{dialog.value === 'delete' ? `确认删除“${deleteTarget.value?.title ?? '新对话'}”？删除后立即清空本会话的消息正文和标题，无法恢复；调用及费用账本继续保留。` : dialog.value === 'stop' ? '将尽力停止上游生成并保存已收到的文本。厂商可能已产生费用，无法确认用量时预算仍会保留预占。' : '使用当前所选模型重新回答最后一条用户消息，将新增一次收费调用。旧回答保留为历史版本。'}</p>
                <Button busy={modalBusy.value || pending.value} onClick={() => dialog.value === 'regenerate' ? void send(true) : void saveDialog()}>{dialog.value === 'delete' ? '确认删除' : dialog.value === 'stop' ? '确认停止' : '确认重新生成'}</Button>
            </div>}
        </Modal>}
    </>;
});

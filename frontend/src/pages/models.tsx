import { computed, defineComponent, ref, shallowRef, toRefs, watch } from 'vue';
import { ArrowUpRight, Boxes, CircleCheck, MessageSquare, RefreshCw, Send } from '@lucide/vue';

import { Redirect } from '../components/redirect';
import { useAuth } from '../auth';
import { Badge, Button, ErrorNotice, Field, PageHeader, Panel, PasswordField, Modal, SelectValue } from '../components/ui';
import { api } from '../lib/api';
import type { DebugChatResult, ProviderOverview } from '../lib/api';

export const ModelsPage = defineComponent(() => {
    const { user } = toRefs(useAuth());
    const provider = ref<'deepseek' | 'qwen'>('deepseek');
    const busy = ref(false);
    return () => {
        if (!user.value?.admin) return <Redirect to="/model-catalog" />;
        return <>
        {user.value?.admin && <fieldset disabled={busy.value} class="mb-4 flex gap-2"><legend class="sr-only">选择模型厂商</legend>
            {(['deepseek', 'qwen'] as const).map(value => <Button key={value} variant={provider.value === value ? 'primary' : 'secondary'} aria-pressed={provider.value === value} onClick={() => provider.value = value}>{value === 'qwen' ? '千问 · Qwen' : 'DeepSeek'}</Button>)}
        </fieldset>}
        <ProviderPanel key={provider.value} provider={provider.value} onBusy={(value => { busy.value = value; })} />
    </>;
    };
}, { name: 'ModelsPage', inheritAttrs: false });

const ProviderSettings = defineComponent((props: {
    overview: ProviderOverview; busy: boolean; error: unknown; saved: string; persist: (work: () => Promise<ProviderOverview>) => Promise<void>;
}) => {
    const editing = ref(false);
    async function save(event: SubmitEvent) {
        event.preventDefault();
        const form = (event.currentTarget as HTMLFormElement);
        const data = new FormData(form);
        const newKey = String(data.get('api_key') ?? '');
        await props.persist(() => api.saveProvider(props.overview.provider, {
            name: String(data.get('name')), base_url: String(data.get('base_url')),
            status: Number(data.get('status')), timeout_seconds: Number(data.get('timeout')),
            version: props.overview.version, ...(newKey ? { api_key: newKey } : {}),
        }));
        const field = form.elements.namedItem('api_key');
        if (field instanceof HTMLInputElement) field.value = '';
    }
    async function saveModel(event: SubmitEvent, model: ProviderOverview['models'][number]) {
        event.preventDefault();
        const data = new FormData((event.currentTarget as HTMLFormElement));
        await props.persist(() => api.saveModel(props.overview.provider, model.id, {
            status: data.get('enabled') ? 1 : 0, debug_max_tokens: Number(data.get('limit')), version: model.version,
            ...(data.get('context_window') ? { context_window: Number(data.get('context_window')) } : {}),
        }));
    }
    return () => {
        return <><Button class="mb-4" disabled={props.busy} onClick={() => editing.value = true}>厂商与模型配置</Button>{editing.value && <Modal title="厂商与模型配置" busy={props.busy} error={props.error} onClose={() => editing.value = false}>
        {props.saved && <p role="status" class="mb-3 text-sm text-brand">{props.saved}</p>}
        <p class="mt-3 text-xs leading-6 text-muted">配置保存到数据库后即时用于后续请求。API Key只写入加密凭据表，页面不回显；留空保持原密钥。</p>
        <form onSubmit={event => void save(event)} class="mt-5"><fieldset disabled={props.busy} class="grid gap-4 md:grid-cols-2">
            <Field label="厂商名称" name="name" required maxlength={100} defaultValue={props.overview.name} />
            <Field label="官方基础地址" name="base_url" type="url" required maxlength={300} defaultValue={props.overview.base_url} hint="仅接受官方白名单地址；千问地址须与Key地域、业务空间一致" />
            <div><label for="provider-status" class="ui-field-label">厂商状态</label><select id="provider-status" required name="status" v-initialValue={props.overview.enabled ? '1' : '0'} class="ui-select"><SelectValue /><option value="1">启用</option><option value="0">停用</option></select></div>
            <Field label="生成超时（秒）" name="timeout" type="number" required min={5} max={120} defaultValue={props.overview.timeout_seconds} />
            <PasswordField label="更新 API Key（可选）" name="api_key" maxlength={4096} autocomplete="new-password" hint="留空保持当前Key，提交后清空输入" />
            <div class="flex items-end"><Button type="submit" busy={props.busy}>保存厂商配置</Button></div>
        </fieldset></form>
        <h3 class="mt-4 border-t border-line pt-5 text-sm font-semibold">模型调试限制</h3>
        <div class="mt-4 space-y-3">{props.overview.models.map(model => <form key={`${model.id}-${model.version}`} onSubmit={event => void saveModel(event, model)} class="rounded border border-line p-4"><fieldset disabled={props.busy} class="flex flex-wrap items-end gap-4">
            <label class="flex min-h-8 min-w-40 flex-1 items-center gap-3 text-sm"><input type="checkbox" name="enabled" v-initialChecked={model.status === 1} class="accent-brand" /><span class="break-all">{model.name || model.id}</span></label>
            <Field label="单轮输出上限" name="limit" type="number" required min={32} max={2048} defaultValue={model.max_output_tokens ?? 2048} />
            <Field label="上下文窗口Token" name="context_window" type="number" min={1} max={2097152} defaultValue={model.context_window ?? undefined} hint="按厂商官方资料登记；兼容API会按完整输入与输出上限保守检查。" />
            <Button variant="secondary" type="submit" busy={props.busy}>保存模型配置</Button>
        </fieldset></form>)}</div>
    </Modal>}</>;
    };
}, { name: 'ProviderSettings', inheritAttrs: false, props: ['overview', 'busy', 'persist', 'error', 'saved'] });

const ProviderPanel = defineComponent((props: { provider: 'deepseek' | 'qwen'; onBusy: (busy: boolean) => void }) => {
    const { user } = toRefs(useAuth());
    const name = computed(() => props.provider === 'qwen' ? '千问' : 'DeepSeek');
    const overview = ref<ProviderOverview | null>(null);
    const selectedModel = ref('');
    const loading = ref(false);
    const connectionError = ref<unknown>(null);
    const chatError = ref<unknown>(null);
    const pending = ref(false);
    const result = ref<DebugChatResult | null>(null);
    const saved = ref('');
    const debugging = ref(false);
    const activeRequest = shallowRef<AbortController | null>(null);
    const refresh = async () => {
        activeRequest.value?.abort();
        const controller = new AbortController();
        activeRequest.value = controller;
        loading.value = true;
        connectionError.value = null;
        try {
            const info = await api[props.provider](controller.signal);
            if (controller.signal.aborted) return;
            overview.value = info;
            selectedModel.value = info.models.some(model => model.id === selectedModel.value) ? selectedModel.value : info.models[0]?.id ?? '';
        } catch (failure) {
            if (controller.signal.aborted) return;
            overview.value = null;
            selectedModel.value = '';
            connectionError.value = failure;
        } finally {
            if (!controller.signal.aborted) loading.value = false;
        }
    };
    watch(() => [user.value?.admin, props.provider], (_value, _previous, onCleanup) => {
        if (user.value?.admin) void refresh();
        onCleanup(() => activeRequest.value?.abort());
    }, { immediate: true, flush: 'post' });
    async function submit(event: SubmitEvent) {
        event.preventDefault();
        const data = new FormData((event.currentTarget as HTMLFormElement));
        pending.value = true;
        props.onBusy(true);
        chatError.value = null;
        result.value = null;
        try {
            const debug = props.provider === 'qwen' ? api.debugQwen : api.debugDeepseek;
            result.value = await debug(selectedModel.value, String(data.get('prompt')), Number(data.get('max_tokens')));
        } catch (failure) { chatError.value = failure; } finally { pending.value = false; props.onBusy(false); }
    }
    async function persist(work: () => Promise<ProviderOverview>) {
        pending.value = true; props.onBusy(true); connectionError.value = null; saved.value = ''; result.value = null;
        try {
            overview.value = await work(); saved.value = '配置已保存到数据库，后续请求将使用新配置。';
        } catch (failure) { connectionError.value = failure; }
        finally { pending.value = false; props.onBusy(false); }
    }
    const currentModel = computed(() => overview.value?.models.find(model => model.id === selectedModel.value));
    const available = computed(() => overview.value?.configured && overview.value.enabled && currentModel.value?.status === 1 && !loading.value);
    const status = computed(() => loading.value ? '读取配置中' : overview.value ? ({ connected: '已验证', unverified: '凭据待验证', not_configured: '未配置', auth_failed: '鉴权失败', unavailable: '请求异常', disabled: '已停用' }[overview.value.status]) : '未确认');
    return () => {
        return <>
        <PageHeader eyebrow="MODEL CONNECTION" title="模型接入" description="连接公司模型资源，检查目录与实际响应。"
            action={<Button variant="secondary" busy={loading.value} disabled={pending.value} onClick={() => void refresh()}>{!loading.value && <RefreshCw size={15} aria-hidden="true" />}刷新配置</Button>} />
        <Panel class="mb-4 p-4"><div class="flex flex-wrap items-center justify-between gap-4"><div class="flex items-center gap-4"><span class="flex h-12 w-12 items-center justify-center rounded bg-brand-soft text-brand"><Boxes size={25} strokeWidth={1.5} aria-hidden="true" /></span><div><div class="flex items-center gap-3"><h2 class="text-lg font-semibold">{overview.value?.name ?? name.value}</h2><Badge tone={overview.value?.status === 'connected' && !loading.value ? 'success' : 'neutral'}>{status.value}</Badge></div><p class="mt-1 text-xs text-muted">数据库托管配置 · 管理员接入调试</p></div></div>
            <a href={props.provider === 'qwen' ? 'https://help.aliyun.com/zh/model-studio/compatibility-of-openai-with-dashscope' : 'https://api-docs.deepseek.com/'} target="_blank" rel="noreferrer" class="flex items-center gap-1.5 rounded-md px-2 py-1 text-xs text-muted hover:text-brand">官方文档<ArrowUpRight size={13} aria-hidden="true" /></a></div>
            <dl class="mt-4 grid gap-4 border-t border-line pt-5 text-sm sm:grid-cols-3"><div><dt class="text-muted">服务端凭据</dt><dd class="mt-2 font-medium">{overview.value?.configured ? '已配置，密钥不回显' : overview.value ? '等待配置' : '等待确认'}</dd></div><div><dt class="text-muted">官方接口</dt><dd class="mt-2 break-all font-mono">{overview.value?.base_url ?? (props.provider === 'qwen' ? 'https://dashscope.aliyuncs.com/compatible-mode/v1' : 'https://api.deepseek.com')}</dd></div><div><dt class="text-muted">开放范围</dt><dd class="mt-2 font-medium">仅管理员接入调试</dd></div></dl>
        </Panel>
        {overview.value && <ProviderSettings key={`${props.provider}-${overview.value.version}`} overview={overview.value} busy={pending.value || loading.value} persist={persist} error={connectionError.value} saved={saved.value} />}
        {saved.value && <p role="status" class="mb-4 rounded bg-brand-soft p-3 text-sm text-brand">{saved.value}</p>}
        <ErrorNotice error={connectionError.value} />
        <div class="mt-4 grid items-start gap-4 xl:grid-cols-[1fr_1.25fr]">
            <Panel><div class="border-b border-line px-4 py-3"><h2 class="text-sm font-semibold">已登记模型资源</h2><p class="mt-1 text-xs leading-5 text-muted">读取数据库配置，停用项不能调试；型号登记不代表员工已获授权或账户已开通。</p></div>
                <fieldset class="space-y-3 p-5" disabled={pending.value || loading.value}><legend class="sr-only">选择调试模型</legend>
                    {overview.value?.models.map(model => <label key={model.id} class={`block cursor-pointer rounded border p-4 transition ${selectedModel.value === model.id ? 'border-brand/50 bg-brand-soft/50' : 'border-line hover:border-brand/30'}`}>
                        <div class="flex items-center gap-3"><input type="radio" name="selected_model" value={model.id} checked={selectedModel.value === model.id} onInput={() => selectedModel.value = model.id} class="h-4 w-4 shrink-0 accent-brand" /><div class="min-w-0"><h3 class="break-all text-sm font-medium">{model.name || model.id}</h3>{model.name && <p class="mt-1 break-all font-mono text-xs text-muted">{model.id}</p>}</div></div>
                        <dl class="mt-4 flex flex-wrap gap-x-6 gap-y-2 pl-7 text-sm text-muted"><div><dt>上下文窗口</dt><dd class="mt-1 font-mono text-ink">{model.context_window?.toLocaleString() ?? '未登记'}</dd></div><div><dt>单轮调试上限</dt><dd class="mt-1 font-mono text-ink">{model.max_output_tokens?.toLocaleString()}</dd></div><div><dt>状态</dt><dd class="mt-1 text-ink">{model.status === 1 ? '启用' : '停用'}</dd></div></dl>
                    </label>)}
                    {!overview.value?.models.length && <div class="px-4 py-10 text-center text-sm leading-7 text-muted">{loading.value ? '正在读取可用模型…' : '暂无可用目录，请检查连接状态。'}</div>}
                </fieldset>
            </Panel>
            <div><Button disabled={!available.value || pending.value} onClick={() => debugging.value = true}><MessageSquare size={16} />打开模型调试</Button>{debugging.value && <Modal title={`单轮文本调试 · ${currentModel.value?.name ?? name.value}`} busy={pending.value} error={chatError.value} onClose={() => { debugging.value = false; result.value = null; chatError.value = null; }}><div class="space-y-4"><Panel><div class="flex items-center gap-3 border-b border-line px-4 py-3"><MessageSquare size={18} class="text-brand" aria-hidden="true" /><h2 class="text-sm font-semibold">单轮文本调试</h2></div>
                <form onSubmit={event => void submit(event)} class="space-y-4 p-4" aria-label={`${name.value}模型调试`}>
                    <div><label for="model-prompt" class="ui-field-label">输入内容</label><textarea id="model-prompt" name="prompt" required maxlength={4000} rows={5} disabled={pending.value || !available.value}
                        placeholder="输入一段用于验证模型响应的简短文本" class="ui-textarea" />
                        <p class="mt-2 text-xs leading-5 text-muted">最多4,000字符。本次输入会发送至 {name.value}，不保存为平台聊天记录。</p></div>
                    <div class="flex flex-wrap items-end justify-between gap-4"><div><label for="output-limit" class="mb-2 block text-xs font-medium">最大输出 Token</label><input key={`${selectedModel.value}-${currentModel.value?.max_output_tokens}`} id="output-limit" name="max_tokens" type="number" min={32} max={currentModel.value?.max_output_tokens ?? 2048} v-initialValue={Math.min(256, currentModel.value?.max_output_tokens ?? 2048)} required disabled={pending.value || !available.value} class="ui-input ui-input--compact" /></div>
                        <Button type="submit" busy={pending.value} disabled={!available.value || !selectedModel.value}><Send size={15} aria-hidden="true" />发送调试请求</Button></div>
                    <p class="rounded bg-amber-50 p-3 text-xs leading-6 text-amber-800">发送将消耗厂商额度。调试不执行员工审批和月度预算扣减，暂不作为正式员工使用入口；不会自动重试。</p>
                    {props.provider === 'qwen' && <p class="text-xs leading-6 text-muted">使用阿里云百炼兼容接口，关闭思考模式；API Key须匹配地域与业务空间。当前未提交收费生成请求，实际调用权限仍需确认。</p>}<ErrorNotice error={chatError.value} />
                </form>
            </Panel>
                {result.value && <Panel class="p-4"><div class="mb-5 flex flex-wrap items-center justify-between gap-3"><h2 class="flex items-center gap-2 text-sm font-semibold"><CircleCheck size={16} class="text-brand" aria-hidden="true" />模型回答</h2><span class="break-all font-mono text-xs text-muted">{result.value.model}</span></div>
                    <div role="status" class="text-sm leading-7 break-words whitespace-pre-wrap">{result.value.content || '模型返回了空文本。'}</div>
                    <dl class="mt-4 grid grid-cols-3 gap-3 border-t border-line pt-4 text-sm"><div><dt class="text-muted">输入 Token</dt><dd class="mt-2 font-mono">{result.value.usage.prompt_tokens.toLocaleString()}</dd></div><div><dt class="text-muted">输出 Token</dt><dd class="mt-2 font-mono">{result.value.usage.completion_tokens.toLocaleString()}</dd></div><div><dt class="text-muted">合计 Token</dt><dd class="mt-2 font-mono">{result.value.usage.total_tokens.toLocaleString()}</dd></div></dl>
                    {result.value.finish_reason === 'length' && <p class="mt-4 text-xs leading-6 text-muted">回答已达到输出上限，可能不完整。</p>}
                </Panel>}
            </div></Modal>}</div>
        </div>
    </>;
    };
}, { name: 'ProviderPanel', inheritAttrs: false, props: ['provider', 'onBusy'] });

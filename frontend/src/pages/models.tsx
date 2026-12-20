import { ArrowUpRight, Boxes, CircleCheck, MessageSquare, RefreshCw, Send, ShieldCheck } from 'lucide-react';
import { useCallback, useEffect, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { Link } from 'react-router-dom';

import { useAuth } from '../auth';
import { Badge, Button, ErrorNotice, Field, PageHeader, Panel, PasswordField } from '../components/ui';
import { api } from '../lib/api';
import type { DebugChatResult, ProviderOverview } from '../lib/api';

export function ModelsPage() {
    const { user } = useAuth();
    const [provider, setProvider] = useState<'deepseek' | 'qwen'>('deepseek');
    const [busy, setBusy] = useState(false);
    return <>
        {user?.admin && <fieldset disabled={busy} className="mb-6 flex gap-2"><legend className="sr-only">选择模型厂商</legend>
            {(['deepseek', 'qwen'] as const).map(value => <Button key={value} variant={provider === value ? 'primary' : 'secondary'} aria-pressed={provider === value} onClick={() => setProvider(value)}>{value === 'qwen' ? '千问 · Qwen' : 'DeepSeek'}</Button>)}
        </fieldset>}
        <ProviderPanel key={provider} provider={provider} onBusy={setBusy} />
    </>;
}

function ProviderSettings({ overview, busy, persist }: {
    overview: ProviderOverview; busy: boolean; persist: (work: () => Promise<ProviderOverview>) => Promise<void>;
}) {
    async function save(event: FormEvent<HTMLFormElement>) {
        event.preventDefault();
        const form = event.currentTarget;
        const data = new FormData(form);
        const newKey = String(data.get('api_key') ?? '');
        await persist(() => api.saveProvider(overview.provider, {
            name: String(data.get('name')), base_url: String(data.get('base_url')),
            status: Number(data.get('status')), timeout_seconds: Number(data.get('timeout')),
            version: overview.version, ...(newKey ? { api_key: newKey } : {}),
        }));
        const field = form.elements.namedItem('api_key');
        if (field instanceof HTMLInputElement) field.value = '';
    }
    async function saveModel(event: FormEvent<HTMLFormElement>, model: ProviderOverview['models'][number]) {
        event.preventDefault();
        const data = new FormData(event.currentTarget);
        await persist(() => api.saveModel(overview.provider, model.id, {
            status: data.get('enabled') ? 1 : 0, debug_max_tokens: Number(data.get('limit')), version: model.version,
        }));
    }
    return <Panel className="mb-6 p-6"><details><summary className="cursor-pointer text-sm font-semibold">厂商与模型配置</summary>
        <p className="mt-3 text-xs leading-6 text-muted">配置保存到数据库后即时用于后续请求。API Key只写入加密凭据表，页面不回显；留空保持原密钥。</p>
        <form onSubmit={event => void save(event)} className="mt-5"><fieldset disabled={busy} className="grid gap-5 md:grid-cols-2">
            <Field label="厂商名称" name="name" required maxLength={100} defaultValue={overview.name} />
            <Field label="官方基础地址" name="base_url" type="url" required maxLength={300} defaultValue={overview.base_url} hint="仅接受官方白名单地址；千问地址须与Key地域、业务空间一致" />
            <div><label htmlFor="provider-status" className="mb-2 block text-sm font-medium">厂商状态</label><select id="provider-status" name="status" defaultValue={overview.enabled ? '1' : '0'} className="min-h-11 w-full rounded-lg border border-line bg-white px-3 text-sm"><option value="1">启用</option><option value="0">停用</option></select></div>
            <Field label="生成超时（秒）" name="timeout" type="number" required min={5} max={120} defaultValue={overview.timeout_seconds} />
            <PasswordField label="更新 API Key（可选）" name="api_key" maxLength={4096} autoComplete="new-password" hint="留空保持当前Key，提交后清空输入" />
            <div className="flex items-end"><Button type="submit" busy={busy}>保存厂商配置</Button></div>
        </fieldset></form>
        <h3 className="mt-7 border-t border-line pt-5 text-sm font-semibold">模型调试限制</h3>
        <div className="mt-4 space-y-3">{overview.models.map(model => <form key={`${model.id}-${model.version}`} onSubmit={event => void saveModel(event, model)} className="rounded-lg border border-line p-4"><fieldset disabled={busy} className="flex flex-wrap items-end gap-4">
            <label className="flex min-h-11 min-w-40 flex-1 items-center gap-3 text-sm"><input type="checkbox" name="enabled" defaultChecked={model.status === 1} className="accent-brand" /><span className="break-all">{model.name || model.id}</span></label>
            <Field label="单轮输出上限" name="limit" type="number" required min={32} max={2048} defaultValue={model.max_output_tokens ?? 2048} />
            <Button variant="secondary" type="submit" busy={busy}>保存模型配置</Button>
        </fieldset></form>)}</div>
    </details></Panel>;
}

function ProviderPanel({ provider, onBusy }: { provider: 'deepseek' | 'qwen'; onBusy: (busy: boolean) => void }) {
    const { user } = useAuth();
    const name = provider === 'qwen' ? '千问' : 'DeepSeek';
    const [overview, setOverview] = useState<ProviderOverview | null>(null);
    const [selectedModel, setSelectedModel] = useState('');
    const [loading, setLoading] = useState(false);
    const [connectionError, setConnectionError] = useState<unknown>(null);
    const [chatError, setChatError] = useState<unknown>(null);
    const [pending, setPending] = useState(false);
    const [result, setResult] = useState<DebugChatResult | null>(null);
    const [saved, setSaved] = useState('');
    const activeRequest = useRef<AbortController | null>(null);

    const refresh = useCallback(async () => {
        activeRequest.current?.abort();
        const controller = new AbortController();
        activeRequest.current = controller;
        setLoading(true);
        setConnectionError(null);
        try {
            const info = await api[provider](controller.signal);
            if (controller.signal.aborted) return;
            setOverview(info);
            setSelectedModel(previous => info.models.some(model => model.id === previous) ? previous : info.models[0]?.id ?? '');
        } catch (failure) {
            if (controller.signal.aborted) return;
            setOverview(null);
            setSelectedModel('');
            setConnectionError(failure);
        } finally {
            if (!controller.signal.aborted) setLoading(false);
        }
    }, [provider]);

    useEffect(() => {
        if (user?.admin) void refresh();
        return () => activeRequest.current?.abort();
    }, [user?.admin, refresh]);

    async function submit(event: FormEvent<HTMLFormElement>) {
        event.preventDefault();
        const data = new FormData(event.currentTarget);
        setPending(true);
        onBusy(true);
        setChatError(null);
        setResult(null);
        try {
            const debug = provider === 'qwen' ? api.debugQwen : api.debugDeepseek;
            setResult(await debug(selectedModel, String(data.get('prompt')), Number(data.get('max_tokens'))));
        } catch (failure) { setChatError(failure); } finally { setPending(false); onBusy(false); }
    }

    async function persist(work: () => Promise<ProviderOverview>) {
        setPending(true); onBusy(true); setConnectionError(null); setSaved(''); setResult(null);
        try {
            setOverview(await work()); setSaved('配置已保存到数据库，后续请求将使用新配置。');
        } catch (failure) { setConnectionError(failure); }
        finally { setPending(false); onBusy(false); }
    }

    if (!user?.admin) return <>
        <PageHeader eyebrow="MODEL RESOURCES" title="模型资源" description="为不同工作，发现合适的模型能力。" action={<Badge>员工使用待开放</Badge>} />
        <Panel className="px-6 py-16 text-center"><ShieldCheck size={32} className="mx-auto mb-5 text-brand" aria-hidden="true" /><h2 className="text-xl font-semibold">模型接入管理仅向管理员开放</h2><p className="mx-auto mt-4 max-w-md text-sm leading-7 text-muted">当前正在接入模型资源。员工使用申请与授权将后续开放，创建账号不会自动获得模型调用权限。</p><Link to="/" className="mt-6 inline-block text-sm text-brand">返回工作台 →</Link></Panel>
    </>;

    const currentModel = overview?.models.find(model => model.id === selectedModel);
    const available = overview?.configured && overview.enabled && currentModel?.status === 1 && !loading;
    const status = loading ? '读取配置中' : overview ? ({ connected: '已验证', unverified: '凭据待验证', not_configured: '未配置', auth_failed: '鉴权失败', unavailable: '请求异常', disabled: '已停用' }[overview.status]) : '未确认';

    return <>
        <PageHeader eyebrow="MODEL CONNECTION" title="模型资源" description="连接公司模型资源，检查目录与实际响应。"
            action={<Button variant="secondary" busy={loading} disabled={pending} onClick={() => void refresh()}>{!loading && <RefreshCw size={15} aria-hidden="true" />}刷新配置</Button>} />
        <Panel className="mb-6 p-6"><div className="flex flex-wrap items-center justify-between gap-5"><div className="flex items-center gap-4"><span className="flex h-12 w-12 items-center justify-center rounded-xl bg-brand-soft text-brand"><Boxes size={25} strokeWidth={1.5} aria-hidden="true" /></span><div><div className="flex items-center gap-3"><h2 className="text-lg font-semibold">{overview?.name ?? name}</h2><Badge tone={overview?.status === 'connected' && !loading ? 'success' : 'neutral'}>{status}</Badge></div><p className="mt-1 text-xs text-muted">数据库托管配置 · 管理员接入调试</p></div></div>
            <a href={provider === 'qwen' ? 'https://help.aliyun.com/zh/model-studio/compatibility-of-openai-with-dashscope' : 'https://api-docs.deepseek.com/'} target="_blank" rel="noreferrer" className="flex items-center gap-1.5 rounded-md px-2 py-1 text-xs text-muted hover:text-brand">官方文档<ArrowUpRight size={13} aria-hidden="true" /></a></div>
            <dl className="mt-6 grid gap-4 border-t border-line pt-5 text-xs sm:grid-cols-3"><div><dt className="text-muted">服务端凭据</dt><dd className="mt-2 font-medium">{overview?.configured ? '已配置，密钥不回显' : overview ? '等待配置' : '等待确认'}</dd></div><div><dt className="text-muted">官方接口</dt><dd className="mt-2 break-all font-mono">{overview?.base_url ?? (provider === 'qwen' ? 'https://dashscope.aliyuncs.com/compatible-mode/v1' : 'https://api.deepseek.com')}</dd></div><div><dt className="text-muted">开放范围</dt><dd className="mt-2 font-medium">仅管理员接入调试</dd></div></dl>
        </Panel>
        {overview && <ProviderSettings key={`${provider}-${overview.version}`} overview={overview} busy={pending || loading} persist={persist} />}
        {saved && <p role="status" className="mb-4 rounded-lg bg-brand-soft p-3 text-sm text-brand">{saved}</p>}
        <ErrorNotice error={connectionError} />
        <div className="mt-6 grid items-start gap-6 xl:grid-cols-[1fr_1.25fr]">
            <Panel><div className="border-b border-line px-6 py-5"><h2 className="text-sm font-semibold">已登记模型资源</h2><p className="mt-1 text-xs leading-5 text-muted">读取数据库配置，停用项不能调试；型号登记不代表员工已获授权或账户已开通。</p></div>
                <fieldset className="space-y-3 p-5" disabled={pending || loading}><legend className="sr-only">选择调试模型</legend>
                    {overview?.models.map(model => <label key={model.id} className={`block cursor-pointer rounded-lg border p-4 transition ${selectedModel === model.id ? 'border-brand/50 bg-brand-soft/50' : 'border-line hover:border-brand/30'}`}>
                        <div className="flex items-center gap-3"><input type="radio" name="selected_model" value={model.id} checked={selectedModel === model.id} onChange={() => setSelectedModel(model.id)} className="h-4 w-4 shrink-0 accent-brand" /><div className="min-w-0"><h3 className="break-all text-sm font-medium">{model.name || model.id}</h3>{model.name && <p className="mt-1 break-all font-mono text-[11px] text-muted">{model.id}</p>}</div></div>
                        <dl className="mt-4 flex flex-wrap gap-x-6 gap-y-2 pl-7 text-[11px] text-muted"><div><dt>上下文窗口</dt><dd className="mt-1 font-mono text-ink">{model.context_window?.toLocaleString() ?? '未登记'}</dd></div><div><dt>单轮调试上限</dt><dd className="mt-1 font-mono text-ink">{model.max_output_tokens?.toLocaleString()}</dd></div><div><dt>状态</dt><dd className="mt-1 text-ink">{model.status === 1 ? '启用' : '停用'}</dd></div></dl>
                    </label>)}
                    {!overview?.models.length && <div className="px-4 py-10 text-center text-sm leading-7 text-muted">{loading ? '正在读取可用模型…' : '暂无可用目录，请检查连接状态。'}</div>}
                </fieldset>
            </Panel>
            <div className="space-y-6"><Panel><div className="flex items-center gap-3 border-b border-line px-6 py-5"><MessageSquare size={18} className="text-brand" aria-hidden="true" /><h2 className="text-sm font-semibold">单轮文本调试</h2></div>
                <form onSubmit={event => void submit(event)} className="space-y-5 p-6" aria-label={`${name}模型调试`}>
                    <div><label htmlFor="model-prompt" className="mb-2 block text-sm font-medium">输入内容</label><textarea id="model-prompt" name="prompt" required maxLength={4000} rows={5} disabled={pending || !available}
                        placeholder="输入一段用于验证模型响应的简短文本" className="w-full resize-y rounded-lg border border-line bg-white p-3.5 text-sm leading-6 focus:border-brand focus:ring-3 focus:ring-brand/10 focus:outline-none disabled:bg-surface" />
                        <p className="mt-2 text-xs leading-5 text-muted">最多4,000字符。本次输入会发送至 {name}，不保存为平台聊天记录。</p></div>
                    <div className="flex flex-wrap items-end justify-between gap-4"><div><label htmlFor="output-limit" className="mb-2 block text-xs font-medium">最大输出 Token</label><input key={`${selectedModel}-${currentModel?.max_output_tokens}`} id="output-limit" name="max_tokens" type="number" min={32} max={currentModel?.max_output_tokens ?? 2048} defaultValue={Math.min(256, currentModel?.max_output_tokens ?? 2048)} required disabled={pending || !available} className="min-h-10 w-32 rounded-lg border border-line bg-white px-3 text-sm disabled:bg-surface" /></div>
                        <Button type="submit" busy={pending} disabled={!available || !selectedModel}><Send size={15} aria-hidden="true" />发送调试请求</Button></div>
                    <p className="rounded-lg bg-amber-50 p-3 text-xs leading-6 text-amber-800">发送将消耗厂商额度。调试不执行员工审批和月度预算扣减，暂不作为正式员工使用入口；不会自动重试。</p>
                    {provider === 'qwen' && <p className="text-xs leading-6 text-muted">使用阿里云百炼兼容接口，关闭思考模式；API Key须匹配地域与业务空间。当前未提交收费生成请求，实际调用权限仍需确认。</p>}<ErrorNotice error={chatError} />
                </form>
            </Panel>
                {result && <Panel className="p-6"><div className="mb-5 flex flex-wrap items-center justify-between gap-3"><h2 className="flex items-center gap-2 text-sm font-semibold"><CircleCheck size={16} className="text-brand" aria-hidden="true" />模型回答</h2><span className="break-all font-mono text-[11px] text-muted">{result.model}</span></div>
                    <div role="status" className="text-sm leading-7 break-words whitespace-pre-wrap">{result.content || '模型返回了空文本。'}</div>
                    <dl className="mt-6 grid grid-cols-3 gap-3 border-t border-line pt-4 text-xs"><div><dt className="text-muted">输入 Token</dt><dd className="mt-2 font-mono">{result.usage.prompt_tokens.toLocaleString()}</dd></div><div><dt className="text-muted">输出 Token</dt><dd className="mt-2 font-mono">{result.usage.completion_tokens.toLocaleString()}</dd></div><div><dt className="text-muted">合计 Token</dt><dd className="mt-2 font-mono">{result.usage.total_tokens.toLocaleString()}</dd></div></dl>
                    {result.finish_reason === 'length' && <p className="mt-4 text-xs leading-6 text-muted">回答已达到输出上限，可能不完整。</p>}
                </Panel>}
            </div>
        </div>
    </>;
}

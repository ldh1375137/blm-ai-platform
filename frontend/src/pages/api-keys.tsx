import { useEffect, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { Link } from 'react-router-dom';
import { useAuth } from '../auth';

import { api, type VirtualKeyInfo } from '../lib/api';
import { Badge, Button, ErrorNotice, Field, PageHeader, Panel, Modal } from '../components/ui';
import { AccessPagination, endOfDay, shanghaiTime } from '../components/model-access';
import type { Paged } from '../lib/api';

export function ApiKeysPage() {
    const { user } = useAuth();
    const [info, setInfo] = useState<VirtualKeyInfo | null>(null);
    const [secret, setSecret] = useState<string | null>(null);
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState<unknown>(null);
    const [message, setMessage] = useState('');
    const [operation, setOperation] = useState<'issue' | 'revoke' | null>(null);
    const command = useRef<{ action: 'issue' | 'rotate'; version: number; valid_until: string; request_key: string } | null>(null);

    useEffect(() => {
        const controller = new AbortController();
        api.virtualKey(controller.signal).then(setInfo).catch(failure => { if (!controller.signal.aborted) setError(failure); });
        return () => controller.abort();
    }, []);

    async function issue(event: FormEvent<HTMLFormElement>) {
        event.preventDefault();
        if (!info) return;
        const date = String(new FormData(event.currentTarget).get('valid_until'));
        command.current ??= { action: info.key ? 'rotate' : 'issue', version: info.version, valid_until: endOfDay(date), request_key: crypto.randomUUID() };
        setBusy(true); setError(null); setMessage(''); setSecret(null);
        try {
            const result = await api.issueVirtualKey(command.current);
            setOperation(null); setSecret(result.secret);
            setMessage(result.replayed ? '该操作已完成，重试不会再次显示明文。如未保存，请明确开始一次新的轮换。' : '请立即保存个人 Key。关闭本页或隐藏后无法再次读取明文。');
            command.current = null;
            setInfo(await api.virtualKey());
        } catch (failure) { setError(failure); } finally { setBusy(false); }
    }

    async function revoke() {
        if (!info) return;
        setBusy(true); setError(null); setSecret(null);
        try { await api.revokeVirtualKey(info.version); setInfo(await api.virtualKey()); setMessage('当前 Key 已撤销。浏览器登录与模型授权不受此操作影响。'); setOperation(null); }
        catch (failure) { setError(failure); } finally { setBusy(false); }
    }

    return <>
        <PageHeader eyebrow="PERSONAL KEY" title="访问密钥" description="每人一个当前 Key，仅用于已批准模型的 API 调用。明文只在领取或轮换成功时显示一次。" action={<Link to="/usage" className="ui-button ui-button--secondary">查看我的用量</Link>} />
        <ErrorNotice error={error} />
        <Panel className="mb-3 p-4">
            {!info ? <p role="status">正在读取个人 Key 信息；读取失败后可刷新页面重试。</p> : info.key ? <dl className="grid gap-3 text-sm md:grid-cols-2">
                <div><dt className="text-muted">公开标识</dt><dd className="mt-1 break-all font-mono">{info.key.public_id}</dd></div>
                <div><dt className="text-muted">状态</dt><dd className="mt-1"><Badge tone={info.key.status === 'active' ? 'success' : 'neutral'}>{{ active: '有效', revoked: '已撤销', expired: '已过期' }[info.key.status]}</Badge></dd></div>
                <div><dt className="text-muted">有效期</dt><dd className="mt-1">{shanghaiTime(info.key.valid_until)}</dd></div>
                <div><dt className="text-muted">权限范围</dt><dd className="mt-1">模型调用，不包含账号管理、审批或 MCP 工具</dd></div>
            </dl> : <p>尚未领取个人 Key。领取 Key 不会自动获得模型使用权。</p>}
        </Panel>
        <div className="mb-3 flex flex-wrap gap-2"><Button disabled={!info || busy} onClick={() => { setError(null); setOperation('issue'); }}>{info?.key ? '轮换个人 Key' : '领取个人 Key'}</Button>{info?.key?.status === 'active' && <Button variant="secondary" disabled={busy} onClick={() => { setError(null); setOperation('revoke'); }}>撤销当前 Key</Button>}</div>
        {operation === 'issue' && <Modal title={info?.key ? "轮换个人 Key" : "领取个人 Key"} busy={busy} error={error} onClose={() => setOperation(null)}><form onSubmit={event => void issue(event)} className="space-y-4"><fieldset disabled={!info || busy} className="space-y-4">
            <h2 className="text-sm font-semibold">{info?.key ? '轮换个人 Key' : '首次领取'}</h2>
            <Field label="有效期至（上海时区）" type="date" name="valid_until" required hint="有效期需晚于当前时间且不超过366天。轮换立即使旧 Key 失效，不清空当月用量。" />
            <label className="flex items-center gap-2 text-sm"><input type="checkbox" required />我已了解明文只显示一次，轮换会立即替换旧 Key。</label>
            <div className="flex flex-wrap gap-2"><Button type="submit" busy={busy}>{info?.key ? '立即轮换' : '领取个人 Key'}</Button>
                <Button type="button" variant="secondary" onClick={() => { command.current = null; setSecret(null); setMessage(''); setError(null); void api.virtualKey().then(setInfo).catch(setError); }}>重新读取 / 开始新操作</Button></div>
        </fieldset></form></Modal>}
        {operation === 'revoke' && <Modal title="撤销当前 Key" busy={busy} error={error} onClose={() => setOperation(null)}><p className="mb-4 text-sm">撤销后当前 Key 立即失效，浏览器会话和已有用量保持不变。</p><Button disabled={busy} busy={busy} onClick={() => void revoke()}>确认撤销</Button></Modal>}
        {message && <p role="status" className="mb-3 border border-line bg-white p-3 text-sm">{message}</p>}
        {secret && <Modal title="个人 Key · 仅显示一次" onClose={() => setSecret(null)}><label htmlFor="one-time-key" className="ui-field-label">本次个人 Key（请妥善保存）</label><textarea id="one-time-key" readOnly value={secret} className="ui-textarea font-mono" rows={3} spellCheck={false} /><Button type="button" variant="secondary" onClick={() => setSecret(null)}>我已保存，隐藏明文</Button></Modal>}
        <Panel className="space-y-2 p-4 text-sm leading-6"><h2 className="font-semibold">调用方式</h2><p>网关 Base URL：<code>{window.location.origin}/v1</code>。模型填写“我的申请与授权”中的逻辑模型编码。</p><p>请求携带 Authorization: Bearer 个人Key；每次新调用需提供唯一 Idempotency-Key UUID。重复请求不会重新发送给厂商，也不会回放正文。</p><p>当前支持 GET /v1/models 和非流式纯文本 POST /v1/chat/completions；必须显式传入 max_tokens。流式、工具、多模态及 Responses 尚未开放，不代表已适配 WorkBuddy 或 Codex。</p><p>调用需具备有效授权、启用的费率及公司、部门、个人预算。只有打开本页面或领取 Key 不会调用模型。</p></Panel>
        {user?.admin && <CompanyKeys onRevoked={async userId => { if (userId === user?.id) { setSecret(null); setInfo(await api.virtualKey()); } }} />}
    </>;
}

function CompanyKeys({ onRevoked }: { onRevoked: (userId: string) => Promise<void> }) {
    type Record = { user_id: string; version: number; key: NonNullable<VirtualKeyInfo['key']> };
    const [data, setData] = useState<Paged<Record> | null>(null);
    const [selected, setSelected] = useState<Record | null>(null);
    const [page, setPage] = useState(1);
    const [revision, setRevision] = useState(0);
    const [busy, setBusy] = useState(false);
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState<unknown>(null);
    useEffect(() => {
        const controller = new AbortController(); setLoading(true); setError(null);
        api.companyVirtualKeys(page, controller.signal).then(setData).catch(failure => { if (!controller.signal.aborted) setError(failure); }).finally(() => { if (!controller.signal.aborted) setLoading(false); });
        return () => controller.abort();
    }, [page, revision]);
    async function revoke(event: FormEvent<HTMLFormElement>) {
        event.preventDefault(); if (!selected) return;
        const reason = String(new FormData(event.currentTarget).get('reason')); setBusy(true); setError(null);
        try { await api.adminRevokeVirtualKey(selected.user_id, { version: selected.version, reason }); await onRevoked(selected.user_id); setSelected(null); setRevision(value => value + 1); }
        catch (failure) { setError(failure); } finally { setBusy(false); }
    }
    return <Panel className="mt-3"><div className="flex items-center justify-between p-4"><h2 className="text-sm font-semibold">公司 Key 管理（仅公开元数据）</h2><Button type="button" variant="secondary" busy={loading} disabled={busy} onClick={() => setRevision(value => value + 1)}>刷新</Button></div><ErrorNotice error={error} /><div className="table-scroll"><table className="ui-table min-w-[700px]"><caption className="sr-only">员工当前个人Key</caption><thead><tr>{['序号', '员工ID', '公开标识', '有效期', '状态', '操作'].map(title => <th key={title}>{title}</th>)}</tr></thead><tbody>{data?.items.map((item, index) => <tr key={item.user_id}><td>{(page - 1) * 20 + index + 1}</td><td>{item.user_id}</td><td>{item.key.public_id}</td><td>{shanghaiTime(item.key.valid_until)}</td><td>{{ active: '有效', revoked: '已撤销', expired: '已过期' }[item.key.status]}</td><td><Button type="button" variant="ghost" disabled={busy || loading || item.key.status !== 'active'} onClick={() => setSelected(item)}>撤销</Button></td></tr>)}{!data?.items.length && <tr><td colSpan={6} className="text-center">{loading ? '正在加载…' : error ? '读取失败' : '暂无已领取Key'}</td></tr>}</tbody></table></div><AccessPagination page={page} total={data?.total ?? 0} loading={busy || loading} onPage={setPage} />{selected && <Modal title="撤销员工 Key" busy={busy} error={error} onClose={() => setSelected(null)}><form onSubmit={event => void revoke(event)} className="space-y-3 border-t border-line p-4"><fieldset disabled={busy} className="space-y-3"><p className="text-sm">撤销员工 {selected.user_id} 的当前 Key；不会注销其浏览器会话或清空用量。</p><Field label="撤销原因" name="reason" required maxLength={2000} /><div className="flex gap-2"><Button type="submit" busy={busy}>确认撤销</Button><Button type="button" variant="secondary" disabled={busy} onClick={() => setSelected(null)}>取消</Button></div></fieldset></form></Modal>}</Panel>;
}

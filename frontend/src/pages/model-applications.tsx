import { RefreshCw } from 'lucide-react';
import { useCallback, useEffect, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { Link } from 'react-router-dom';

import { useAuth } from '../auth';
import { AccessPagination, AccessStatus, accessStatusNames, endOfDay, inputDate, RouteDetails, shanghaiTime } from '../components/model-access';
import { Button, ErrorNotice, Field, PageHeader, Panel, Modal } from '../components/ui';
import { api } from '../lib/api';
import type { ApplicationStatus, ModelApplication, ModelGrant, Paged } from '../lib/api';

export function ApplicationsPage() { return <ApplicationRecords admin={false} />; }
export function ApprovalsPage() { return <ApplicationRecords admin />; }

function ApplicationRecords({ admin }: { admin: boolean }) {
    const { user } = useAuth();
    const allowed = !admin || !!user?.admin;
    const [tab, setTab] = useState<'applications' | 'grants'>('applications');
    const [page, setPage] = useState(1);
    const [status, setStatus] = useState<ApplicationStatus>(admin ? 'pending' : '');
    const [applications, setApplications] = useState<Paged<ModelApplication> | null>(null);
    const [grants, setGrants] = useState<Paged<ModelGrant> | null>(null);
    const [selected, setSelected] = useState<ModelApplication | null>(null);
    const [selectedGrant, setSelectedGrant] = useState<ModelGrant | null>(null);
    const [cancelTarget, setCancelTarget] = useState<ModelApplication | null>(null);
    const [choice, setChoice] = useState<'approve' | 'reject'>('approve');
    const [loading, setLoading] = useState(false);
    const [pending, setPending] = useState(false);
    const [error, setError] = useState<unknown>(null);
    const [success, setSuccess] = useState('');
    const requestKey = useRef('');
    const active = useRef<AbortController | null>(null);
    const load = useCallback(async () => {
        if (!allowed) return;
        active.current?.abort(); const controller = new AbortController(); active.current = controller;
        setLoading(true); setError(null); setApplications(null); setGrants(null); setSelected(null); setSelectedGrant(null); setCancelTarget(null);
        try {
            if (tab === 'applications') { const result = await api.modelApplications(admin, page, status, controller.signal); if (!controller.signal.aborted) setApplications(result); }
            else { const result = await api.modelGrants(admin, page, controller.signal); if (!controller.signal.aborted) setGrants(result); }
        } catch (failure) { if (!controller.signal.aborted) setError(failure); }
        finally { if (!controller.signal.aborted) setLoading(false); }
    }, [admin, allowed, page, status, tab]);
    useEffect(() => { void load(); return () => active.current?.abort(); }, [load]);

    async function mutate(work: () => Promise<unknown>, message: string) {
        setPending(true); setError(null); setSuccess('');
        try { await work(); setSuccess(message); await load(); }
        catch (failure) { setError(failure); } finally { setPending(false); }
    }

    async function decide(event: FormEvent<HTMLFormElement>) {
        event.preventDefault(); if (!selected) return;
        const fields = new FormData(event.currentTarget);
        const date = String(fields.get('until'));
        await mutate(() => api.decideModelApplication(selected.id, {
            decision: choice, version: selected.version, reason: String(fields.get('reason')), request_key: requestKey.current,
            ...(choice === 'approve' ? { approved_monthly_budget: String(fields.get('budget')),
                valid_until: date === inputDate(selected.valid_until) ? selected.valid_until : endOfDay(date) } : {}),
        }), choice === 'approve' ? '审批通过，使用授权与月度金额规则已保存。' : '申请已驳回，审批意见已保存。');
    }

    async function revoke(event: FormEvent<HTMLFormElement>) {
        event.preventDefault(); if (!selectedGrant) return;
        const fields = new FormData(event.currentTarget);
        await mutate(() => api.revokeModelGrant(selectedGrant.id, { version: selectedGrant.version, reason: String(fields.get('reason')) }), '使用授权已撤销，原审批记录保留。');
    }

    if (!allowed) return <Panel className="p-8 text-center">仅平台管理员可处理使用申请与授权。</Panel>;
    const total = tab === 'applications' ? applications?.total : grants?.total;
    const ready = tab === 'applications' ? !!applications : !!grants;
    const empty = tab === 'applications' ? !applications?.items.length : !grants?.items.length;
    return <>
        <PageHeader eyebrow="MODEL ACCESS" title={admin ? '使用审批' : '我的申请与授权'} description={admin ? '平台管理员单级审批；禁止自批，批准金额与期限不得超过申请范围。' : '查看本人的申请、审批意见及独立使用授权；时间均按上海时区显示。'}
            action={<div className="flex gap-2"><Link to={admin ? '/model-publishing' : '/model-catalog'} className="ui-button ui-button--secondary">{admin ? '模型发布与预算' : '申请模型'}</Link><Button variant="secondary" busy={loading} disabled={pending} onClick={() => void load()}><RefreshCw size={14} />刷新</Button></div>} />
        <div className="mb-3 flex gap-2">{(['applications', 'grants'] as const).map(value => <Button key={value} disabled={pending || loading} variant={tab === value ? 'primary' : 'secondary'} onClick={() => { setTab(value); setPage(1); setSuccess(''); }}>{value === 'applications' ? admin ? '申请审批' : '申请记录' : admin ? '公司授权' : '我的授权'}</Button>)}</div>
        <ErrorNotice error={error} />{success && <p role="status" className="mb-3 rounded bg-brand-soft p-3 text-sm text-brand">{success}</p>}
        <Panel className="pt-4">
            {tab === 'applications' && <div className="mb-4 flex items-center gap-3 px-4"><label htmlFor="application-status" className="text-sm">申请状态</label><select id="application-status" className="ui-select ui-select--compact" value={status} disabled={pending || loading} onChange={event => { setStatus(event.target.value as ApplicationStatus); setPage(1); }}><option value="">全部状态</option>{(['pending', 'approved', 'rejected', 'cancelled'] as const).map(value => <option key={value} value={value}>{accessStatusNames[value]}</option>)}</select></div>}
            <div className="table-scroll">{tab === 'applications' ? <table className="ui-table min-w-[1000px]"><caption className="sr-only">模型使用申请</caption><thead><tr>{['序号', ...(admin ? ['申请人'] : []), '模型', '申请月度金额', '有效期至', '申请时间', '状态', '操作'].map(title => <th key={title} className={title === '状态' || title === '操作' ? 'table-action' : undefined}>{title}</th>)}</tr></thead>
                <tbody>{applications?.items.map((item, index) => <tr key={item.id}><td className="table-index">{(page - 1) * 20 + index + 1}</td>{admin && <td>{item.applicant_name}</td>}<td>{item.product_name} · v{item.route.version}</td><td>{item.requested_monthly_budget} {item.currency}</td><td>{shanghaiTime(item.valid_until)}</td><td>{shanghaiTime(item.created_at)}</td><td className="table-action"><AccessStatus status={item.status} /></td><td className="table-action"><Button variant="ghost" disabled={pending || loading} onClick={() => { setSelected(item); setSelectedGrant(null); setChoice('approve'); requestKey.current = crypto.randomUUID(); }}>详情{admin && item.status === 'pending' ? ' / 审批' : ''}</Button>{!admin && item.status === 'pending' && <Button variant="ghost" disabled={pending || loading} onClick={() => { setError(null); setCancelTarget(item); }}>撤回</Button>}</td></tr>)}</tbody>
            </table> : <table className="ui-table min-w-[1000px]"><caption className="sr-only">模型使用授权</caption><thead><tr>{['序号', ...(admin ? ['员工'] : []), '逻辑模型', '批准月度金额', '有效期至', '状态', '操作'].map(title => <th key={title} className={title === '状态' || title === '操作' ? 'table-action' : undefined}>{title}</th>)}</tr></thead><tbody>{grants?.items.map((item, index) => <tr key={item.id}><td className="table-index">{(page - 1) * 20 + index + 1}</td>{admin && <td>{item.applicant_name}</td>}<td>{item.product_name} · v{item.route.version}</td><td>{item.monthly_budget} {item.currency}</td><td>{shanghaiTime(item.valid_until)}</td><td className="table-action"><AccessStatus status={item.status} /></td><td className="table-action"><Button variant="ghost" disabled={pending || loading} onClick={() => { setSelectedGrant(item); setSelected(null); }}>详情{admin && item.status !== 'revoked' ? ' / 撤权' : ''}</Button></td></tr>)}</tbody></table>}</div>
            {empty && <p role="status" className="p-10 text-center text-sm text-muted">{loading ? '正在读取记录…' : error ? '读取失败，请刷新重试' : '当前条件暂无记录'}</p>}
            <AccessPagination page={page} total={total ?? 0} loading={loading || pending || !ready} onPage={setPage} />
        </Panel>
        {cancelTarget && <Modal title="撤回使用申请" busy={pending} error={error} onClose={() => setCancelTarget(null)}><p className="mb-4 text-sm">确认撤回“{cancelTarget.product_name}”的使用申请？已有授权保持原状态。</p><Button busy={pending} onClick={() => void mutate(() => api.cancelModelApplication(cancelTarget.id, cancelTarget.version), '申请已撤回，已有授权保持原状态。')}>确认撤回</Button></Modal>}
        {selected && <Modal title={`申请详情 · ${selected.product_name}`} busy={pending} error={error} onClose={() => setSelected(null)}>
            <RouteDetails route={selected.route} />
            <dl className="my-4 space-y-2 text-sm leading-6"><div><dt className="inline text-muted">用途：</dt><dd className="inline whitespace-pre-wrap">{selected.reason}</dd></div><div><dt className="inline text-muted">预计使用量：</dt><dd className="inline whitespace-pre-wrap">{selected.estimated_usage}</dd></div></dl>
            {selected.decision && <div className="rounded bg-surface p-3 text-sm leading-6"><p>审批人：{selected.decision.actor} · {shanghaiTime(selected.decision.created_at)}</p><p className="whitespace-pre-wrap">审批意见：{selected.decision.reason}</p>{selected.decision.approved_monthly_budget && <p>获批月度金额：{selected.decision.approved_monthly_budget} {selected.currency} · 有效期至：{shanghaiTime(selected.decision.valid_until!)}</p>}</div>}
            {admin && selected.status === 'pending' && <form onSubmit={event => void decide(event)}><fieldset disabled={pending || selected.applicant_id === user?.id} className="mt-4 grid gap-4 md:grid-cols-2">
                <div><label htmlFor="decision-choice" className="ui-field-label">审批决定</label><select id="decision-choice" className="ui-select" value={choice} onChange={event => setChoice(event.target.value as 'approve' | 'reject')}><option value="approve">通过</option><option value="reject">驳回</option></select></div>
                {choice === 'approve' && <><Field label={`批准月度金额（${selected.currency}）`} name="budget" defaultValue={selected.requested_monthly_budget} required inputMode="decimal" pattern="[0-9]+(\.[0-9]{1,6})?" maxLength={25} /><Field label="批准有效期至（上海时区）" name="until" type="date" defaultValue={inputDate(selected.valid_until)} min={inputDate(new Date().toISOString())} max={inputDate(selected.valid_until)} required /></>}
                <div className="md:col-span-2"><label htmlFor="decision-reason" className="ui-field-label">审批意见</label><textarea id="decision-reason" className="ui-textarea" name="reason" required maxLength={2000} placeholder="请输入审批理由" /></div>
                <div><Button type="submit" busy={pending}>{choice === 'approve' ? '确认通过并生成授权' : '确认驳回'}</Button></div>
            </fieldset>{selected.applicant_id === user?.id && <p className="mt-3 text-sm text-muted">不能审批本人申请，请由另一位平台管理员处理。</p>}</form>}
        </Modal>}
        {selectedGrant && <Modal title={`授权详情 · ${selectedGrant.product_name}`} busy={pending} error={error} onClose={() => setSelectedGrant(null)}><RouteDetails route={selectedGrant.route} />
            <p className="my-4 text-sm leading-6">批准月度金额：{selectedGrant.monthly_budget} {selectedGrant.currency}；受公司当前共享上限约束，当前有效上限 {selectedGrant.effective_monthly_cap} {selectedGrant.currency}。该数值不是剩余余额。员工 API 还需个人 Key、路由费率及公司、部门、员工预算；Chat 会话尚未开放。</p>
            {selectedGrant.revoke_reason && <p className="mb-4 text-sm">撤销原因：{selectedGrant.revoke_reason}</p>}
            {admin && selectedGrant.status !== 'revoked' && <form onSubmit={event => void revoke(event)}><fieldset disabled={pending} className="space-y-4"><Field label="撤销原因" name="reason" required maxLength={2000} placeholder="撤销后保留原审批与授权历史" /><Button type="submit" variant="secondary" busy={pending}>确认撤销授权</Button></fieldset></form>}
        </Modal>}
    </>;
}

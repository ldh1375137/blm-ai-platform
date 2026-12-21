import { useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import { useAuth } from '../auth';
import { api, type Paged, type UsageAttempt } from '../lib/api';
import { Badge, Button, ErrorNotice, Field, PageHeader, Panel, Modal } from '../components/ui';
import { AccessPagination, shanghaiTime } from '../components/model-access';

export function ModelUsagePage() {
    const { user } = useAuth();
    const [admin, setAdmin] = useState(false);
    const [page, setPage] = useState(1);
    const [data, setData] = useState<Paged<UsageAttempt> | null>(null);
    const [selected, setSelected] = useState<UsageAttempt | null>(null);
    const [busy, setBusy] = useState(false);
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState<unknown>(null);
    const [revision, setRevision] = useState(0);
    useEffect(() => {
        const controller = new AbortController(); setLoading(true); setError(null); setData(null);
        api.modelUsage(admin, page, controller.signal).then(setData).catch(failure => { if (!controller.signal.aborted) setError(failure); }).finally(() => { if (!controller.signal.aborted) setLoading(false); });
        return () => controller.abort();
    }, [admin, page, revision]);
    async function reconcile(event: FormEvent<HTMLFormElement>) {
        event.preventDefault(); if (!selected) return;
        const form = new FormData(event.currentTarget); setBusy(true); setError(null);
        try { await api.reconcileUsage(selected.id, { version: selected.version, cost_amount: String(form.get('cost')), reason: String(form.get('reason')) }); setSelected(null); setRevision(value => value + 1); }
        catch (failure) { setError(failure); } finally { setBusy(false); }
    }
    return <>
        <PageHeader eyebrow="MODEL USAGE" title="用量记录" description="展示调用元数据与估算成本，不保存提示词或回答。未确认消耗保留预占，需依据厂商记录核对。" action={<Button type="button" variant="secondary" disabled={busy} busy={loading} onClick={() => setRevision(value => value + 1)}>刷新</Button>} />
        {user?.admin && <div className="mb-3 flex gap-2"><Button type="button" variant={admin ? 'secondary' : 'primary'} disabled={busy} onClick={() => { setAdmin(false); setPage(1); setSelected(null); }}>我的用量</Button><Button type="button" variant={admin ? 'primary' : 'secondary'} disabled={busy} onClick={() => { setAdmin(true); setPage(1); setSelected(null); }}>公司用量与核对</Button></div>}
        <ErrorNotice error={error} /><Panel><div className="table-scroll"><table className="ui-table min-w-[1100px]"><caption className="sr-only">模型调用用量</caption><thead><tr>{['序号', '调用编号', '员工ID', '模型ID', '输入 / 输出Token', '原始预占', '估算成本', '时间', '状态', '操作'].map(title => <th key={title}>{title}</th>)}</tr></thead><tbody>
            {data?.items.map((item, index) => <tr key={item.id}><td>{(page - 1) * 20 + index + 1}</td><td title={item.error_code}>{item.id}</td><td>{item.user_id}</td><td>{item.product_id}</td><td>{item.prompt_tokens} / {item.completion_tokens}</td><td>{item.reserved_amount} {item.currency}</td><td>{item.status === 'pending_reconciliation' ? '待确认' : `${item.cost_amount} ${item.currency}`}</td><td>{shanghaiTime(item.created_at)}</td><td><Badge tone={item.status === 'pending_reconciliation' ? 'warning' : 'success'}>{{ pending_reconciliation: '进行中 / 待核对', settled: '已结算', reconciled: '已核对' }[item.status]}</Badge></td><td>{admin && item.status === 'pending_reconciliation' && <Button type="button" variant="ghost" disabled={busy} onClick={() => setSelected(item)}>核对</Button>}</td></tr>)}
            {!data?.items.length && <tr><td colSpan={10} className="text-center">{loading ? '正在加载…' : error ? '读取失败，请重试' : '暂无调用记录'}</td></tr>}
        </tbody></table></div><AccessPagination page={page} total={data?.total ?? 0} loading={loading || busy} onPage={setPage} /></Panel>
        {selected && <Modal title="核对模型调用" busy={busy} error={error} onClose={() => setSelected(null)}><form onSubmit={event => void reconcile(event)}><fieldset disabled={busy} className="space-y-4"><h2 className="text-sm font-semibold">核对调用 {selected.id}</h2><p className="text-sm">请先核对厂商账单或请求记录。未明确失败的调用可能已经产生费用；不能仅因超时填零。</p><Field label={`确认估算成本（${selected.currency}）`} name="cost" required pattern="[0-9]+(\.[0-9]{1,6})?" /><Field label="核对依据与原因" name="reason" required maxLength={2000} /><label className="flex items-center gap-2 text-sm"><input type="checkbox" required />我已核对厂商记录并确认金额。</label><div className="flex gap-2"><Button type="submit" busy={busy}>确认并释放原预占</Button><Button type="button" variant="secondary" disabled={busy} onClick={() => setSelected(null)}>取消</Button></div></fieldset></form></Modal>}
    </>;
}

import { Plus, RefreshCw } from 'lucide-react';
import { useCallback, useEffect, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { Link } from 'react-router-dom';

import { AccessPagination, endOfDay, inputDate, RouteDetails } from '../components/model-access';
import { Badge, Button, ErrorNotice, Field, PageHeader, Panel } from '../components/ui';
import { api } from '../lib/api';
import type { ModelCurrency, ModelProduct, Paged } from '../lib/api';

export function ModelCatalogPage() {
    const [page, setPage] = useState(1);
    const [data, setData] = useState<Paged<ModelProduct> | null>(null);
    const [selected, setSelected] = useState<ModelProduct | null>(null);
    const [loading, setLoading] = useState(false);
    const [pending, setPending] = useState(false);
    const [error, setError] = useState<unknown>(null);
    const [success, setSuccess] = useState('');
    const active = useRef<AbortController | null>(null);
    const requestKey = useRef('');
    const load = useCallback(async () => {
        active.current?.abort();
        const controller = new AbortController(); active.current = controller;
        setLoading(true); setError(null); setData(null);
        try { const result = await api.modelCatalog(page, controller.signal); if (!controller.signal.aborted) setData(result); }
        catch (failure) { if (!controller.signal.aborted) setError(failure); }
        finally { if (!controller.signal.aborted) setLoading(false); }
    }, [page]);
    useEffect(() => { void load(); return () => active.current?.abort(); }, [load]);

    async function submit(event: FormEvent<HTMLFormElement>) {
        event.preventDefault();
        if (!selected?.route) return;
        const fields = new FormData(event.currentTarget);
        setPending(true); setError(null); setSuccess('');
        try {
            await api.applyModel({ product_id: selected.id, route_id: selected.route.id,
                requested_monthly_budget: String(fields.get('budget')), currency: String(fields.get('currency')) as ModelCurrency,
                valid_until: endOfDay(String(fields.get('until'))), reason: String(fields.get('reason')),
                estimated_usage: String(fields.get('usage')), request_key: requestKey.current });
            setSelected(null); requestKey.current = ''; setSuccess('使用申请已提交，请在“我的申请”查看审批结果。');
        } catch (failure) { setError(failure); } finally { setPending(false); }
    }

    return <>
        <PageHeader eyebrow="MODEL CATALOG" title="模型目录" description="选择已发布逻辑模型，确认数据发送范围后申请使用权。"
            action={<div className="flex gap-2"><Link to="/applications" className="ui-button ui-button--secondary">我的申请</Link><Button variant="secondary" busy={loading} disabled={pending} onClick={() => { setSelected(null); void load(); }}><RefreshCw size={14} />刷新</Button></div>} />
        <ErrorNotice error={error} />{success && <p role="status" className="mb-3 rounded bg-brand-soft p-3 text-sm text-brand">{success}</p>}
        <Panel className="pt-4"><div className="table-scroll"><table className="ui-table min-w-[760px]"><caption className="sr-only">已发布逻辑模型</caption>
            <thead><tr>{['序号', '模型名称', '模型编码', '厂商 / 型号', '版本', '状态', '操作'].map(title => <th key={title} className={title === '状态' || title === '操作' ? 'table-action' : undefined}>{title}</th>)}</tr></thead>
            <tbody>{data?.items.map((model, index) => <tr key={model.id}><td className="table-index">{(page - 1) * 20 + index + 1}</td><td>{model.name}</td><td>{model.code}</td><td>{model.route ? `${model.route.provider} / ${model.route.model}` : '未发布'}</td><td>{model.route ? `v${model.route.version}` : '—'}</td><td className="table-action"><Badge tone={model.available ? 'success' : 'warning'}>{model.available ? '可申请' : '暂不可申请'}</Badge></td><td className="table-action"><Button variant="ghost" disabled={pending || loading || !model.available} onClick={() => { setSelected(model); requestKey.current = crypto.randomUUID(); setSuccess(''); }}><Plus size={13} />申请使用</Button></td></tr>)}</tbody>
        </table></div>{!data?.items.length && <p role="status" className="p-10 text-center text-sm text-muted">{loading ? '正在读取模型…' : error ? '模型目录读取失败，请重试' : '暂无已发布模型，请联系平台管理员发布'}</p>}
            <AccessPagination page={page} total={data?.total ?? 0} loading={loading || pending || !data} onPage={value => { setPage(value); setSelected(null); }} />
        </Panel>
        {selected?.route && <Panel key={selected.route.id} className="mt-3 p-4"><div className="mb-4 flex items-center justify-between"><h2 className="text-sm font-medium">申请使用 · {selected.name}</h2><Button variant="ghost" disabled={pending} onClick={() => setSelected(null)}>收起</Button></div>
            <RouteDetails route={selected.route} />
            <form onSubmit={event => void submit(event)} className="mt-4"><fieldset disabled={pending} className="grid gap-4 md:grid-cols-2">
                <Field label="申请月度金额" name="budget" inputMode="decimal" pattern="[0-9]+(\.[0-9]{1,6})?" required maxLength={25} placeholder="请输入大于0的金额" hint="按月金额上限，最多6位小数；不是预充值余额" />
                <div><label htmlFor="apply-currency" className="ui-field-label">币种</label><select id="apply-currency" name="currency" className="ui-select"><option value="CNY">CNY · 人民币</option><option value="USD">USD · 美元</option></select></div>
                <Field label="有效期至（上海时区当日结束）" name="until" type="date" min={inputDate(new Date().toISOString())} required />
                <Field label="预计使用量" name="usage" required maxLength={1000} placeholder="例如：每天约20次文档或代码辅助" />
                <div className="md:col-span-2"><label htmlFor="apply-reason" className="ui-field-label">使用用途</label><textarea id="apply-reason" name="reason" className="ui-textarea" maxLength={2000} required placeholder="请说明工作场景及使用目的" /></div>
                <label className="flex items-start gap-2 text-xs leading-6 text-muted md:col-span-2"><input type="checkbox" required className="mt-1.5 accent-brand" />我已确认以上数据发送范围。审批通过只建立使用授权，个人 Key、正式 Chat 和费用扣减将后续接入。</label>
                <div><Button type="submit" busy={pending}>提交使用申请</Button></div>
            </fieldset></form>
        </Panel>}
    </>;
}

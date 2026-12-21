import { useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import { Link } from 'react-router-dom';
import { useAuth } from '../auth';
import { api, type InvocationBudget, type InvocationPrice, type ModelCurrency } from '../lib/api';
import { Button, ErrorNotice, Field, PageHeader, Panel, Modal } from '../components/ui';

export function InvocationSettingsPage() {
    const { user } = useAuth();
    const [tab, setTab] = useState<'budgets' | 'prices'>('budgets');
    const [budgets, setBudgets] = useState<InvocationBudget[]>([]);
    const [prices, setPrices] = useState<InvocationPrice[]>([]);
    const [budget, setBudget] = useState<InvocationBudget | null>(null);
    const [price, setPrice] = useState<InvocationPrice | null>(null);
    const [page, setPage] = useState(1);
    const [revision, setRevision] = useState(0);
    const [busy, setBusy] = useState(false);
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState<unknown>(null);
    const [success, setSuccess] = useState('');
    const [editing, setEditing] = useState(false);
    useEffect(() => {
        if (!user?.admin) return;
        const controller = new AbortController(); setLoading(true); setError(null); setBudgets([]); setPrices([]);
        const read = tab === 'budgets' ? api.invocationBudgets(page, controller.signal).then(data => setBudgets(data.items)) : api.invocationPrices(page, controller.signal).then(data => setPrices(data.items));
        read.catch(failure => { if (!controller.signal.aborted) setError(failure); }).finally(() => { if (!controller.signal.aborted) setLoading(false); });
        return () => controller.abort();
    }, [user?.admin, tab, page, revision]);

    async function save(event: FormEvent<HTMLFormElement>) {
        event.preventDefault(); const data = new FormData(event.currentTarget);
        setBusy(true); setError(null); setSuccess('');
        try {
            const currency = String(data.get('currency')) as ModelCurrency;
            const status = Number(data.get('status'));
            if (tab === 'budgets') await api.saveInvocationBudget({ scope: Number(data.get('scope')) as 2 | 3, subject_id: String(data.get('subject_id')), currency, status, monthly_limit: String(data.get('amount')), reason: String(data.get('reason')), version: budget?.version ?? 0 });
            else await api.saveInvocationPrice(String(data.get('route_id')), { currency, status, input_per_million: String(data.get('input')), output_per_million: String(data.get('output')), reserve_per_call: String(data.get('reserve')), max_output_tokens: Number(data.get('max_output')), source: String(data.get('source')), version: price?.version ?? 0 });
            setBudget(null); setPrice(null); setEditing(false); setRevision(value => value + 1); setSuccess('配置已保存，历史用量和未决预占不会清零。');
        } catch (failure) { setError(failure); } finally { setBusy(false); }
    }

    if (!user?.admin) return <Panel className="p-4">仅平台管理员可以配置预算与费率。</Panel>;
    const rows = tab === 'budgets' ? budgets : prices;
    return <>
        <PageHeader eyebrow="INVOCATION SETTINGS" title="预算费率" description="员工调用前须显式配置部门、个人预算及路由估算费率。不预设金额，不宣称已证明严格费用上界。" action={<Link to="/model-publishing" className="ui-button ui-button--secondary">模型发布与公司预算</Link>} />
        <div className="mb-3 flex gap-2">{(['budgets', 'prices'] as const).map(value => <Button type="button" key={value} disabled={busy} variant={tab === value ? 'primary' : 'secondary'} onClick={() => { setTab(value); setPage(1); setBudget(null); setPrice(null); setSuccess(''); }}>{value === 'budgets' ? '部门与员工预算' : '发布版本费率'}</Button>)}</div>
        <ErrorNotice error={error} />{success && <p role="status" className="mb-3 p-3 text-sm text-brand">{success}</p>}
        <Panel className="mb-3"><div className="table-scroll"><table className="ui-table min-w-[850px]"><caption className="sr-only">调用配置</caption><thead><tr>{['序号', '主体 / 路由ID', '范围 / 每百万输入输出费率', '月度上限 / 单次预占', '币种', '状态', '操作'].map(title => <th key={title}>{title}</th>)}</tr></thead><tbody>
            {tab === 'budgets' ? budgets.map((item, index) => <tr key={item.id}><td>{(page - 1) * 20 + index + 1}</td><td>{item.subject_id}</td><td>{item.scope === 2 ? '部门' : '员工'}</td><td>{item.monthly_limit}</td><td>{item.currency}</td><td>{item.status === 1 ? '启用' : '停用'}</td><td><Button type="button" variant="ghost" disabled={busy} onClick={() => { setBudget(item); setPrice(null); setEditing(true); }}>编辑</Button></td></tr>) : prices.map((item, index) => <tr key={item.id}><td>{(page - 1) * 20 + index + 1}</td><td>{item.route_id}</td><td>{item.input_per_million} / {item.output_per_million}</td><td>{item.reserve_per_call}</td><td>{item.currency}</td><td>{item.status === 1 ? '启用' : '停用'}</td><td><Button type="button" variant="ghost" disabled={busy} onClick={() => { setPrice(item); setBudget(null); setEditing(true); }}>编辑</Button></td></tr>)}
            {!rows.length && <tr><td colSpan={7} className="text-center">{loading ? '正在加载…' : error ? '读取失败，请刷新' : '暂无配置'}</td></tr>}
        </tbody></table></div><div className="table-pagination"><span>第 {page} 页 · 每页20条</span><div className="flex gap-2"><Button type="button" variant="secondary" disabled={busy || loading || page <= 1} onClick={() => setPage(value => value - 1)}>上一页</Button><Button type="button" variant="secondary" disabled={busy || loading || rows.length < 20} onClick={() => setPage(value => value + 1)}>下一页</Button><Button type="button" variant="secondary" disabled={busy || loading} onClick={() => setRevision(value => value + 1)}>刷新</Button></div></div></Panel>
        <Button className="mb-3" disabled={busy || loading} onClick={() => { setBudget(null); setPrice(null); setEditing(true); }}>新增配置</Button>
        {editing && <Modal title={budget || price ? "编辑配置" : "新增配置"} busy={busy} error={error} onClose={() => setEditing(false)}><form key={`${tab}-${budget?.id ?? price?.id ?? 'new'}-${revision}`} onSubmit={event => void save(event)}><fieldset disabled={busy || loading} className="space-y-4">
            <div className="grid gap-4 md:grid-cols-2">
                {tab === 'budgets' ? <><div><label htmlFor="budget-scope" className="ui-field-label">预算范围</label><select id="budget-scope" name="scope" className="ui-select" defaultValue={budget?.scope ?? 3} disabled={!!budget}><option value="3">员工跨模型预算</option><option value="2">部门跨模型预算</option></select>{budget && <input type="hidden" name="scope" value={budget.scope} />}</div><Field label="员工或部门ID" name="subject_id" required pattern="[0-9]+" readOnly={!!budget} defaultValue={budget?.subject_id} hint="填写系统中的员工ID或部门ID。" /><Field label="月度金额上限" name="amount" required pattern="[0-9]+(\.[0-9]{1,6})?" defaultValue={budget?.monthly_limit} /><Field label="调整原因" name="reason" required maxLength={2000} /></> : <><Field label="发布路由ID" name="route_id" required pattern="[0-9]+" readOnly={!!price} defaultValue={price?.route_id} hint="从模型目录或授权详情复制路由ID，每个发布版本单独配置。" /><Field label="每百万输入Token估算成本" name="input" required pattern="[0-9]+(\.[0-9]{1,6})?" defaultValue={price?.input_per_million} /><Field label="每百万输出Token估算成本" name="output" required pattern="[0-9]+(\.[0-9]{1,6})?" defaultValue={price?.output_per_million} /><Field label="单次保守预占金额" name="reserve" required pattern="[0-9]+(\.[0-9]{1,6})?" defaultValue={price?.reserve_per_call} hint="需管理员确认覆盖计费风险；超出预占则保留记录等待核对。" /><Field label="最大输出Token" name="max_output" type="number" required min={1} max={8192} defaultValue={price?.max_output_tokens} /><Field label="费率与预占依据" name="source" required maxLength={1000} defaultValue={price?.source} hint="填写型号、地域、核对日期与官方价格依据；按统一保守费率估算，不等同厂商账单。" /></>}
                <div><label htmlFor="invocation-currency" className="ui-field-label">币种</label><select id="invocation-currency" name="currency" className="ui-select" defaultValue={budget?.currency ?? price?.currency ?? 'CNY'} disabled={!!budget}><option value="CNY">CNY</option><option value="USD">USD</option></select>{budget && <input type="hidden" name="currency" value={budget.currency} />}</div>
                <div><label htmlFor="invocation-status" className="ui-field-label">状态</label><select id="invocation-status" name="status" className="ui-select" defaultValue={budget?.status ?? price?.status ?? 0}><option value="0">停用</option><option value="1">启用</option></select></div>
            </div><Button type="submit" busy={busy}>保存配置</Button>
        </fieldset></form></Modal>}
    </>;
}

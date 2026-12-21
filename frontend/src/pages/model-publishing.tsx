import { Plus, RefreshCw } from 'lucide-react';
import { useCallback, useEffect, useRef, useState } from 'react';
import type { FormEvent } from 'react';

import { useAuth } from '../auth';
import { AccessPagination } from '../components/model-access';
import { Badge, Button, ErrorNotice, Field, PageHeader, Panel, Modal } from '../components/ui';
import { api } from '../lib/api';
import type { CompanyModelBudget, ModelCurrency, ModelDeployment, ModelProduct, Paged } from '../lib/api';

export function ModelPublishingPage() {
    const { user } = useAuth();
    const [page, setPage] = useState(1);
    const [products, setProducts] = useState<Paged<ModelProduct> | null>(null);
    const [deployments, setDeployments] = useState<ModelDeployment[]>([]);
    const [budgets, setBudgets] = useState<CompanyModelBudget[]>([]);
    const [editing, setEditing] = useState<ModelProduct | null>(null);
    const [creating, setCreating] = useState(false);
    const [statusTarget, setStatusTarget] = useState<ModelProduct | null>(null);
    const [budgetCurrency, setBudgetCurrency] = useState<ModelCurrency | null>(null);
    const [loading, setLoading] = useState(false);
    const [pending, setPending] = useState(false);
    const [error, setError] = useState<unknown>(null);
    const [success, setSuccess] = useState('');
    const active = useRef<AbortController | null>(null);
    const load = useCallback(async () => {
        if (!user?.admin) return;
        active.current?.abort(); const controller = new AbortController(); active.current = controller;
        setLoading(true); setError(null); setProducts(null); setDeployments([]); setBudgets([]); setEditing(null); setCreating(false); setBudgetCurrency(null); setStatusTarget(null);
        try {
            const [models, sources, limits] = await Promise.all([api.modelProducts(page, controller.signal), api.modelDeployments(controller.signal), api.companyModelBudgets(controller.signal)]);
            if (!controller.signal.aborted) { setProducts(models); setDeployments(sources); setBudgets(limits); }
        } catch (failure) { if (!controller.signal.aborted) setError(failure); }
        finally { if (!controller.signal.aborted) setLoading(false); }
    }, [page, user?.admin]);
    useEffect(() => { void load(); return () => active.current?.abort(); }, [load]);

    async function mutate(work: () => Promise<unknown>, message: string) {
        setPending(true); setError(null); setSuccess('');
        try { await work(); setSuccess(message); await load(); }
        catch (failure) { setError(failure); } finally { setPending(false); }
    }

    async function publish(event: FormEvent<HTMLFormElement>) {
        event.preventDefault(); const fields = new FormData(event.currentTarget);
        await mutate(() => api.publishModel({ code: String(fields.get('code')), name: String(fields.get('name')),
            resource_id: String(fields.get('resource')), data_policy: String(fields.get('policy')), version: editing?.version ?? 0 }),
        '逻辑模型新版本已发布，员工可申请；旧授权不会自动扩展到新版本。');
    }

    async function saveBudget(event: FormEvent<HTMLFormElement>, currency: ModelCurrency, current?: CompanyModelBudget) {
        event.preventDefault(); const fields = new FormData(event.currentTarget);
        await mutate(() => api.saveCompanyModelBudget(currency, { monthly_limit: String(fields.get('amount')),
            status: Number(fields.get('status')), version: current?.version ?? 0, reason: String(fields.get('reason')) }),
        `${currency} 公司预算规则已保存。`);
    }

    if (!user?.admin) return <Panel className="p-8 text-center">仅平台管理员可发布模型或调整公司预算。</Panel>;
    return <>
        <PageHeader eyebrow="MODEL PUBLISHING" title="模型发布" description="将登记型号发布为员工可申请的逻辑模型；公司预算必须显式配置，默认无可用预算。"
            action={<div className="flex gap-2"><Button variant="secondary" busy={loading} disabled={pending} onClick={() => void load()}><RefreshCw size={14} />刷新</Button><Button disabled={pending || loading || !products} onClick={() => { setCreating(true); setEditing(null); }}><Plus size={14} />发布逻辑模型</Button></div>} />
        <ErrorNotice error={error} />{success && <p role="status" className="mb-3 rounded bg-brand-soft p-3 text-sm text-brand">{success}</p>}
        <Panel className="pt-4"><div className="table-scroll"><table className="ui-table min-w-[850px]"><caption className="sr-only">公司逻辑模型</caption><thead><tr>{['序号', '名称', '编码', '发布版本', '真实部署', '状态', '操作'].map(title => <th key={title} className={title === '状态' || title === '操作' ? 'table-action' : undefined}>{title}</th>)}</tr></thead><tbody>{products?.items.map((product, index) => <tr key={product.id}><td className="table-index">{(page - 1) * 20 + index + 1}</td><td>{product.name}</td><td>{product.code}</td><td>{product.route ? `v${product.route.version}` : '未发布'}</td><td>{product.route ? `${product.route.provider} / ${product.route.model}` : '—'}</td><td className="table-action"><Badge tone={product.available ? 'success' : 'warning'}>{product.status === 0 ? '已停用' : product.available ? '已发布' : '部署不可用'}</Badge></td><td className="table-action"><Button variant="ghost" disabled={pending || loading} onClick={() => { setEditing(product); setCreating(false); }}>发布新版本</Button><Button variant="ghost" disabled={pending || loading} onClick={() => { setError(null); setStatusTarget(product); }}>{product.status === 1 ? '停用' : '启用'}</Button></td></tr>)}</tbody></table></div>
            {!products?.items.length && <p role="status" className="p-10 text-center text-sm text-muted">{loading ? '正在读取逻辑模型…' : error ? '读取失败，请刷新重试' : '暂无已发布逻辑模型，请选择已登记型号发布'}</p>}
            <AccessPagination page={page} total={products?.total ?? 0} loading={pending || loading || !products} onPage={setPage} />
        </Panel>
        {(creating || editing) && <Modal title={editing ? `发布新版本 · ${editing.name}` : "发布逻辑模型"} busy={pending} error={error} onClose={() => { setEditing(null); setCreating(false); }}>
            <form onSubmit={event => void publish(event)}><fieldset disabled={pending || loading || !deployments.length} className="grid gap-4 md:grid-cols-2">
                <Field label="逻辑模型编码" name="code" required pattern="[a-z][a-z0-9\-]{2,63}" minLength={3} maxLength={64} readOnly={!!editing} defaultValue={editing?.code} placeholder="例如：general-chat" hint="3～64位小写字母、数字或连字符；发布后保持稳定" />
                <Field label="显示名称" name="name" required maxLength={100} defaultValue={editing?.name} />
                <div className="md:col-span-2"><label htmlFor="publish-resource" className="ui-field-label">真实主部署</label><select id="publish-resource" name="resource" required className="ui-select" defaultValue={editing?.route?.resource_id ?? ''}><option value="" disabled>请选择当前启用的登记型号</option>{deployments.map(item => <option key={item.id} value={item.id}>{item.provider} / {item.model} · {item.name}</option>)}</select></div>
                <div className="md:col-span-2"><label htmlFor="publish-policy" className="ui-field-label">数据发送范围说明</label><textarea id="publish-policy" className="ui-textarea" name="policy" required maxLength={2000} defaultValue={editing?.route?.data_policy} placeholder="说明允许发送的数据等级及禁止发送的信息，供员工申请时确认" /></div>
                <p className="text-xs leading-6 text-muted md:col-span-2">当前仅支持一个主部署，无自动降级。修改部署或发送范围会创建新版本；旧申请须撤回重提，旧授权仍绑定原版本。发布不等于员工获权，仍需个人Key、费率及四层预算才能调用。</p>
                <div><Button type="submit" busy={pending}>确认发布新版本</Button></div>
            </fieldset></form>{!deployments.length && <p className="mt-3 text-sm text-muted">暂无可发布资源，请先在模型资源中登记并启用厂商与型号。</p>}
        </Modal>}
        {statusTarget && <Modal title="确认模型状态变更" busy={pending} error={error} onClose={() => setStatusTarget(null)}><p className="mb-4 text-sm">确认{statusTarget.status === 1 ? '停用' : '启用'}逻辑模型“{statusTarget.name}”？</p><Button busy={pending} onClick={() => void mutate(() => api.modelProductStatus(statusTarget.id, statusTarget.status === 1 ? 0 : 1, statusTarget.version), '逻辑模型状态已更新。')}>确认变更</Button></Modal>}
        <Panel className="mt-3 p-4"><h2 className="mb-2 text-sm font-medium">公司共享月度金额上限</h2><p className="mb-4 text-xs leading-6 text-muted">未配置或停用的币种不能批准使用申请。批准额度不是预分配余额，审批不会提高公司上限；员工API调用按公司、部门、个人与模型四层预占，成功后结算估算成本；其他调用入口尚未接入该账本。</p>
            <div className="grid gap-4 xl:grid-cols-2">{(['CNY', 'USD'] as const).map(currency => {
                const current = budgets.find(item => item.currency === currency);
                return <div key={currency} className="rounded border border-line p-4"><div className="mb-3 flex items-center justify-between"><span>{currency} · {current?.monthly_limit ?? '未配置'}</span><Button disabled={pending || loading} variant="secondary" onClick={() => setBudgetCurrency(currency)}>配置预算</Button></div>{budgetCurrency === currency && <Modal title={`公司共享预算 · ${currency}`} busy={pending} error={error} onClose={() => setBudgetCurrency(null)}><form key={`${currency}-${current?.version ?? 'empty'}`} onSubmit={event => void saveBudget(event, currency, current)} className="rounded border border-line p-4"><fieldset disabled={pending || loading || !products} className="space-y-4"><div className="flex justify-between"><h3 className="text-sm font-medium">{currency}</h3><Badge>{current ? current.status === 1 ? '已启用' : '已停用' : '未配置'}</Badge></div>
                    <Field label="月度共享金额上限" name="amount" required inputMode="decimal" pattern="[0-9]+(\.[0-9]{1,6})?" maxLength={25} defaultValue={current?.monthly_limit} />
                    <div><label htmlFor={`budget-status-${currency}`} className="ui-field-label">规则状态</label><select id={`budget-status-${currency}`} name="status" className="ui-select" defaultValue={current?.status ?? 1}><option value="1">启用</option><option value="0">停用</option></select></div>
                    <Field label="调整原因" name="reason" required maxLength={2000} placeholder="请输入配置或调整原因" /><Button variant="secondary" type="submit" busy={pending}>保存 {currency} 预算规则</Button>
                </fieldset></form></Modal>}</div>;
            })}</div>
        </Panel>
    </>;
}

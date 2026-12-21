import { defineComponent, ref, shallowRef, toRefs, watch } from 'vue';
import { Plus, RefreshCw } from '@lucide/vue';

import { useAuth } from '../auth';
import { AccessPagination } from '../components/model-access';
import { Badge, Button, ErrorNotice, Field, PageHeader, Panel, Modal } from '../components/ui';
import { api } from '../lib/api';
import type { CompanyModelBudget, ModelCurrency, ModelDeployment, ModelProduct, Paged } from '../lib/api';

export const ModelPublishingPage = defineComponent(() => {
    const { user } = toRefs(useAuth());
    const page = ref(1);
    const products = ref<Paged<ModelProduct> | null>(null);
    const deployments = ref<ModelDeployment[]>([]);
    const budgets = ref<CompanyModelBudget[]>([]);
    const editing = ref<ModelProduct | null>(null);
    const creating = ref(false);
    const statusTarget = ref<ModelProduct | null>(null);
    const budgetCurrency = ref<ModelCurrency | null>(null);
    const loading = ref(false);
    const pending = ref(false);
    const error = ref<unknown>(null);
    const success = ref('');
    const active = shallowRef<AbortController | null>(null);
    const load = async () => {
        if (!user.value?.admin) return;
        active.value?.abort(); const controller = new AbortController(); active.value = controller;
        loading.value = true; error.value = null; products.value = null; deployments.value = []; budgets.value = []; editing.value = null; creating.value = false; budgetCurrency.value = null; statusTarget.value = null;
        try {
            const [models, sources, limits] = await Promise.all([api.modelProducts(page.value, controller.signal), api.modelDeployments(controller.signal), api.companyModelBudgets(controller.signal)]);
            if (!controller.signal.aborted) { products.value = models; deployments.value = sources; budgets.value = limits; }
        } catch (failure) { if (!controller.signal.aborted) error.value = failure; }
        finally { if (!controller.signal.aborted) loading.value = false; }
    };
    watch(() => [page.value, user.value?.admin], (_value, _previous, onCleanup) => {
        void load();
        onCleanup(() => active.value?.abort());
    }, { immediate: true, flush: 'post' });
    async function mutate(work: () => Promise<unknown>, message: string) {
        pending.value = true; error.value = null; success.value = '';
        try { await work(); success.value = message; await load(); }
        catch (failure) { error.value = failure; } finally { pending.value = false; }
    }
    async function publish(event: SubmitEvent) {
        event.preventDefault(); const fields = new FormData((event.currentTarget as HTMLFormElement));
        await mutate(() => api.publishModel({ code: String(fields.get('code')), name: String(fields.get('name')),
            resource_id: String(fields.get('resource')), data_policy: String(fields.get('policy')), version: editing.value?.version ?? 0 }),
        '逻辑模型新版本已发布，员工可申请；旧授权不会自动扩展到新版本。');
    }
    async function saveBudget(event: SubmitEvent, currency: ModelCurrency, current?: CompanyModelBudget) {
        event.preventDefault(); const fields = new FormData((event.currentTarget as HTMLFormElement));
        await mutate(() => api.saveCompanyModelBudget(currency, { monthly_limit: String(fields.get('amount')),
            status: Number(fields.get('status')), version: current?.version ?? 0, reason: String(fields.get('reason')) }),
        `${currency} 公司预算规则已保存。`);
    }
    return () => {
        if (!user.value?.admin) return <Panel class="p-8 text-center">仅平台管理员可发布模型或调整公司预算。</Panel>;
        return <>
        <PageHeader eyebrow="MODEL PUBLISHING" title="模型发布" description="将登记型号发布为员工可申请的逻辑模型；公司预算必须显式配置，默认无可用预算。"
            action={<div class="flex gap-2"><Button variant="secondary" busy={loading.value} disabled={pending.value} onClick={() => void load()}><RefreshCw size={14} />刷新</Button><Button disabled={pending.value || loading.value || !products.value} onClick={() => { creating.value = true; editing.value = null; }}><Plus size={14} />发布逻辑模型</Button></div>} />
        <ErrorNotice error={error.value} />{success.value && <p role="status" class="mb-3 rounded bg-brand-soft p-3 text-sm text-brand">{success.value}</p>}
        <Panel class="pt-4"><div class="table-scroll"><table class="ui-table min-w-[850px]"><caption class="sr-only">公司逻辑模型</caption><thead><tr>{['序号', '名称', '编码', '发布版本', '真实部署', '状态', '操作'].map(title => <th key={title} class={title === '状态' || title === '操作' ? 'table-action' : undefined}>{title}</th>)}</tr></thead><tbody>{products.value?.items.map((product, index) => <tr key={product.id}><td class="table-index">{(page.value - 1) * 20 + index + 1}</td><td>{product.name}</td><td>{product.code}</td><td>{product.route ? `v${product.route.version}` : '未发布'}</td><td>{product.route ? `${product.route.provider} / ${product.route.model}` : '—'}</td><td class="table-action"><Badge tone={product.available ? 'success' : 'warning'}>{product.status === 0 ? '已停用' : product.available ? '已发布' : '部署不可用'}</Badge></td><td class="table-action"><Button variant="ghost" disabled={pending.value || loading.value} onClick={() => { editing.value = product; creating.value = false; }}>发布新版本</Button><Button variant="ghost" disabled={pending.value || loading.value} onClick={() => { error.value = null; statusTarget.value = product; }}>{product.status === 1 ? '停用' : '启用'}</Button></td></tr>)}</tbody></table></div>
            {!products.value?.items.length && <p role="status" class="p-10 text-center text-sm text-muted">{loading.value ? '正在读取逻辑模型…' : error.value ? '读取失败，请刷新重试' : '暂无已发布逻辑模型，请选择已登记型号发布'}</p>}
            <AccessPagination page={page.value} total={products.value?.total ?? 0} loading={pending.value || loading.value || !products.value} onPage={(value => { page.value = value; })} />
        </Panel>
        {(creating.value || editing.value) && <Modal title={editing.value ? `发布新版本 · ${editing.value.name}` : "发布逻辑模型"} busy={pending.value} error={error.value} onClose={() => { editing.value = null; creating.value = false; }}>
            <form onSubmit={event => void publish(event)}><fieldset disabled={pending.value || loading.value || !deployments.value.length} class="grid gap-4 md:grid-cols-2">
                <Field label="逻辑模型编码" name="code" required pattern="[a-z][a-z0-9\-]{2,63}" minlength={3} maxlength={64} readonly={!!editing.value} defaultValue={editing.value?.code} placeholder="例如：general-chat" hint="3～64位小写字母、数字或连字符；发布后保持稳定" />
                <Field label="显示名称" name="name" required maxlength={100} defaultValue={editing.value?.name} />
                <div class="md:col-span-2"><label for="publish-resource" class="ui-field-label">真实主部署</label><select id="publish-resource" name="resource" required class="ui-select" v-initialValue={editing.value?.route?.resource_id ?? ''}><option value="" disabled>请选择当前启用的登记型号</option>{deployments.value.map(item => <option key={item.id} value={item.id}>{item.provider} / {item.model} · {item.name}</option>)}</select></div>
                <div class="md:col-span-2"><label for="publish-policy" class="ui-field-label">数据发送范围说明</label><textarea id="publish-policy" class="ui-textarea" name="policy" required maxlength={2000} v-initialValue={editing.value?.route?.data_policy} placeholder="说明允许发送的数据等级及禁止发送的信息，供员工申请时确认" /></div>
                <p class="text-xs leading-6 text-muted md:col-span-2">当前仅支持一个主部署，无自动降级。修改部署或发送范围会创建新版本；旧申请须撤回重提，旧授权仍绑定原版本。发布不等于员工获权，仍需个人Key、费率及四层预算才能调用。</p>
                <div><Button type="submit" busy={pending.value}>确认发布新版本</Button></div>
            </fieldset></form>{!deployments.value.length && <p class="mt-3 text-sm text-muted">暂无可发布资源，请先在模型资源中登记并启用厂商与型号。</p>}
        </Modal>}
        {statusTarget.value && <Modal title="确认模型状态变更" busy={pending.value} error={error.value} onClose={() => statusTarget.value = null}><p class="mb-4 text-sm">确认{statusTarget.value.status === 1 ? '停用' : '启用'}逻辑模型“{statusTarget.value.name}”？</p><Button busy={pending.value} onClick={() => { const target = statusTarget.value; if (target) void mutate(() => api.modelProductStatus(target.id, target.status === 1 ? 0 : 1, target.version), '逻辑模型状态已更新。'); }}>确认变更</Button></Modal>}
        <Panel class="mt-3 p-4"><h2 class="mb-2 text-sm font-medium">公司共享月度金额上限</h2><p class="mb-4 text-xs leading-6 text-muted">未配置或停用的币种不能批准使用申请。批准额度不是预分配余额，审批不会提高公司上限；员工API调用按公司、部门、个人与模型四层预占，成功后结算估算成本；其他调用入口尚未接入该账本。</p>
            <div class="grid gap-4 xl:grid-cols-2">{(['CNY', 'USD'] as const).map(currency => {
                const current = budgets.value.find(item => item.currency === currency);
                return <div key={currency} class="rounded border border-line p-4"><div class="mb-3 flex items-center justify-between"><span>{currency} · {current?.monthly_limit ?? '未配置'}</span><Button disabled={pending.value || loading.value} variant="secondary" onClick={() => budgetCurrency.value = currency}>配置预算</Button></div>{budgetCurrency.value === currency && <Modal title={`公司共享预算 · ${currency}`} busy={pending.value} error={error.value} onClose={() => budgetCurrency.value = null}><form key={`${currency}-${current?.version ?? 'empty'}`} onSubmit={event => void saveBudget(event, currency, current)} class="rounded border border-line p-4"><fieldset disabled={pending.value || loading.value || !products.value} class="space-y-4"><div class="flex justify-between"><h3 class="text-sm font-medium">{currency}</h3><Badge>{current ? current.status === 1 ? '已启用' : '已停用' : '未配置'}</Badge></div>
                    <Field label="月度共享金额上限" name="amount" required inputmode="decimal" pattern="[0-9]+(\.[0-9]{1,6})?" maxlength={25} defaultValue={current?.monthly_limit} />
                    <div><label for={`budget-status-${currency}`} class="ui-field-label">规则状态</label><select id={`budget-status-${currency}`} name="status" class="ui-select" v-initialValue={current?.status ?? 1}><option value="1">启用</option><option value="0">停用</option></select></div>
                    <Field label="调整原因" name="reason" required maxlength={2000} placeholder="请输入配置或调整原因" /><Button variant="secondary" type="submit" busy={pending.value}>保存 {currency} 预算规则</Button>
                </fieldset></form></Modal>}</div>;
            })}</div>
        </Panel>
    </>;
    };
}, { name: 'ModelPublishingPage', inheritAttrs: false });

import { defineComponent, ref, toRefs, watch } from 'vue';

import { useAuth } from '../auth';
import { Badge, Button, ErrorNotice, Field, PageHeader, Panel, Modal, SelectValue } from '../components/ui';
import { api, type CompanyModelBudget, type ModelCurrency, type BudgetCurrency } from '../lib/api';
import { formatMoney } from '../lib/money';
import { InvocationSettingsPage } from './invocation-settings';

export const BudgetSettingsPage = defineComponent(() => {
    const { user } = toRefs(useAuth());
    const policy = ref<BudgetCurrency | null>(null);
    const budgets = ref<CompanyModelBudget[]>([]);
    const budgetCurrency = ref<ModelCurrency | null>(null);
    const loading = ref(false);
    const busy = ref(false);
    const error = ref<unknown>(null);
    const success = ref('');
    const revision = ref(0);
    watch(() => [user.value?.admin, revision.value], (_value, _previous, onCleanup) => {
        if (!user.value?.admin) return;
        const controller = new AbortController();
        loading.value = true; error.value = null; budgets.value = [];
        Promise.all([api.companyModelBudgets(controller.signal), api.budgetCurrency(controller.signal)])
            .then(([value, config]) => { if (!controller.signal.aborted) { budgets.value = value; policy.value = config; } })
            .catch(failure => { if (!controller.signal.aborted) error.value = failure; })
            .finally(() => { if (!controller.signal.aborted) loading.value = false; });
        onCleanup(() => controller.abort());
    }, { immediate: true, flush: 'post' });
    async function saveBudget(event: SubmitEvent, currency: ModelCurrency, current?: CompanyModelBudget) {
        event.preventDefault(); const fields = new FormData(event.currentTarget as HTMLFormElement);
        busy.value = true; error.value = null; success.value = '';
        try {
            await api.saveCompanyModelBudget(currency, { monthly_limit: String(fields.get('amount')),
                status: Number(fields.get('status')), version: current?.version ?? 0,
                reason: String(fields.get('reason')) });
            budgetCurrency.value = null; success.value = `${currency} 公司预算规则已保存。`; revision.value++;
        } catch (failure) { error.value = failure; } finally { busy.value = false; }
    }
    return () => {
        if (!user.value?.admin) return <Panel class="p-8 text-center">仅平台管理员可配置预算。</Panel>;
        return <>
        <PageHeader eyebrow="BUDGET SETTINGS" title="预算配置" description="统一管理公司、部门与员工跨模型共享的月度预算；模型费率在模型发布中配置。"
            action={<Button variant="secondary" busy={loading.value} disabled={busy.value} onClick={() => revision.value++}>刷新公司预算</Button>} />
        <ErrorNotice error={error.value} />{success.value && <p role="status" class="mb-3 text-sm text-brand">{success.value}</p>}
        {policy.value && <Panel class="mb-3 p-4"><h2 class="mb-2 text-sm font-medium">自动汇率</h2><p class="text-sm">{policy.value.rate_available ? `1 USD ≈ ${formatMoney(policy.value.usd_cny)} CNY` : '汇率暂不可用，稍后自动重试'}</p><p class="mt-2 text-xs text-muted">来源：{policy.value.source} · 每小时自动获取最新参考汇率{policy.value.rate_date ? ` · 汇率日期：${policy.value.rate_date}` : ''}。CNY 与 USD 是同一份预算的两种显示，不叠加额度；实际按 {policy.value.currency} 记账。</p></Panel>}

        <Panel class="mt-3 p-4"><h2 class="mb-2 text-sm font-medium">公司共享月度金额上限</h2><p class="mb-4 text-xs leading-6 text-muted">公司预算未配置或停用时不能调用。超管共用公司预算；普通员工还需部门、个人与模型授权预算。系统按请求自动冻结预算，完成后按实际用量和费率结算。</p>
            <div class="grid gap-4 xl:grid-cols-2">{(policy.value ? ['CNY', 'USD'] as ModelCurrency[] : []).map(currency => {
                const current = budgets.value.find(item => item.currency === policy.value?.currency);
                const base = currency === policy.value?.currency;
                const multiplier = base ? 1 : policy.value?.currency === 'CNY' ? 1 / Number(policy.value.usd_cny) : Number(policy.value?.usd_cny);
                const amount = current && (base || policy.value?.rate_available) ? formatMoney(Number(current.monthly_limit) * multiplier) : null;
                return <div key={currency} class="rounded border border-line p-4"><div class="mb-3 flex items-center justify-between"><span>{currency} · {amount ?? (current ? '暂无法折算' : '未配置')}</span>{base ? <Button disabled={busy.value || loading.value} variant="secondary" onClick={() => budgetCurrency.value = currency}>配置预算</Button> : <Badge>折算额度</Badge>}</div>{budgetCurrency.value === currency && <Modal title={`公司共享预算 · ${currency}`} busy={busy.value} error={error.value} onClose={() => budgetCurrency.value = null}><form key={`${currency}-${current?.version ?? 'empty'}`} onSubmit={event => void saveBudget(event, currency, current)} class="rounded border border-line p-4"><fieldset disabled={busy.value || loading.value} class="space-y-4"><div class="flex justify-between"><h3 class="text-sm font-medium">{currency}</h3><Badge>{current ? current.status === 1 ? '已启用' : '已停用' : '未配置'}</Badge></div>
                    <Field label="月度共享金额上限" name="amount" required inputmode="decimal" pattern="[0-9]+([.][0-9]{1,2})?" maxlength={25} defaultValue={current ? Number(current.monthly_limit).toFixed(2) : undefined} />
                    <div><label for={`budget-status-${currency}`} class="ui-field-label">规则状态</label><select id={`budget-status-${currency}`} required name="status" class="ui-select" v-initialValue={current?.status ?? 1}><SelectValue /><option value="1">启用</option><option value="0">停用</option></select></div>
                    <Field label="调整原因" name="reason" maxlength={2000} placeholder="请输入配置或调整原因" /><Button variant="secondary" type="submit" busy={busy.value}>保存 {currency} 预算规则</Button>
                </fieldset></form></Modal>}</div>;
            })}</div>
        </Panel>
        {policy.value && <InvocationSettingsPage currency={policy.value.currency} />}
    </>;
    };
}, { name: 'BudgetSettingsPage', inheritAttrs: false });

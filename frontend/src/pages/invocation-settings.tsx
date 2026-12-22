import { computed, defineComponent, ref, toRefs, watch } from 'vue';

import { RouterLink } from 'vue-router';
import { useAuth } from '../auth';
import { api, type InvocationBudget, type InvocationPrice, type ModelCurrency } from '../lib/api';
import { UsageTrends } from '../components/usage-trends';
import { Button, ErrorNotice, Field, PageHeader, Panel, Modal } from '../components/ui';

export const InvocationSettingsPage = defineComponent(() => {
    const { user } = toRefs(useAuth());
    const days = ref<7 | 30>(7);
    const currency = ref<ModelCurrency>('CNY');
    const tab = ref<'budgets' | 'prices'>('budgets');
    const budgets = ref<InvocationBudget[]>([]);
    const prices = ref<InvocationPrice[]>([]);
    const budget = ref<InvocationBudget | null>(null);
    const price = ref<InvocationPrice | null>(null);
    const page = ref(1);
    const revision = ref(0);
    const busy = ref(false);
    const loading = ref(false);
    const error = ref<unknown>(null);
    const success = ref('');
    const editing = ref(false);
    watch(() => [user.value?.admin, tab.value, page.value, revision.value], (_value, _previous, onCleanup) => {
        if (!user.value?.admin) return;
        const controller = new AbortController();
        loading.value = true;
        error.value = null;
        budgets.value = [];
        prices.value = [];
        const read = tab.value === 'budgets' ? api.invocationBudgets(page.value, controller.signal).then(data => budgets.value = data.items) : api.invocationPrices(page.value, controller.signal).then(data => prices.value = data.items);
        read.catch(failure => { if (!controller.signal.aborted) error.value = failure; }).finally(() => { if (!controller.signal.aborted) loading.value = false; });
        onCleanup(() => controller.abort());
    }, { immediate: true, flush: 'post' });
    async function save(event: SubmitEvent) {
        event.preventDefault(); const data = new FormData((event.currentTarget as HTMLFormElement));
        busy.value = true; error.value = null; success.value = '';
        try {
            const currency = String(data.get('currency')) as ModelCurrency;
            const status = Number(data.get('status'));
            if (tab.value === 'budgets') await api.saveInvocationBudget({ scope: Number(data.get('scope')) as 2 | 3, subject_id: String(data.get('subject_id')), currency, status, monthly_limit: String(data.get('amount')), reason: String(data.get('reason')), version: budget.value?.version ?? 0 });
            else await api.saveInvocationPrice(String(data.get('route_id')), { currency, status, input_per_million: String(data.get('input')), output_per_million: String(data.get('output')), reserve_per_call: String(data.get('reserve')), max_output_tokens: Number(data.get('max_output')), source: String(data.get('source')), version: price.value?.version ?? 0 });
            budget.value = null; price.value = null; editing.value = false; revision.value = revision.value + 1; success.value = '配置已保存，历史用量和未决预占不会清零。';
        } catch (failure) { error.value = failure; } finally { busy.value = false; }
    }
    const rows = computed(() => tab.value === 'budgets' ? budgets.value : prices.value);
    return () => {
        if (!user.value?.admin) return <Panel class="p-4">仅平台管理员可以配置预算与费率。</Panel>;
        return <>
        <PageHeader eyebrow="INVOCATION SETTINGS" title="预算费率" description="员工调用前须显式配置部门、个人预算及路由估算费率。不预设金额，不宣称已证明严格费用上界。" action={<RouterLink to="/model-publishing" class="ui-button ui-button--secondary">模型发布与公司预算</RouterLink>} />
        <UsageTrends scope="company" mode="cost" days={days.value} currency={currency.value} revision={revision.value} onChange={(value, unit) => { days.value = value; currency.value = unit; }} />
        <h2 class="mb-3 text-sm font-semibold">当前预算与费率配置</h2>
        <div class="mb-3 flex gap-2">{(['budgets', 'prices'] as const).map(value => <Button type="button" key={value} disabled={busy.value} variant={tab.value === value ? 'primary' : 'secondary'} onClick={() => { tab.value = value; page.value = 1; budget.value = null; price.value = null; success.value = ''; }}>{value === 'budgets' ? '部门与员工预算' : '发布版本费率'}</Button>)}</div>
        <ErrorNotice error={error.value} />{success.value && <p role="status" class="mb-3 p-3 text-sm text-brand">{success.value}</p>}
        <Panel class="mb-3"><div class="table-scroll"><table class="ui-table min-w-[850px]"><caption class="sr-only">调用配置</caption><thead><tr>{['序号', '主体 / 路由ID', '范围 / 每百万输入输出费率', '月度上限 / 单次预占', '币种', '状态', '操作'].map(title => <th key={title}>{title}</th>)}</tr></thead><tbody>
            {tab.value === 'budgets' ? budgets.value.map((item, index) => <tr key={item.id}><td>{(page.value - 1) * 20 + index + 1}</td><td>{item.subject_id}</td><td>{item.scope === 2 ? '部门' : '员工'}</td><td>{item.monthly_limit}</td><td>{item.currency}</td><td>{item.status === 1 ? '启用' : '停用'}</td><td><Button type="button" variant="ghost" disabled={busy.value} onClick={() => { budget.value = item; price.value = null; editing.value = true; }}>编辑</Button></td></tr>) : prices.value.map((item, index) => <tr key={item.id}><td>{(page.value - 1) * 20 + index + 1}</td><td>{item.route_id}</td><td>{item.input_per_million} / {item.output_per_million}</td><td>{item.reserve_per_call}</td><td>{item.currency}</td><td>{item.status === 1 ? '启用' : '停用'}</td><td><Button type="button" variant="ghost" disabled={busy.value} onClick={() => { price.value = item; budget.value = null; editing.value = true; }}>编辑</Button></td></tr>)}
            {!rows.value.length && <tr><td colspan={7} class="text-center">{loading.value ? '正在加载…' : error.value ? '读取失败，请刷新' : '暂无配置'}</td></tr>}
        </tbody></table></div><div class="table-pagination"><span>第 {page.value} 页 · 每页20条</span><div class="flex gap-2"><Button type="button" variant="secondary" disabled={busy.value || loading.value || page.value <= 1} onClick={() => page.value = page.value - 1}>上一页</Button><Button type="button" variant="secondary" disabled={busy.value || loading.value || rows.value.length < 20} onClick={() => page.value = page.value + 1}>下一页</Button><Button type="button" variant="secondary" disabled={busy.value || loading.value} onClick={() => revision.value = revision.value + 1}>刷新</Button></div></div></Panel>
        <Button class="mb-3" disabled={busy.value || loading.value} onClick={() => { budget.value = null; price.value = null; editing.value = true; }}>新增配置</Button>
        {editing.value && <Modal title={budget.value || price.value ? "编辑配置" : "新增配置"} busy={busy.value} error={error.value} onClose={() => editing.value = false}><form key={`${tab.value}-${budget.value?.id ?? price.value?.id ?? 'new'}-${revision.value}`} onSubmit={event => void save(event)}><fieldset disabled={busy.value || loading.value} class="space-y-4">
            <div class="grid gap-4 md:grid-cols-2">
                {tab.value === 'budgets' ? <><div><label for="budget-scope" class="ui-field-label">预算范围</label><select id="budget-scope" name="scope" class="ui-select" v-initialValue={budget.value?.scope ?? 3} disabled={!!budget.value}><option value="3">员工跨模型预算</option><option value="2">部门跨模型预算</option></select>{budget.value && <input type="hidden" name="scope" value={budget.value.scope} />}</div><Field label="员工或部门ID" name="subject_id" required pattern="[0-9]+" readonly={!!budget.value} defaultValue={budget.value?.subject_id} hint="填写系统中的员工ID或部门ID。" /><Field label="月度金额上限" name="amount" required pattern="[0-9]+(\.[0-9]{1,6})?" defaultValue={budget.value?.monthly_limit} /><Field label="调整原因" name="reason" required maxlength={2000} /></> : <><Field label="发布路由ID" name="route_id" required pattern="[0-9]+" readonly={!!price.value} defaultValue={price.value?.route_id} hint="从模型目录或授权详情复制路由ID，每个发布版本单独配置。" /><Field label="每百万输入Token估算成本" name="input" required pattern="[0-9]+(\.[0-9]{1,6})?" defaultValue={price.value?.input_per_million} /><Field label="每百万输出Token估算成本" name="output" required pattern="[0-9]+(\.[0-9]{1,6})?" defaultValue={price.value?.output_per_million} /><Field label="单次保守预占金额" name="reserve" required pattern="[0-9]+(\.[0-9]{1,6})?" defaultValue={price.value?.reserve_per_call} hint="需管理员确认覆盖计费风险；超出预占则保留记录等待核对。" /><Field label="最大输出Token" name="max_output" type="number" required min={1} max={8192} defaultValue={price.value?.max_output_tokens} /><Field label="费率与预占依据" name="source" required maxlength={1000} defaultValue={price.value?.source} hint="填写型号、地域、核对日期与官方价格依据；按统一保守费率估算，不等同厂商账单。" /></>}
                <div><label for="invocation-currency" class="ui-field-label">币种</label><select id="invocation-currency" name="currency" class="ui-select" v-initialValue={budget.value?.currency ?? price.value?.currency ?? 'CNY'} disabled={!!budget.value}><option value="CNY">CNY</option><option value="USD">USD</option></select>{budget.value && <input type="hidden" name="currency" value={budget.value.currency} />}</div>
                <div><label for="invocation-status" class="ui-field-label">状态</label><select id="invocation-status" name="status" class="ui-select" v-initialValue={budget.value?.status ?? price.value?.status ?? 0}><option value="0">停用</option><option value="1">启用</option></select></div>
            </div><Button type="submit" busy={busy.value}>保存配置</Button>
        </fieldset></form></Modal>}
    </>;
    };
}, { name: 'InvocationSettingsPage', inheritAttrs: false });

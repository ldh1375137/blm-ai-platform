import { defineComponent, ref, toRefs, watch } from 'vue';

import { formatMoney } from '../lib/money';
import { useAuth } from '../auth';
import { api, type InvocationBudget, type ModelCurrency } from '../lib/api';
import { Button, ErrorNotice, Field, Panel, Modal, SelectValue } from '../components/ui';

export const InvocationSettingsPage = defineComponent((props: { currency: ModelCurrency }) => {
    const { user } = toRefs(useAuth());
    const budgets = ref<InvocationBudget[]>([]);
    const budget = ref<InvocationBudget | null>(null);
    const page = ref(1);
    const revision = ref(0);
    const busy = ref(false);
    const loading = ref(false);
    const error = ref<unknown>(null);
    const success = ref('');
    const editing = ref(false);
    watch(() => [user.value?.admin, page.value, revision.value], (_value, _previous, onCleanup) => {
        if (!user.value?.admin) return;
        const controller = new AbortController();
        loading.value = true;
        error.value = null;
        budgets.value = [];
        const read = api.invocationBudgets(page.value, controller.signal).then(data => { if (!controller.signal.aborted) budgets.value = data.items; });
        read.catch(failure => { if (!controller.signal.aborted) error.value = failure; }).finally(() => { if (!controller.signal.aborted) loading.value = false; });
        onCleanup(() => controller.abort());
    }, { immediate: true, flush: 'post' });
    async function save(event: SubmitEvent) {
        event.preventDefault(); const data = new FormData((event.currentTarget as HTMLFormElement));
        busy.value = true; error.value = null; success.value = '';
        try {
            const currency = String(data.get('currency')) as ModelCurrency;
            const status = Number(data.get('status'));
            await api.saveInvocationBudget({ scope: Number(data.get('scope')) as 2 | 3, subject_id: String(data.get('subject_id')), currency, status, monthly_limit: String(data.get('amount')), reason: String(data.get('reason')), version: budget.value?.version ?? 0 });
            budget.value = null; editing.value = false; revision.value = revision.value + 1; success.value = '配置已保存，历史用量和未决预占不会清零。';
        } catch (failure) { error.value = failure; } finally { busy.value = false; }
    }
    return () => {
        if (!user.value?.admin) return <Panel class="p-4">仅平台管理员可以配置部门与员工预算。</Panel>;
        return <>
        <h2 class="mb-2 text-sm font-semibold">部门与员工预算</h2><p class="mb-3 text-xs text-muted">按币种设置部门或员工跨所有模型共用的月度上限，不是单个模型的额度。普通员工调用需同时满足公司、部门、个人及模型授权预算；超管共用公司预算。</p>
        <ErrorNotice error={error.value} />{success.value && <p role="status" class="mb-3 p-3 text-sm text-brand">{success.value}</p>}
        <Panel class="mb-3"><div class="table-scroll"><table class="ui-table min-w-[850px]"><caption class="sr-only">调用配置</caption><thead><tr>{['序号', '员工或部门名称', '范围', '月度上限', '币种', '状态', '操作'].map(title => <th key={title}>{title}</th>)}</tr></thead><tbody>
            {budgets.value.map((item, index) => <tr key={item.id}><td>{(page.value - 1) * 20 + index + 1}</td><td><span>{item.subject_name || (item.scope === 2 ? '部门不存在或已删除' : '员工不存在或已删除')}</span></td><td>{item.scope === 2 ? '部门' : '员工'}</td><td>{formatMoney(item.monthly_limit)}</td><td>{item.currency}</td><td>{item.status === 1 ? '启用' : '停用'}</td><td><Button type="button" variant="ghost" disabled={busy.value} onClick={() => { budget.value = item; editing.value = true; }}>编辑</Button></td></tr>)}
            {!budgets.value.length && <tr><td colspan={7} class="text-center">{loading.value ? '正在加载…' : error.value ? '读取失败，请刷新' : '暂无配置'}</td></tr>}
        </tbody></table></div><div class="table-pagination"><span>第 {page.value} 页 · 每页20条</span><div class="flex gap-2"><Button type="button" variant="secondary" disabled={busy.value || loading.value || page.value <= 1} onClick={() => page.value = page.value - 1}>上一页</Button><Button type="button" variant="secondary" disabled={busy.value || loading.value || budgets.value.length < 20} onClick={() => page.value = page.value + 1}>下一页</Button><Button type="button" variant="secondary" disabled={busy.value || loading.value} onClick={() => revision.value = revision.value + 1}>刷新</Button></div></div></Panel>
        <Button class="mb-3" disabled={busy.value || loading.value} onClick={() => { budget.value = null; editing.value = true; }}>新增配置</Button>
        {editing.value && <Modal title={budget.value ? "编辑配置" : "新增配置"} busy={busy.value} error={error.value} onClose={() => editing.value = false}><form key={`${budget.value?.id ?? 'new'}-${revision.value}`} onSubmit={event => void save(event)}><fieldset disabled={busy.value || loading.value} class="space-y-4">
            {budget.value && <p class="text-sm">预算对象：{budget.value.subject_name || '名称不可用'}（{budget.value.scope === 2 ? '部门' : '员工'}）</p>}<div class="grid gap-4 md:grid-cols-2">
                {<><div><label for="budget-scope" class="ui-field-label">预算范围</label><select id="budget-scope" required name="scope" class="ui-select" v-initialValue={budget.value?.scope ?? 3} disabled={!!budget.value}><SelectValue /><option value="3">员工跨模型预算</option><option value="2">部门跨模型预算</option></select>{budget.value && <input type="hidden" name="scope" value={budget.value.scope} />}</div><Field label="员工或部门ID" name="subject_id" required pattern="[0-9]+" readonly={!!budget.value} defaultValue={budget.value?.subject_id} hint="填写系统中的员工ID或部门ID。" /><Field label="月度金额上限" name="amount" required pattern="[0-9]+([.][0-9]{1,2})?" defaultValue={budget.value ? Number(budget.value.monthly_limit).toFixed(2) : undefined} /><Field label="调整原因" name="reason" maxlength={2000} /></>}
                <div><label for="invocation-currency" class="ui-field-label">币种</label><select id="invocation-currency" required name="currency" class="ui-select" v-initialValue={budget.value?.currency ?? props.currency} disabled={!!budget.value}><SelectValue /><option value={props.currency}>{props.currency}</option></select>{budget.value && <input type="hidden" name="currency" value={budget.value.currency} />}</div>
                <div><label for="invocation-status" class="ui-field-label">状态</label><select id="invocation-status" required name="status" class="ui-select" v-initialValue={budget.value?.status ?? 0}><SelectValue /><option value="0">停用</option><option value="1">启用</option></select></div>
            </div><Button type="submit" busy={busy.value}>保存配置</Button>
        </fieldset></form></Modal>}
    </>;
    };
}, { name: 'InvocationSettingsPage', inheritAttrs: false, props: ['currency'] });

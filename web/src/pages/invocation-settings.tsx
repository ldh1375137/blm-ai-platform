import { useEditorRoute } from '../components/editor-page';
import { notifySuccess } from '../components/tips';
import { AccessPagination, PAGE_SIZE } from '../components/model-access';
import { defineComponent, ref, toRefs, watch } from 'vue';

import { formatMoney } from '../lib/money';
import { useAuth } from '../auth';
import { api, can, type InvocationBudget, type ModelCurrency } from '../lib/api';
import { Button, DetailLink, ErrorNotice, Field, Panel, Modal, SelectValue } from '../components/ui';

export const InvocationSettingsPage = defineComponent((props: { currency: ModelCurrency }) => {
    const { user } = toRefs(useAuth());
    const budgets = ref<InvocationBudget[]>([]);
    const budget = ref<InvocationBudget | null>(null);
    const page = ref(1), total = ref(0);
    const revision = ref(0);
    const busy = ref(false);
    const loading = ref(false);
    const error = ref<unknown>(null);
    const editing = ref(false);
    watch(() => [can(user.value,'budget:manage'), page.value, revision.value], (_value, _previous, onCleanup) => {
        if (!can(user.value,'budget:manage')) return;
        const controller = new AbortController();
        loading.value = true;
        error.value = null;
        budgets.value = [];
        const read = api.invocationBudgets(page.value, controller.signal).then(data => { if (!controller.signal.aborted) { budgets.value = data.items; total.value = data.total; } });
        read.catch(failure => { if (!controller.signal.aborted) error.value = failure; }).finally(() => { if (!controller.signal.aborted) loading.value = false; });
        onCleanup(() => controller.abort());
    }, { immediate: true, flush: 'post' });
    const viewing = ref(false);
    const editor = useEditorRoute({
        ready: () => !loading.value,
        active: () => editing.value && (!budget.value || viewing.value),
        busy: () => busy.value,
        close() { editing.value = false; viewing.value = false; budget.value = null; },
        open(id) {
            if (id || !can(user.value,'budget:manage')) return false;
            error.value = null;
            budget.value = null;
            editing.value = true;
            return true;
        },
        detail(id) {
            const row = budgets.value.find(item => String(item.id) === id);
            if (!row || !can(user.value,'budget:manage')) return false;
            budget.value = row;
            viewing.value = true;
            editing.value = true;
            return true;
        },
    });
    async function save(event: SubmitEvent) {
        event.preventDefault(); if (busy.value || viewing.value) return;
        const data = new FormData((event.currentTarget as HTMLFormElement));
        busy.value = true; error.value = null;
        try {
            const currency = String(data.get('currency')) as ModelCurrency;
            const status = Number(data.get('status'));
            await api.saveInvocationBudget({ scope: Number(data.get('scope')) as 2 | 3 | 5, subject_id: String(data.get('subject_id')), currency, status, monthly_limit: String(data.get('amount')), reason: String(data.get('reason')), version: budget.value?.version ?? 0 });
            budget.value = null; editing.value = false; revision.value = revision.value + 1; notifySuccess('预算已保存。');
        } catch (failure) { error.value = failure; } finally { busy.value = false; }
    }
    return () => {
        if (!can(user.value,'budget:manage')) return <Panel class="p-4">仅平台管理员可以配置部门、员工与应用预算。</Panel>;
        return <>
        <h2 class="mb-2 text-sm font-semibold">部门、员工与应用预算</h2><p class="mb-3 text-xs text-muted">月度额度跨模型共用，调用需满足各级预算上限。</p>
        <ErrorNotice error={error.value} />
        <div class="page-actions mb-3 flex"><Button disabled={busy.value || loading.value} onClick={() => void editor()}>新增</Button></div>
        <Panel class="mb-3"><div class="table-scroll"><table class="ui-table min-w-[850px]"><caption class="sr-only">调用配置</caption><thead><tr>{['序号', '员工、部门或应用名称', '范围', '月度上限', '币种', '状态', '操作'].map(title => <th key={title}>{title}</th>)}</tr></thead><tbody>
            {budgets.value.map((item, index) => <tr key={item.id}><td>{(page.value - 1) * PAGE_SIZE + index + 1}</td><td><DetailLink to={editor.detailTo(item.id)}>{item.subject_name || (item.scope === 2 ? '部门不存在或已删除' : item.scope===5?'应用不存在或已删除':'员工不存在或已删除')}</DetailLink></td><td>{item.scope === 2 ? '部门' : item.scope===5?'应用':'员工'}</td><td>{formatMoney(item.monthly_limit)}</td><td>{item.currency}</td><td>{item.status === 1 ? '启用' : '停用'}</td><td><Button type="button" variant="ghost" disabled={busy.value} onClick={() => { budget.value = item; editing.value = true; }}>编辑</Button></td></tr>)}
            {!budgets.value.length && <tr><td colspan={7} class="text-center">{loading.value ? '正在加载…' : error.value ? '读取失败，请重新打开页面' : '暂无配置'}</td></tr>}
        </tbody></table></div><AccessPagination page={page.value} total={total.value} loading={busy.value || loading.value} onPage={v=>page.value=v}/></Panel>
        {editing.value && <Modal page={viewing.value || !budget.value} title={viewing.value ? '预算详情' : budget.value ? '编辑配置' : '新增预算'}
            busy={busy.value} error={error.value} onClose={() => { viewing.value = false; editing.value = false; budget.value = null; }}
            v-slots={budget.value ? {} : {footer: () => <Button type="submit" form="invocation-budget" busy={busy.value}>保存配置</Button>}}>
            <form id="invocation-budget" key={`${budget.value?.id ?? 'new'}-${revision.value}`} onSubmit={event => void save(event)}><fieldset disabled={viewing.value || busy.value || loading.value} class="space-y-4">
            {!viewing.value && budget.value && <p class="text-sm">预算对象：{budget.value.subject_name || '名称不可用'}（{budget.value.scope === 2 ? '部门' : budget.value.scope===5?'应用':'员工'}）</p>}<div class="grid gap-4 md:grid-cols-2">
                {<><div><label for="budget-scope" class="ui-field-label">预算范围</label><select id="budget-scope" required name="scope" class="ui-select" v-initialValue={budget.value?.scope ?? 3} disabled={!!budget.value}><SelectValue /><option value="3">员工跨模型预算</option><option value="2">部门跨模型预算</option><option value="5">应用跨模型预算</option></select>{budget.value && <input type="hidden" name="scope" value={budget.value.scope} />}</div>{viewing.value ? <Field label="预算对象" readonly defaultValue={budget.value?.subject_name || '名称不可用'}/> : <Field label="员工、部门或应用ID" name="subject_id" required pattern="[0-9]+" readonly={!!budget.value} defaultValue={budget.value?.subject_id} />}<Field label="月度金额上限" name="amount" required pattern="[0-9]+([.][0-9]{1,2})?" defaultValue={budget.value ? Number(budget.value.monthly_limit).toFixed(2) : undefined} />{!viewing.value && <Field label="调整原因" name="reason" maxlength={2000} />}</>}
                <div><label for="invocation-currency" class="ui-field-label">币种</label><select id="invocation-currency" required name="currency" class="ui-select" v-initialValue={budget.value?.currency ?? props.currency} disabled={!!budget.value}><SelectValue /><option value={props.currency}>{props.currency}</option></select>{budget.value && <input type="hidden" name="currency" value={budget.value.currency} />}</div>
                <div><label for="invocation-status" class="ui-field-label">状态</label><select id="invocation-status" required name="status" class="ui-select" v-initialValue={budget.value?.status ?? 0}><SelectValue /><option value="0">停用</option><option value="1">启用</option></select></div>
            </div>{budget.value && !viewing.value && <Button type="submit" busy={busy.value}>保存配置</Button>}
        </fieldset></form></Modal>}
    </>;
    };
}, { name: 'InvocationSettingsPage', inheritAttrs: false, props: ['currency'] });

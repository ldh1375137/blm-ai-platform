import { defineComponent, ref, shallowRef, watch } from 'vue';
import { Plus, RefreshCw } from '@lucide/vue';

import { RouterLink } from 'vue-router';
import { AccessPagination, endOfDay, inputDate, RouteDetails } from '../components/model-access';
import { Badge, Button, ErrorNotice, Field, PageHeader, Panel, Modal } from '../components/ui';
import { api } from '../lib/api';
import { requestKey as newRequestKey } from '../lib/request-key';
import type { ModelCurrency, ModelProduct, Paged } from '../lib/api';

export const ModelCatalogPage = defineComponent(() => {
    const page = ref(1);
    const policy = ref<import('../lib/api').BudgetCurrency | null>(null);
    const data = ref<Paged<ModelProduct> | null>(null);
    const selected = ref<ModelProduct | null>(null);
    const loading = ref(false);
    const pending = ref(false);
    const error = ref<unknown>(null);
    const success = ref('');
    const active = shallowRef<AbortController | null>(null);
    const requestKey = shallowRef('');
    const load = async () => {
        active.value?.abort();
        const controller = new AbortController(); active.value = controller;
        loading.value = true; error.value = null; data.value = null;
        try { const [result, config] = await Promise.all([api.modelCatalog(page.value, controller.signal), api.budgetCurrency(controller.signal)]); if (!controller.signal.aborted) { data.value = result; policy.value = config; } }
        catch (failure) { if (!controller.signal.aborted) error.value = failure; }
        finally { if (!controller.signal.aborted) loading.value = false; }
    };
    watch(() => [page.value], (_value, _previous, onCleanup) => {
        void load();
        onCleanup(() => active.value?.abort());
    }, { immediate: true, flush: 'post' });
    async function submit(event: SubmitEvent) {
        event.preventDefault();
        if (!selected.value?.route) return;
        const fields = new FormData((event.currentTarget as HTMLFormElement));
        pending.value = true; error.value = null; success.value = '';
        try {
            await api.applyModel({ product_id: selected.value.id, route_id: selected.value.route.id,
                requested_monthly_budget: String(fields.get('budget')), currency: String(fields.get('currency')) as ModelCurrency,
                valid_until: endOfDay(String(fields.get('until'))), reason: String(fields.get('reason')),
                estimated_usage: String(fields.get('usage')), request_key: requestKey.value });
            selected.value = null; requestKey.value = ''; success.value = '使用申请已提交，请在“我的申请”查看审批结果。';
        } catch (failure) { error.value = failure; } finally { pending.value = false; }
    }
    return () => {
        return <>
        <PageHeader eyebrow="MODEL CATALOG" title="模型目录" description="选择已发布逻辑模型，确认数据发送范围后申请使用权。"
            action={<div class="flex gap-2"><RouterLink to="/applications" class="ui-button ui-button--secondary">我的申请</RouterLink><Button variant="secondary" busy={loading.value} disabled={pending.value} onClick={() => { selected.value = null; void load(); }}><RefreshCw size={14} />刷新</Button></div>} />
        <ErrorNotice error={error.value} />{success.value && <p role="status" class="mb-3 rounded bg-brand-soft p-3 text-sm text-brand">{success.value}</p>}
        <Panel class="pt-4"><div class="table-scroll"><table class="ui-table min-w-[760px]"><caption class="sr-only">已发布逻辑模型</caption>
            <thead><tr>{['序号', '模型名称', '模型编码', '厂商 / 型号', '版本', '状态', '操作'].map(title => <th key={title} class={title === '状态' || title === '操作' ? 'table-action' : undefined}>{title}</th>)}</tr></thead>
            <tbody>{data.value?.items.map((model, index) => <tr key={model.id}><td class="table-index">{(page.value - 1) * 20 + index + 1}</td><td>{model.name}</td><td>{model.code}</td><td>{model.route ? `${model.route.provider} / ${model.route.model}` : '未发布'}</td><td>{model.route ? `v${model.route.version}` : '—'}</td><td class="table-action"><Badge tone={model.available ? 'success' : 'warning'}>{model.available ? '可申请' : '暂不可申请'}</Badge></td><td class="table-action"><Button variant="ghost" disabled={pending.value || loading.value || !model.available} onClick={() => { selected.value = model; requestKey.value = newRequestKey(); success.value = ''; }}><Plus size={13} />申请使用</Button></td></tr>)}</tbody>
        </table></div>{!data.value?.items.length && <p role="status" class="p-10 text-center text-sm text-muted">{loading.value ? '正在读取模型…' : error.value ? '模型目录读取失败，请重试' : '暂无已发布模型，请联系平台管理员发布'}</p>}
            <AccessPagination page={page.value} total={data.value?.total ?? 0} loading={loading.value || pending.value || !data.value} onPage={value => { page.value = value; selected.value = null; }} />
        </Panel>
        {selected.value?.route && <Modal title={`申请使用 · ${selected.value.name}`} busy={pending.value} error={error.value} onClose={() => selected.value = null}>
            <RouteDetails route={selected.value.route} />
            <form onSubmit={event => void submit(event)} class="mt-4"><fieldset disabled={pending.value} class="grid gap-4 md:grid-cols-2">
                <Field label="申请月度金额" name="budget" inputmode="decimal" pattern="[0-9]+([.][0-9]{1,2})?" required maxlength={25} placeholder="请输入大于0的金额" hint="按月金额上限，最多2位小数；不是预充值余额" />
                <div><label for="apply-currency" class="ui-field-label">币种</label><select id="apply-currency" name="currency" class="ui-select"><option value={policy.value?.currency}>{policy.value?.currency} · 统一预算币种</option></select></div>
                <Field label="有效期至（当日结束）" name="until" type="date" min={inputDate(new Date().toISOString())} required />
                <Field label="预计使用量" name="usage" required maxlength={1000} placeholder="例如：每天约20次文档或代码辅助" />
                <div class="md:col-span-2"><label for="apply-reason" class="ui-field-label">使用用途</label><textarea id="apply-reason" name="reason" class="ui-textarea" maxlength={2000} required placeholder="请说明工作场景及使用目的" /></div>
                <label class="flex items-start gap-2 text-xs leading-6 text-muted md:col-span-2"><input type="checkbox" required class="mt-1.5 accent-brand" />我已确认以上数据发送范围。审批通过后仍需领取个人 Key，并由管理员配置费率及四层预算，才能通过 API 调用。</label>
                <div><Button type="submit" busy={pending.value}>提交使用申请</Button></div>
            </fieldset></form>
        </Modal>}
    </>;
    };
}, { name: 'ModelCatalogPage', inheritAttrs: false });

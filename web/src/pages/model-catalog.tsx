import { computed, defineComponent, ref, shallowRef, toRefs, watch } from 'vue';
import { Plus, Search, RotateCcw } from '@lucide/vue';

import { RouterLink, useRoute } from 'vue-router';
import { useAuth } from '../auth';
import { ApplicationRecords } from './model-applications';
import { ModelPublishingPage } from './model-publishing';
import { formatMoney } from '../lib/money';
import { AccessPagination, AccessStatus, endOfDay, inputDate, RouteDetails, shanghaiTime } from '../components/model-access';
import { Badge, Button, ErrorNotice, Field, PageHeader, Panel, Modal, SelectValue } from '../components/ui';
import { api, can } from '../lib/api';
import { requestKey as newRequestKey } from '../lib/request-key';
import type { ModelCurrency, ModelProduct, Paged } from '../lib/api';

const ModelCatalogPage = defineComponent((props: { management: boolean }) => {
    const { user } = toRefs(useAuth());
    const route = useRoute();
    const records = computed(() => !user.value?.admin && route.query.view === 'access');
    const page = ref(1);
    const name = ref(''), query = ref('');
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
        try { const [result, config] = await Promise.all([api.modelCatalog(page.value, controller.signal, query.value), api.budgetCurrency(controller.signal)]); if (!controller.signal.aborted) { data.value = result; policy.value = config; } }
        catch (failure) { if (!controller.signal.aborted) error.value = failure; }
        finally { if (!controller.signal.aborted) loading.value = false; }
    };
    watch(() => [page.value, query.value, records.value], (_value, _previous, onCleanup) => {
        if (!records.value) void load();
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
            selected.value = null; requestKey.value = ''; success.value = '使用申请已提交，可在本页“申请与授权记录”查看审批结果。'; void load();
        } catch (failure) { error.value = failure; } finally { pending.value = false; }
    }
    function search(event?: SubmitEvent) {
        event?.preventDefault();
        const next = name.value.trim();
        if (query.value === next && page.value === 1) void load();
        else { query.value = next; page.value = 1; }
    }
    return () => {
        return <>
        <PageHeader eyebrow="MODEL CATALOG" title="逻辑模型" description={user.value?.admin ? '调用费用计入公司预算。' : undefined}
            action={!user.value?.admin && <>
                <RouterLink to={records.value && props.management ? '/model-catalog?view=usage' : records.value ? '/model-catalog' : '/model-catalog?view=access'} class="ui-button ui-button--secondary">{records.value ? '返回逻辑模型' : '申请与授权记录'}</RouterLink>
                {props.management && <RouterLink to="/model-catalog" class="ui-button ui-button--secondary">管理逻辑模型</RouterLink>}
            </>} />
        <ErrorNotice error={error.value} />{success.value && <p role="status" class="mb-3 rounded bg-brand-soft p-3 text-sm text-brand">{success.value}</p>}
        {records.value ? <ApplicationRecords admin={false} embedded /> : <Panel><form class="system-filter-bar" onSubmit={search}>
                <label>模型名称<input class="ui-input" placeholder="请输入（支持模糊查询）" maxlength={100} value={name.value} onInput={event => name.value = (event.target as HTMLInputElement).value} /></label>
                <div class="system-filter-actions"><Button type="submit" disabled={loading.value || pending.value}><Search size={14} />查询</Button><Button type="button" variant="secondary" disabled={loading.value || pending.value} onClick={() => { name.value = ''; search(); }}><RotateCcw size={14} />重置</Button></div>
            </form><div class="table-scroll"><table class={['ui-table', user.value?.admin ? 'min-w-[760px]' : 'min-w-[1100px]']}><caption class="sr-only">已发布逻辑模型</caption>
            <thead><tr>{['序号', '模型名称', '模型编码', '厂商 / 型号', '版本', ...(user.value?.admin ? ['使用状态'] : ['申请状态', '授权状态', '授权月度额度', '有效期至']), '操作'].map(title => <th key={title} class={title === '状态' || title === '操作' ? 'table-action' : undefined}>{title}</th>)}</tr></thead>
            <tbody>{data.value?.items.map((model, index) => <tr key={model.id}><td class="table-index">{(page.value - 1) * 20 + index + 1}</td><td>{model.name}</td><td>{model.code}</td><td>{model.route ? `${model.route.provider} / ${model.route.model}` : '未发布'}</td><td>{model.route ? `v${model.route.version}` : '—'}</td>{user.value?.admin ? <td class="table-action"><Badge tone={model.available ? 'success' : 'warning'}>{model.available ? '可直接使用' : '暂不可用'}</Badge></td> : <><td>{model.access?.application_status ? <AccessStatus status={model.access.application_status} /> : '未申请'}</td><td>{model.access?.grant_status ? <><AccessStatus status={model.access.grant_status} />{!model.access.current_version && <span class="block text-xs text-muted">历史版本授权</span>}</> : '未授权'}</td><td>{model.access?.monthly_budget ? `${formatMoney(model.access.monthly_budget)} ${model.access.currency}` : '—'}</td><td>{model.access?.valid_until ? shanghaiTime(model.access.valid_until) : '—'}</td></>}<td class="table-action">{user.value?.admin || model.access?.grant_status === 'active' && model.access.current_version ? <RouterLink to="/" class="ui-button ui-button--ghost" aria-disabled={!model.available} onClick={event => { if (!model.available) event.preventDefault(); }}>前往工作台</RouterLink> : <Button variant="ghost" disabled={pending.value || loading.value || !model.available || model.access?.application_status === 'pending'} onClick={() => { selected.value = model; requestKey.value = newRequestKey(); success.value = ''; }}><Plus size={13} />{model.access?.application_status === 'pending' ? '审批中' : '申请使用'}</Button>}</td></tr>)}</tbody>
        </table></div>{!data.value?.items.length && <p role="status" class="p-10 text-center text-sm text-muted">{loading.value ? '正在读取模型…' : error.value ? '逻辑模型读取失败，请重试' : query.value ? '没有匹配的模型' : '暂无已发布模型，请联系平台管理员发布'}</p>}
            <AccessPagination page={page.value} total={data.value?.total ?? 0} loading={loading.value || pending.value || !data.value} onPage={value => { page.value = value; selected.value = null; }} />
        </Panel>}
        {selected.value?.route && <Modal title={`申请使用 · ${selected.value.name}`} busy={pending.value} error={error.value} onClose={() => selected.value = null}>
            <RouteDetails route={selected.value.route} />
            <form onSubmit={event => void submit(event)} class="mt-4"><fieldset disabled={pending.value} class="grid gap-4 md:grid-cols-2">
                <Field label="申请月度金额" name="budget" inputmode="decimal" pattern="[0-9]+([.][0-9]{1,2})?" required maxlength={25} placeholder="请输入大于0的金额" hint="月度上限，最多2位小数" />
                <div><label for="apply-currency" class="ui-field-label">币种</label><select id="apply-currency" required name="currency" class="ui-select"><SelectValue /><option value={policy.value?.currency}>{policy.value?.currency} · 统一预算币种</option></select></div>
                <Field label="有效期至（当日结束）" name="until" type="date" min={inputDate(new Date().toISOString())} required />
                <Field label="预计使用量" name="usage" maxlength={1000} placeholder="例如：每天约20次文档或代码辅助" />
                <div class="md:col-span-2"><label for="apply-reason" class="ui-field-label">使用用途</label><textarea id="apply-reason" name="reason" class="ui-textarea" maxlength={2000} placeholder="请说明工作场景及使用目的" /></div>
                <label class="flex items-start gap-2 text-xs leading-6 text-muted md:col-span-2"><input type="checkbox" required class="mt-1.5 accent-brand" />我已确认以上数据发送范围。审批通过后可在 Chat 使用；API 调用还需领取个人 Key。实际调用仍受费率、公司、部门、个人及模型授权预算约束。</label>
                <div><Button type="submit" busy={pending.value}>提交使用申请</Button></div>
            </fieldset></form>
        </Modal>}
    </>;
    };
}, { name: 'ModelCatalogPage', inheritAttrs: false, props: ['management'] });

export const LogicalModelsPage = defineComponent(() => {
    const { user } = toRefs(useAuth());
    const route = useRoute();
    const management = computed(() => can(user.value, 'model:read')
        && (can(user.value, 'model:publish') || can(user.value, 'budget:manage')));
    return () => management.value && (user.value?.admin || !['usage', 'access'].includes(String(route.query.view)))
        ? <ModelPublishingPage /> : <ModelCatalogPage management={management.value} />;
}, { name: 'LogicalModelsPage' });

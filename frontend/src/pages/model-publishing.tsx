import { defineComponent, ref, shallowRef, toRefs, watch } from 'vue';
import { Plus, Search, RotateCcw } from '@lucide/vue';

import { useAuth } from '../auth';
import { AccessPagination } from '../components/model-access';
import { Badge, Button, ErrorNotice, Field, PageHeader, Panel, Modal, SelectValue } from '../components/ui';
import { api,can } from '../lib/api';
import type { ModelCurrency, ModelDeployment, ModelProduct, ModelPriceInput, Paged } from '../lib/api';

export const ModelPublishingPage = defineComponent(() => {
    const { user } = toRefs(useAuth());
    const page = ref(1);
    const name = ref(''), query = ref('');
    const products = ref<Paged<ModelProduct> | null>(null);
    const deployments = ref<ModelDeployment[]>([]);
    const editing = ref<ModelProduct | null>(null);
    const creating = ref(false);
    const statusTarget = ref<ModelProduct | null>(null);
    const deleteTarget = ref<ModelProduct | null>(null);
    const priceTarget = ref<ModelProduct | null>(null);
    const loading = ref(false);
    const pending = ref(false);
    const error = ref<unknown>(null);
    const success = ref('');
    const active = shallowRef<AbortController | null>(null);
    const fallbackEnabled = ref(false);
    const load = async () => {
        if (!can(user.value,'model:publish')) return;
        active.value?.abort(); const controller = new AbortController(); active.value = controller;
        loading.value = true; error.value = null; products.value = null; deployments.value = []; editing.value = null; creating.value = false; statusTarget.value = null; deleteTarget.value = null; priceTarget.value = null;
        try {
            const [models, sources] = await Promise.all([api.modelProducts(page.value, controller.signal, query.value), api.modelDeployments(controller.signal)]);
            if (!controller.signal.aborted) { products.value = models; deployments.value = sources; }
        } catch (failure) { if (!controller.signal.aborted) error.value = failure; }
        finally { if (!controller.signal.aborted) loading.value = false; }
    };
    watch(() => [page.value, query.value, can(user.value,'model:publish')], (_value, _previous, onCleanup) => {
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
            resource_id: String(fields.get('resource')), data_policy: String(fields.get('policy')), system_prompt: String(fields.get('system_prompt')), version: editing.value?.version ?? 0, price: pricingInput(fields),
            ...(fallbackEnabled.value ? { fallback: { resource_id: String(fields.get('fallback_resource')), price: pricingInput(fields, 'fallback') } } : {}) }),
        '模型及费率已一并发布，旧授权不会自动扩展到新版本。');
    }
    function pricingInput(fields: FormData, prefix = 'price') {
        return { currency: String(fields.get(`${prefix}_currency`)) as ModelCurrency,
            input_per_million: String(fields.get(`${prefix}_input`)), output_per_million: String(fields.get(`${prefix}_output`)),
            max_output_tokens: Number(fields.get(`${prefix}_max_output`)), source: String(fields.get(`${prefix}_source`)) };
    }
    function pricingFields(current?: ModelPriceInput | null, prefix = 'price') {
        return <div class="grid gap-4 md:grid-cols-2">
            <div><label for={`${prefix}-currency`} class="ui-field-label">计价币种</label><select id={`${prefix}-currency`} required name={`${prefix}_currency`} class="ui-select" v-initialValue={current?.currency ?? 'CNY'}><SelectValue /><option value="CNY">CNY</option><option value="USD">USD</option></select></div>
            <Field label="最大输出Token" name={`${prefix}_max_output`} type="number" required min={1} defaultValue={current?.max_output_tokens} />
            <Field label="每百万输入Token价格" name={`${prefix}_input`} required pattern="[0-9]+(\.[0-9]{1,6})?" defaultValue={current?.input_per_million} />
            <Field label="每百万输出Token价格" name={`${prefix}_output`} required pattern="[0-9]+(\.[0-9]{1,6})?" defaultValue={current?.output_per_million} />
            <Field label="费率依据" name={`${prefix}_source`} maxlength={1000} defaultValue={current?.source} class="md:col-span-2" hint="填写型号、价格日期与来源" />
        </div>;
    }
    async function savePrice(event: SubmitEvent) {
        event.preventDefault(); const target = priceTarget.value; if (!target?.route) return;
        const fields = new FormData(event.currentTarget as HTMLFormElement);
        await mutate(() => api.saveInvocationPrice(target.route!.id, { ...pricingInput(fields), status: 1,
            version: target.price?.version ?? 0 }), '当前版本费率已保存并启用。');
    }
    function search(event?: SubmitEvent) {
        event?.preventDefault();
        const next = name.value.trim();
        if (query.value === next && page.value === 1) void load();
        else { query.value = next; page.value = 1; }
    }
    return () => {
        if (!can(user.value,'model:publish')) return <Panel class="p-8 text-center">仅平台管理员可发布模型。</Panel>;
        return <>
        <PageHeader eyebrow="MODEL PUBLISHING" title="模型发布"
            action={<div class="flex gap-2"><Button disabled={pending.value || loading.value || !products.value} onClick={() => { creating.value = true; editing.value = null; fallbackEnabled.value = false; }}><Plus size={14} />发布逻辑模型</Button></div>} />
        <ErrorNotice error={error.value} />{success.value && <p role="status" class="mb-3 rounded bg-brand-soft p-3 text-sm text-brand">{success.value}</p>}
        <Panel><form class="system-filter-bar" onSubmit={search}>
                <label>模型名称<input class="ui-input" placeholder="请输入（支持模糊查询）" maxlength={100} value={name.value} onInput={event => name.value = (event.target as HTMLInputElement).value} /></label>
                <div class="system-filter-actions"><Button type="submit" disabled={loading.value || pending.value}><Search size={14} />查询</Button><Button type="button" variant="secondary" disabled={loading.value || pending.value} onClick={() => { name.value = ''; search(); }}><RotateCcw size={14} />重置</Button></div>
            </form><div class="table-scroll"><table class="ui-table min-w-[850px]"><caption class="sr-only">公司逻辑模型</caption><thead><tr>{['序号', '名称', '编码', '发布版本', '真实部署', '状态', '操作'].map(title => <th key={title} class={title === '状态' || title === '操作' ? 'table-action' : undefined}>{title}</th>)}</tr></thead><tbody>{products.value?.items.map((product, index) => <tr key={product.id}><td class="table-index">{(page.value - 1) * 20 + index + 1}</td><td>{product.name}</td><td>{product.code}</td><td>{product.route ? `v${product.route.version}` : '未发布'}</td><td>{product.route ? `${product.route.provider} / ${product.route.model}` : '—'}</td><td class="table-action"><Badge tone={product.available ? 'success' : 'warning'}>{product.status === 0 ? '已停用' : product.available ? '已发布' : '部署不可用'}</Badge></td><td class="table-action"><Button variant="ghost" disabled={pending.value || loading.value} onClick={() => { editing.value = product; creating.value = false; fallbackEnabled.value = !!product.route?.fallback_snapshot; }}>发布新版本</Button><Button variant="ghost" disabled={pending.value || loading.value || !product.route} onClick={() => { error.value = null; priceTarget.value = product; }}>{product.price?.status === 1 ? '配置费率' : '补配费率'}</Button><Button variant="ghost" disabled={pending.value || loading.value} onClick={() => { error.value = null; statusTarget.value = product; }}>{product.status === 1 ? '停用' : '启用'}</Button><Button variant="ghost" disabled={pending.value || loading.value} onClick={() => { error.value = null; deleteTarget.value = product; }}>删除</Button></td></tr>)}</tbody></table></div>
            {!products.value?.items.length && <p role="status" class="p-10 text-center text-sm text-muted">{loading.value ? '正在读取逻辑模型…' : error.value ? '读取失败，请重新打开页面' : query.value ? '没有匹配的模型' : '暂无已发布逻辑模型，请选择已登记型号发布'}</p>}
            <AccessPagination page={page.value} total={products.value?.total ?? 0} loading={pending.value || loading.value || !products.value} onPage={(value => { page.value = value; })} />
        </Panel>
        {(creating.value || editing.value) && <Modal title={editing.value ? `发布新版本 · ${editing.value.name}` : "发布逻辑模型"} busy={pending.value} error={error.value} onClose={() => { editing.value = null; creating.value = false; }}>
            <form onSubmit={event => void publish(event)}><fieldset disabled={pending.value || loading.value || !deployments.value.length} class="grid gap-4 md:grid-cols-2">
                <Field label="逻辑模型编码" name="code" required pattern="[a-z][a-z0-9\-]{2,63}" minlength={3} maxlength={64} readonly={!!editing.value} defaultValue={editing.value?.code} placeholder="例如：general-chat" hint="3～64位小写字母、数字或连字符；发布后保持稳定" />
                <Field label="显示名称" name="name" required maxlength={100} defaultValue={editing.value?.name} />
                <div class="md:col-span-2"><label for="publish-resource" class="ui-field-label">真实主部署</label><select id="publish-resource" name="resource" required class="ui-select" v-initialValue={editing.value?.route?.resource_id ?? ''}><SelectValue /><option value="" disabled>请选择当前启用的登记型号</option>{deployments.value.map(item => <option key={item.id} value={item.id}>{item.provider} / {item.model} · {item.name}</option>)}</select></div>
                <div class="md:col-span-2 space-y-4">
                    <label class="flex items-center gap-2"><input type="checkbox" checked={fallbackEnabled.value} onChange={event => fallbackEnabled.value = (event.target as HTMLInputElement).checked} />批准一个备用部署</label>
                    {fallbackEnabled.value && <>
                        <div><label for="fallback-resource" class="ui-field-label">备用部署</label><select id="fallback-resource" name="fallback_resource" required class="ui-select" v-initialValue={editing.value?.route?.fallback_snapshot?.resource_id ?? ''}><SelectValue /><option value="" disabled>请选择与主部署不同的登记型号</option>{deployments.value.map(item => <option key={item.id} value={item.id}>{item.provider} / {item.model} · {item.name}</option>)}</select></div>
                        {pricingFields(editing.value?.route?.fallback_snapshot?.price, 'fallback')}
                        <p class="text-sm text-muted">请在数据发送范围中列明主备厂商。输出前故障时最多切换一次，主请求费用未确认时保留预占。</p>
                    </>}
                </div>
                <div class="md:col-span-2"><label for="publish-policy" class="ui-field-label">数据发送范围说明</label><textarea id="publish-policy" class="ui-textarea" name="policy" maxlength={2000} v-initialValue={editing.value?.route?.data_policy} placeholder="说明允许发送的数据等级及禁止发送的信息，供员工申请时确认" /></div>
                <div class="md:col-span-2"><label for="publish-system-prompt" class="ui-field-label">系统提示词</label><textarea id="publish-system-prompt" class="ui-textarea" name="system_prompt" maxlength={4000} v-initialValue={editing.value?.route?.system_prompt ?? ''} placeholder="可选，设置助手身份、回答风格与业务边界" /><p class="mt-1 text-xs leading-6 text-muted">最多4000字，计入输入用量。请勿填写密钥或密码。</p></div>
                <div class="md:col-span-2"><h3 class="mb-3 text-sm font-medium">模型费率</h3>{pricingFields(editing.value?.price)}</div>
                <p class="text-xs leading-6 text-muted md:col-span-2">发布会创建新版本并保存费率；旧授权仍绑定原版本，旧申请需撤回重提。</p>
                <div><Button type="submit" busy={pending.value}>确认发布新版本</Button></div>
            </fieldset></form>{!deployments.value.length && <p class="mt-3 text-sm text-muted">暂无可发布资源，请先在模型资源中登记并启用厂商与型号。</p>}
        </Modal>}
        {priceTarget.value && <Modal title={`模型费率 · ${priceTarget.value.name} · v${priceTarget.value.route?.version}`} busy={pending.value} error={error.value} onClose={() => priceTarget.value = null}>
            <form onSubmit={event => void savePrice(event)}><fieldset disabled={pending.value} class="space-y-4">{pricingFields(priceTarget.value.price)}<Button type="submit" busy={pending.value}>保存并启用费率</Button></fieldset></form>
        </Modal>}
        {statusTarget.value && <Modal title="确认模型状态变更" busy={pending.value} error={error.value} onClose={() => statusTarget.value = null}><p class="mb-4 text-sm">确认{statusTarget.value.status === 1 ? '停用' : '启用'}逻辑模型“{statusTarget.value.name}”？</p><Button busy={pending.value} onClick={() => { const target = statusTarget.value; if (target) void mutate(() => api.modelProductStatus(target.id, target.status === 1 ? 0 : 1, target.version), '逻辑模型状态已更新。'); }}>确认变更</Button></Modal>}
        {deleteTarget.value && <Modal title="删除逻辑模型" busy={pending.value} error={error.value} onClose={() => deleteTarget.value = null}>
            <p class="mb-3 text-sm">确认删除“{deleteTarget.value.name}”（{deleteTarget.value.code}）？</p>
            <p class="mb-4 text-sm text-muted">删除后无法恢复或新申请、调用，编码不可复用。历史用量保留，进行中的调用继续结算。</p>
            <Button busy={pending.value} onClick={() => { const target = deleteTarget.value; if (target) void mutate(() => api.deleteModelProduct(target.id, target.version), '逻辑模型已删除，历史记录已保留。'); }}>确认删除</Button>
        </Modal>}
    </>;
    };
}, { name: 'ModelPublishingPage', inheritAttrs: false });

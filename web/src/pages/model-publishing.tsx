import { useEditorRoute } from '../components/editor-page';
import { notifySuccess } from '../components/tips';
import { dictionaryLabel } from '../lib/dictionaries';
import { computed, defineComponent, ref, shallowRef, toRefs, useId, watch } from 'vue';
import { Plus, Search, RotateCcw } from '@lucide/vue';
import { RouterLink } from 'vue-router';

import { useAuth } from '../auth';
import { PAGE_SIZE, AccessPagination } from '../components/model-access';
import { Badge, Button, DetailLink, ErrorNotice, Field, PageHeader, Panel, Modal, SelectValue } from '../components/ui';
import { api,can } from '../lib/api';
import type { ModelCurrency, ModelDeployment, ModelProduct, ModelPriceInput, Paged } from '../lib/api';

export const ModelPublishingPage = defineComponent(() => {
    const { user } = toRefs(useAuth());
    const canPublish = computed(() => can(user.value, 'model:publish'));
    const canPrice = computed(() => can(user.value, 'budget:manage'));
    const page = ref(1);
    const name = ref(''), query = ref('');
    const products = ref<Paged<ModelProduct> | null>(null);
    const deployments = ref<ModelDeployment[]>([]);
    const editing = ref<ModelProduct | null>(null);
    const details = shallowRef<ModelProduct | null>(null);
    const record = computed(() => details.value ?? editing.value);
    function deploymentName(id: string, provider: string, model: string) {
        return deployments.value.find(item => item.id === id)?.name || [provider, model].filter(Boolean).join(' / ') || '未配置';
    }
    const creating = ref(false);
    const priceOnly = ref(false);
    const formId = useId();
    const statusTarget = ref<ModelProduct | null>(null);
    const deleteTarget = ref<ModelProduct | null>(null);
    const loading = ref(false);
    const pending = ref(false);
    const error = ref<unknown>(null);
    const active = shallowRef<AbortController | null>(null);
    const fallbackEnabled = ref(false);
    const load = async () => {
        if (!can(user.value, 'model:read') || !(canPublish.value || canPrice.value)) return;
        active.value?.abort(); const controller = new AbortController(); active.value = controller;
        loading.value = true; error.value = null; products.value = null; deployments.value = []; editing.value = null; creating.value = false; statusTarget.value = null; deleteTarget.value = null;
        try {
            const [models, sources] = await Promise.all([api.modelProducts(page.value, controller.signal, query.value),
                canPublish.value ? api.modelDeployments(controller.signal) : Promise.resolve([])]);
            if (!controller.signal.aborted) { products.value = models; deployments.value = sources; }
        } catch (failure) { if (!controller.signal.aborted) error.value = failure; }
        finally { if (!controller.signal.aborted) loading.value = false; }
    };
    watch(() => [page.value, query.value, can(user.value, 'model:read'), canPublish.value, canPrice.value], (_value, _previous, onCleanup) => {
        void load();
        onCleanup(() => active.value?.abort());
    }, { immediate: true, flush: 'post' });
    async function mutate(work: () => Promise<unknown>, message: string) {
        pending.value = true; error.value = null;
        try { await work(); notifySuccess(message); await load(); }
        catch (failure) { error.value = failure; } finally { pending.value = false; }
    }
    async function publish(event: SubmitEvent) {
        event.preventDefault();
        if (!canPublish.value) return;
        const fields = new FormData((event.currentTarget as HTMLFormElement));
        await mutate(() => api.publishModel({ code: String(fields.get('code')), name: String(fields.get('name')),
            resource_id: String(fields.get('resource')), data_policy: String(fields.get('policy')), system_prompt: String(fields.get('system_prompt')), version: editing.value?.version ?? 0, price: pricingInput(fields),
            ...(fallbackEnabled.value ? { fallback: { resource_id: String(fields.get('fallback_resource')), price: pricingInput(fields, 'fallback') } } : {}) }),
        '模型及费率已一并发布，已授权角色可使用新版本。');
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
        event.preventDefault(); const target = editing.value; if (!canPrice.value || !target?.route) return;
        const fields = new FormData(event.currentTarget as HTMLFormElement);
        await mutate(() => api.saveInvocationPrice(target.route!.id, { ...pricingInput(fields), status: 1,
            version: target.price?.version ?? 0 }), '当前版本费率已保存并启用。');
    }
    function openEditor(product?: ModelProduct) {
        error.value = null;
        editing.value = product ?? null;
        creating.value = !product;
        priceOnly.value = !!product && !canPublish.value;
        fallbackEnabled.value = !!product?.route?.fallback_snapshot;
    }
    function closeEditor() {
        editing.value = null;
        creating.value = false;
        error.value = null;
    }
    function search(event?: SubmitEvent) {
        event?.preventDefault();
        const next = name.value.trim();
        if (query.value === next && page.value === 1) void load();
        else { query.value = next; page.value = 1; }
    }
    const editPage = useEditorRoute({
        ready: () => !loading.value,
        active: () => creating.value || !!editing.value || !!details.value,
        busy: () => pending.value, close() { details.value = null; closeEditor(); },
        detail(id) {
            details.value = products.value?.items.find(item => item.id === id) ?? null;
            priceOnly.value = false;
            fallbackEnabled.value = !!details.value?.route?.fallback_snapshot;
            return !!details.value;
        },
        open(id) {
            const product = products.value?.items.find(item => String(item.id) === id);
            if (!products.value || (id && !product) || !(canPublish.value || canPrice.value && product?.route)) return false;
            openEditor(product);
            return true;
        },
    });

    return () => {
        return <>
        <PageHeader eyebrow="LOGICAL MODELS" title="逻辑模型"
            action={(canPublish.value || !user.value?.admin) && <>
                {canPublish.value && <Button disabled={pending.value || loading.value || !products.value} onClick={() => editPage()}><Plus size={14} />新增</Button>}
                {!user.value?.admin && <RouterLink to="/model-catalog?view=usage" class="ui-button ui-button--secondary">可用模型</RouterLink>}
            </>} />
        <ErrorNotice error={error.value} />
        <Panel><form class="system-filter-bar" onSubmit={search}>
                <label>模型名称<input class="ui-input" placeholder="请输入（支持模糊查询）" maxlength={100} value={name.value} onInput={event => name.value = (event.target as HTMLInputElement).value} /></label>
                <div class="system-filter-actions"><Button type="submit" disabled={loading.value || pending.value}><Search size={14} />查询</Button><Button type="button" variant="secondary" disabled={loading.value || pending.value} onClick={() => { name.value = ''; search(); }}><RotateCcw size={14} />重置</Button></div>
            </form><div class="table-scroll"><table class="ui-table min-w-[850px]"><caption class="sr-only">公司逻辑模型</caption>
                <thead><tr>{['序号', '名称', '编码', '发布版本', '真实部署', '状态', '操作'].map(title => <th key={title} class={title === '状态' || title === '操作' ? 'table-action' : undefined}>{title}</th>)}</tr></thead>
                <tbody>{products.value?.items.map((product, index) => <tr key={product.id}>
                    <td class="table-index">{(page.value - 1) * PAGE_SIZE + index + 1}</td>
                    <td><DetailLink to={editPage.detailTo(product.id)}>{product.name}</DetailLink></td><td>{product.code}</td>
                    <td>{product.route ? `v${product.route.version}` : '未发布'}</td>
                    <td>{product.route ? `${product.route.provider} / ${product.route.model}` : '—'}</td>
                    <td class="table-action"><Badge tone={product.available ? 'success' : 'warning'}>{dictionaryLabel('model_release', product.status === 0 ? 'disabled' : product.available ? 'published' : 'unavailable')}</Badge></td>
                    <td class="table-action">
                        {(canPublish.value || canPrice.value && !!product.route) && <Button variant="ghost"
                            disabled={pending.value || loading.value} onClick={() => editPage(product.id)}>编辑</Button>}
                        {canPublish.value && <>
                            <Button variant="ghost" disabled={pending.value || loading.value} onClick={() => { error.value = null; statusTarget.value = product; }}>{product.status === 1 ? '停用' : '启用'}</Button>
                            <Button variant="ghost" disabled={pending.value || loading.value} onClick={() => { error.value = null; deleteTarget.value = product; }}>删除</Button>
                        </>}
                    </td>
                </tr>)}</tbody>
            </table></div>
            {!products.value?.items.length && <p role="status" class="p-10 text-center text-sm text-muted">{loading.value ? '正在读取逻辑模型…' : error.value ? '读取失败，请重新打开页面' : query.value ? '没有匹配的模型' : '暂无已发布逻辑模型，请选择已配置的型号发布'}</p>}
            <AccessPagination page={page.value} total={products.value?.total ?? 0} loading={pending.value || loading.value || !products.value} onPage={(value => { page.value = value; })} />
        </Panel>
        {(details.value || canPublish.value && creating.value || editing.value && (canPublish.value || canPrice.value && editing.value.route)) && <Modal page
            title={details.value ? `逻辑模型详情 · ${details.value.name}` : editing.value ? `编辑逻辑模型 · ${editing.value.name}` : '新增逻辑模型'} busy={pending.value} error={error.value}
            hideHeaderClose onClose={() => { details.value = null; closeEditor(); }} v-slots={details.value ? {} : { footer: () => <>
                <Button type="submit" form={formId} busy={pending.value} disabled={loading.value || (!priceOnly.value && !deployments.value.length)}>{priceOnly.value ? '保存' : '保存并发布'}</Button>
            </> }}>
            {!details.value && record.value?.route && canPublish.value && canPrice.value && <label class="mb-4 block text-sm">
                <span class="ui-field-label">编辑范围</span>
                <select class="ui-select" value={priceOnly.value ? 'price' : 'publish'} disabled={pending.value}
                    onChange={event => { priceOnly.value = (event.currentTarget as HTMLSelectElement).value === 'price'; error.value = null; }}>
                    <SelectValue /><option value="publish">模型配置与发布</option><option value="price">当前版本费率</option>
                </select>
            </label>}
            <form id={formId} onSubmit={event => details.value ? event.preventDefault() : void (priceOnly.value ? savePrice(event) : publish(event))}>
            <fieldset disabled={!!details.value || pending.value || loading.value || (!priceOnly.value && !deployments.value.length)} class="grid gap-4 md:grid-cols-2">
            <fieldset v-show={!priceOnly.value} disabled={priceOnly.value} class="contents">
                <Field label="逻辑模型编码" name="code" required pattern="[a-z][a-z0-9\-]{2,63}" minlength={3} maxlength={64} readonly={!!record.value} defaultValue={record.value?.code} placeholder="例如：general-chat" hint="3～64位小写字母、数字或连字符；发布后保持稳定" />
                <Field label="显示名称" name="name" required maxlength={100} defaultValue={record.value?.name} />
                <div class="md:col-span-2"><label for="publish-resource" class="ui-field-label">真实主部署</label>{details.value ? <input id="publish-resource" class="ui-input" readonly value={details.value.route ? deploymentName(details.value.route.resource_id, details.value.route.provider, details.value.route.model) : '未配置'} /> : <select id="publish-resource" name="resource" required class="ui-select" v-initialValue={record.value?.route?.resource_id ?? ''}><SelectValue /><option value="" disabled>请选择当前启用的型号</option>{deployments.value.map(item => <option key={item.id} value={item.id}>{item.provider} / {item.model} · {item.name}</option>)}</select>}</div>
                <div class="md:col-span-2 space-y-4">
                    <label class="flex items-center gap-2"><input type="checkbox" checked={fallbackEnabled.value} onChange={event => fallbackEnabled.value = (event.target as HTMLInputElement).checked} />批准一个备用部署</label>
                    {fallbackEnabled.value && <>
                        <div><label for="fallback-resource" class="ui-field-label">备用部署</label>{details.value ? <input id="fallback-resource" class="ui-input" readonly value={deploymentName(details.value.route!.fallback_snapshot!.resource_id, details.value.route!.fallback_snapshot!.provider_code, details.value.route!.fallback_snapshot!.model_code)} /> : <select id="fallback-resource" name="fallback_resource" required class="ui-select" v-initialValue={record.value?.route?.fallback_snapshot?.resource_id ?? ''}><SelectValue /><option value="" disabled>请选择与主部署不同的已配置型号</option>{deployments.value.map(item => <option key={item.id} value={item.id}>{item.provider} / {item.model} · {item.name}</option>)}</select>}</div>
                        {pricingFields(record.value?.route?.fallback_snapshot?.price, 'fallback')}
                        <p class="text-sm text-muted">请在数据发送范围中列明主备厂商。输出前故障时最多切换一次，主请求费用未确认时保留预占。</p>
                    </>}
                </div>
                <div class="md:col-span-2"><label for="publish-policy" class="ui-field-label">数据发送范围说明</label><textarea id="publish-policy" class="ui-textarea" name="policy" maxlength={2000} v-initialValue={record.value?.route?.data_policy} placeholder="说明允许发送的数据等级及禁止发送的信息，供员工使用前确认" /></div>
                <div class="md:col-span-2"><label for="publish-system-prompt" class="ui-field-label">系统提示词</label><textarea id="publish-system-prompt" class="ui-textarea" name="system_prompt" maxlength={4000} v-initialValue={record.value?.route?.system_prompt ?? ''} placeholder="可选，设置助手身份、回答风格与业务边界" /><p class="mt-1 text-xs leading-6 text-muted">最多4000字，计入输入用量。请勿填写密钥或密码。</p></div>
                <p class="text-xs leading-6 text-muted md:col-span-2">发布会创建新版本并保存费率；角色授权跟随逻辑模型。</p>
            </fieldset>
            <div class="md:col-span-2"><h3 class="mb-3 text-sm font-medium">{priceOnly.value ? `当前版本费率 · v${record.value?.route?.version}` : '模型费率'}</h3>{details.value && !details.value.price ? <p>暂无费率</p> : pricingFields(record.value?.price)}</div>
            {priceOnly.value && <p class="text-xs leading-6 text-muted md:col-span-2">保存后启用当前版本费率。</p>}
            {details.value && <>
                <Field label="模型状态" defaultValue={dictionaryLabel('model_release', details.value.status === 0 ? 'disabled' : details.value.available ? 'published' : 'unavailable')} />
                {details.value.price && <Field label="费率状态" defaultValue={details.value.price.status === 1 ? '启用' : '停用'} />}
                {details.value.route && <>
                    <Field label="发布版本" defaultValue={'v' + details.value.route.version} />
                    <Field label="发送地址" defaultValue={details.value.route.destination} />
                    <Field label="降级范围" defaultValue={details.value.route.fallback} />
                </>}
            </>}
            </fieldset></form>{!details.value && !priceOnly.value && !deployments.value.length && <p class="mt-3 text-sm text-muted">暂无可发布资源，请先在模型接入中新增并启用厂商与型号。</p>}
        </Modal>}
        {canPublish.value && statusTarget.value && <Modal title="确认模型状态变更" busy={pending.value} error={error.value} onClose={() => statusTarget.value = null}><p class="mb-4 text-sm">确认{statusTarget.value.status === 1 ? '停用' : '启用'}逻辑模型“{statusTarget.value.name}”？</p><Button busy={pending.value} onClick={() => { const target = statusTarget.value; if (target) void mutate(() => api.modelProductStatus(target.id, target.status === 1 ? 0 : 1, target.version), '逻辑模型状态已更新。'); }}>确认变更</Button></Modal>}
        {canPublish.value && deleteTarget.value && <Modal title="删除逻辑模型" busy={pending.value} error={error.value} onClose={() => deleteTarget.value = null}>
            <p class="mb-3 text-sm">确认删除“{deleteTarget.value.name}”（{deleteTarget.value.code}）？</p>
            <p class="mb-4 text-sm text-muted">删除后无法恢复或继续调用，编码不可复用。历史用量保留，进行中的调用继续结算。</p>
            <Button busy={pending.value} onClick={() => { const target = deleteTarget.value; if (target) void mutate(() => api.deleteModelProduct(target.id, target.version), '逻辑模型已删除，历史记录已保留。'); }}>确认删除</Button>
        </Modal>}
    </>;
    };
}, { name: 'ModelPublishingPage', inheritAttrs: false });

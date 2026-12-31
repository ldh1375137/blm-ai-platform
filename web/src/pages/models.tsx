import { AccessPagination, useLocalPagination } from '../components/model-access';
import { useEditorRoute } from '../components/editor-page';
import { notifySuccess, notifyError } from '../components/tips';
import { dictionaryLabel, dictionaryOptions } from '../lib/dictionaries';
import { computed, defineComponent, ref, shallowRef, toRefs, useId, watch } from 'vue';
import { Plus } from '@lucide/vue';

import { RouterLink } from 'vue-router';
import { Redirect } from '../components/redirect';
import { useAuth } from '../auth';
import { Badge, Button, DetailLink, ErrorNotice, Field, FilterActions, PageHeader, Panel, PasswordField, Modal, SelectValue } from '../components/ui';
import { api,can } from '../lib/api';
import type { ProviderOverview } from '../lib/api';

function ProviderFields({ overview, viewing }: { overview: ProviderOverview; viewing?: boolean }) {
    return <>
        <Field label="厂商名称" name="name" required maxlength={100} defaultValue={overview.name} />
        <Field label="官方基础地址" name="base_url" type="url" required maxlength={300} defaultValue={overview.base_url} hint="仅接受官方白名单地址；千问地址须与Key地域、业务空间一致" />
        <div><label for="provider-status" class="ui-field-label">厂商状态</label><select id="provider-status" required name="status" v-initialValue={overview.enabled ? '1' : '0'} class="ui-select"><SelectValue />{dictionaryOptions('common_status').map(item => <option key={item.value} value={item.value}>{item.label}</option>)}</select></div>
        <Field label="生成超时（秒）" name="timeout" type="number" required min={5} max={120} defaultValue={overview.timeout_seconds} />
        {viewing ? <Field label="API Key" defaultValue={overview.configured ? '已配置' : '未配置'} /> : <PasswordField label="更新 API Key（可选）" name="api_key" maxlength={4096} autocomplete="new-password"
            hint={overview.configured ? '已配置，留空保留当前 Key' : '当前未配置 Key'} />}
        {viewing && <Field label="连接状态" defaultValue={dictionaryLabel('model_connection', overview.status)} />}
    </>;
}

async function saveProviderChanges(initial: ProviderOverview, data: FormData, form: HTMLFormElement) {
    const newKey = String(data.get('api_key') ?? '');
    const config = {
        name: String(data.get('name')).trim(), base_url: String(data.get('base_url')),
        status: Number(data.get('status')), timeout_seconds: Number(data.get('timeout')),
        version: initial.version, ...(newKey ? { api_key: newKey } : {}),
    };
    if (!newKey && config.name === initial.name && config.base_url === initial.base_url
        && config.status === Number(initial.enabled) && config.timeout_seconds === initial.timeout_seconds) return;
    const updated = await api.saveProvider(initial.provider, config);
    const keyField = form.elements.namedItem('api_key');
    if (keyField instanceof HTMLInputElement) keyField.value = '';
    return updated;
}

const ProviderSettings = defineComponent((props: {
    viewing?: boolean; overview: ProviderOverview; busy: boolean; error: unknown; onClose: () => void;
    persist: (work: (recordSaved: (overview: ProviderOverview) => void) => Promise<void>) => Promise<boolean>;
}) => {
    const draft = shallowRef(props.overview);
    const formId = useId();
    async function save(event: SubmitEvent) {
        event.preventDefault();
        const initial = draft.value;
        if (props.viewing || props.busy) return;
        const form = event.currentTarget as HTMLFormElement;
        const data = new FormData(form);
        const complete = await props.persist(async recordSaved => {
            let baseline = initial;
            const updatedProvider = await saveProviderChanges(initial, data, form);
            if (updatedProvider) {
                baseline = { ...updatedProvider, models: baseline.models };
                draft.value = baseline;
                recordSaved(updatedProvider);
            }
            for (const model of initial.models) {
                const status = data.has(`enabled-${model.id}`) ? 1 : 0;
                const limit = Number(data.get(`limit-${model.id}`));
                const context = Number(data.get(`context-${model.id}`)) || undefined;
                if (status === model.status && limit === (model.max_output_tokens ?? 2048)
                    && (context === undefined || context === model.context_window)) continue;
                const updated = await api.saveModel(initial.provider, model.id, {
                    status, debug_max_tokens: limit, version: model.version, context_window: context,
                });
                // 模型保存会递增厂商版本，未保存模型继续使用进入编辑页时的版本
                baseline = { ...baseline, version: baseline.version + 1,
                    models: baseline.models.map(item => item.id === model.id ? updated.models.find(saved => saved.id === model.id) ?? item : item) };
                draft.value = baseline;
                recordSaved(updated);
            }
        });
        if (complete) props.onClose();
    }
    return () => {
        const current = draft.value;
        return <Modal page title={props.viewing ? '模型详情' : '编辑模型'} busy={props.busy} error={props.error} hideHeaderClose onClose={props.onClose} v-slots={props.viewing ? {} : { footer: () => <>
            <Button type="submit" form={formId} busy={props.busy}>保存</Button>
        </> }}>

        <p class="mt-3 text-sm text-muted">厂商配置适用于该厂商下所有模型，API Key 不回显。
            <a class="ml-2 text-brand" target="_blank" rel="noreferrer" href={current.provider === 'qwen'
                ? 'https://help.aliyun.com/zh/model-studio/compatibility-of-openai-with-dashscope' : 'https://api-docs.deepseek.com/'}>官方文档</a>
        </p>
        <form id={formId} onSubmit={event => void save(event)} class="mt-5"><fieldset disabled={props.viewing || props.busy}>
        <div class="grid gap-4 md:grid-cols-2"><ProviderFields viewing={props.viewing} overview={current} /></div>
        <div class="mt-4 flex flex-wrap items-baseline gap-x-3 gap-y-1 border-t border-line pt-4">
            <h3 class="text-sm font-semibold">模型能力配置</h3>
            <p class="text-sm text-muted">上下文窗口按厂商官方资料填写</p>
        </div>
        <div class="mt-3 space-y-3">{current.models.map(model => <fieldset key={model.id} class="grid items-end gap-4 rounded border border-line p-4 md:grid-cols-3">
            <Field label="模型标识" name="model_code" readonly defaultValue={model.id} />
            <Field label="模型名称" readonly defaultValue={model.name ?? '未配置'} />
            <label class="flex min-h-8 min-w-0 items-center gap-3 text-sm"><input type="checkbox" name={`enabled-${model.id}`} v-initialChecked={model.status === 1} class="accent-brand" aria-label={`启用 ${model.name || model.id}`} /><span>启用模型</span></label>
            <Field label="模型输出上限（Token）" name={`limit-${model.id}`} type="number" required min={1} defaultValue={model.max_output_tokens ?? (props.viewing ? undefined : 2048)} />
            <Field label="上下文窗口（Token）" name={`context-${model.id}`} type="number" min={1} max={2097152} defaultValue={model.context_window ?? undefined} />
        </fieldset>)}</div>
        </fieldset></form>
    </Modal>;
    };
}, { name: 'ProviderSettings', inheritAttrs: false, props: ['viewing', 'overview', 'busy', 'persist', 'error', 'onClose'] });

const providerCodes = ['deepseek', 'qwen'] as const;

export const ModelsPage = defineComponent(() => {
    const { user } = toRefs(useAuth());
    const canRead = computed(() => can(user.value, 'model:read'));
    const canEdit = computed(() => can(user.value, 'model:edit'));
    const overviews = ref<Partial<Record<ProviderOverview['provider'], ProviderOverview>>>({});
    const loading = ref(false);
    const loadErrors = ref<unknown[]>([]);
    const pending = ref(false);
    const error = ref<unknown>(null);
    const query = ref('');
    const editing = shallowRef<ProviderOverview | null>(null);
    const details = shallowRef<{ provider: ProviderOverview; model: ProviderOverview['models'][number] } | null>(null);
    const creating = ref(false);
    const createProvider = shallowRef<ProviderOverview>();
    const createFormId = useId();
    const providers = computed(() => providerCodes.flatMap(code => overviews.value[code] ?? []));
    const rows = computed(() => providers.value.flatMap(provider => provider.models
        .filter(model => [provider.name, provider.provider, model.name, model.id]
            .some(value => value?.toLowerCase().includes(query.value)))
        .map(model => ({ provider, model }))));

    const { page, offset, visible } = useLocalPagination(rows);
    watch(canRead, async (allowed, _previous, onCleanup) => {
        if (!allowed) return;
        const controller = new AbortController();
        onCleanup(() => controller.abort());
        loading.value = true;
        loadErrors.value = [];
        overviews.value = {};
        const results = await Promise.allSettled(providerCodes.map(code => api[code](controller.signal)));
        if (controller.signal.aborted) return;
        for (const result of results) {
            if (result.status === 'fulfilled') overviews.value[result.value.provider] = result.value;
            else loadErrors.value.push(result.reason);
        }
        loading.value = false;
    }, { immediate: true });

    function openDialog(provider?: ProviderOverview, model?: ProviderOverview['models'][number]) {
        error.value = null;
        if (provider && model) editing.value = { ...provider, models: [model] };
        else {
            createProvider.value = providers.value[0];
            creating.value = true;
        }
    }

    async function persist(work: (recordSaved: (info: ProviderOverview) => void) => Promise<void>) {
        pending.value = true;
        error.value = null;
        let partial = false;
        try {
            await work(info => {
                overviews.value[info.provider] = info;
                partial = true;
            });
            notifySuccess(partial ? '配置已保存。' : '没有待保存的修改。');
            return true;
        } catch (failure) {
            if (partial) notifyError('部分配置已保存，剩余修改仍在编辑页中。');
            error.value = failure;
            return false;
        } finally {
            pending.value = false;
        }
    }

    const editPage = useEditorRoute({
        ready: () => !loading.value,
        active: () => creating.value || !!editing.value || !!details.value,
        busy: () => pending.value,
        close() { details.value = null; editing.value = null; creating.value = false; error.value = null; },
        detail(id) {
            const provider = providers.value.find(row => id.startsWith(row.provider + '/'));
            const model = provider?.models.find(row => provider.provider + '/' + row.id === id);
            if (!canRead.value || !provider || !model) return false;
            details.value = { provider, model };
            return true;
        },
        open(id) {
            if (!canRead.value || !canEdit.value || !providers.value.length) return false;
            if (!id) openDialog();
            else {
                const provider = providers.value.find(row => id.startsWith(row.provider + '/'));
                const model = provider?.models.find(row => provider.provider + '/' + row.id === id);
                if (!provider || !model) return false;
                openDialog(provider, model);
            }
            return true;
        },
    });

    async function create(event: SubmitEvent) {
        event.preventDefault();
        if (pending.value) return;
        const form = event.currentTarget as HTMLFormElement;
        const data = new FormData(form);
        const provider = createProvider.value;
        if (!provider) return;
        const modelCode = String(data.get('model_code')).trim();
        if (overviews.value[provider.provider]?.models.some(model => model.id.toLowerCase() === modelCode.toLowerCase())) {
            error.value = '该厂商已存在此模型标识';
            return;
        }
        const status = data.has('model_enabled') ? 1 : 0;
        const contextWindow = Number(data.get('context_window'));
        const complete = await persist(async recordSaved => {
            const updated = await saveProviderChanges(provider, data, form);
            if (updated) {
                createProvider.value = updated;
                recordSaved(updated);
            }
            recordSaved(await api.createProviderModel(provider.provider, {
                model_code: modelCode,
                name: String(data.get('model_name')).trim(), status,
                debug_max_tokens: Number(data.get('limit')),
                ...(contextWindow ? { context_window: contextWindow } : {}),
            }));
        });
        if (complete) {
            notifySuccess('模型已新增。');
            creating.value = false;
        }
    }

    return () => {
        if (!canRead.value) return <Redirect to="/model-catalog" />;
        return <>
        <PageHeader eyebrow="MODEL CONNECTION" title="模型接入" action={canEdit.value
            ? <Button disabled={loading.value || !providers.value.length || pending.value} onClick={() => editPage()}><Plus size={14} aria-hidden="true" />新增</Button> : undefined} />
        {loadErrors.value.map((failure, index) => <ErrorNotice key={index} error={failure} />)}

        <Panel>
            <form class="system-filter-bar" onSubmit={event => {
                event.preventDefault();
                page.value = 1;
                query.value = String(new FormData(event.currentTarget as HTMLFormElement).get('keyword') ?? '').trim().toLowerCase();
            }} onReset={() => { page.value = 1; query.value = ''; }}>
                <label>关键词<input class="ui-input" name="keyword" type="search" placeholder="模型名称、标识或厂商" /></label>
                <FilterActions disabled={loading.value} />
            </form>
            <div class="flex flex-wrap items-center justify-between gap-2 px-4 py-3">
                <h2 class="text-sm font-semibold">已配置模型资源</h2>
                <p class="text-sm text-muted">发布后可在 <RouterLink to="/" class="text-brand">工作台</RouterLink> 的 Chat 中验证</p>
            </div>
            <div class="table-scroll"><table class="ui-table min-w-[920px]" aria-busy={loading.value}>
                <caption class="sr-only">已配置模型资源</caption>
                <thead><tr>
                    <th scope="col" class="table-index">序号</th><th scope="col">模型名称</th><th scope="col">模型标识</th>
                    <th scope="col">厂商</th><th scope="col">连接状态</th>
                    <th scope="col">上下文窗口（Token）</th><th scope="col">输出上限（Token）</th>
                    <th scope="col" class="table-action">状态</th>
                    {canEdit.value && <th scope="col" class="table-action">操作</th>}
                </tr></thead>
                <tbody>
                    {visible.value.map(({ provider, model }, index) => <tr key={`${provider.provider}:${model.id}`}>
                        <td class="table-index">{offset.value + index + 1}</td><td><DetailLink to={editPage.detailTo(provider.provider + '/' + model.id)}>{model.name || model.id}</DetailLink></td>
                        <td class="font-mono">{model.id}</td><td>{provider.name}</td>
                        <td><Badge tone={provider.status === 'connected' ? 'success' : 'neutral'}>{dictionaryLabel('model_connection', provider.status)}</Badge></td>
                        <td class="tabular-nums">{model.context_window?.toLocaleString() ?? '未配置'}</td>
                        <td class="tabular-nums">{model.max_output_tokens?.toLocaleString() ?? '未配置'}</td>
                        <td class="table-action"><Badge tone={model.status === 1 ? 'success' : 'neutral'}>{dictionaryLabel('common_status', model.status)}</Badge></td>
                        {canEdit.value && <td class="table-action"><Button variant="ghost" disabled={pending.value}
                            onClick={() => editPage(provider.provider + '/' + model.id)}>编辑</Button></td>}
                    </tr>)}
                    {!rows.value.length && <tr><td colspan={canEdit.value ? 9 : 8} class="text-center text-muted">
                        {loading.value ? '正在读取模型配置…' : query.value ? '未找到匹配的模型' : '暂无已配置模型'}
                    </td></tr>}
                </tbody>
            </table></div>
            <AccessPagination page={page.value} total={rows.value.length} loading={loading.value} onPage={v => page.value = v}/>
        </Panel>
        {details.value && <ProviderSettings viewing overview={{...details.value.provider, models:[details.value.model]}}
            busy={false} error={null} persist={persist} onClose={() => { details.value = null; }} />}
        {canEdit.value && editing.value && <ProviderSettings overview={editing.value} busy={pending.value} error={error.value}
            persist={persist} onClose={() => { editing.value = null; }} />}
        {canEdit.value && creating.value && <Modal page title="新增模型" busy={pending.value} error={error.value} hideHeaderClose
            onClose={() => { creating.value = false; }} v-slots={{ footer: () => <>
                <Button type="submit" form={createFormId} busy={pending.value}>保存</Button>
            </> }}>
            <form id={createFormId} onSubmit={event => void create(event)}>
                <fieldset disabled={pending.value}>
                    <h3 class="mb-3 text-sm font-semibold">厂商配置</h3>
                    <p class="mb-3 text-sm text-muted">厂商配置适用于该厂商下所有模型，API Key 不回显。</p>
                    <div class="grid gap-4 md:grid-cols-2">
                    <div><label class="ui-field-label" for="new-model-provider">模型厂商</label>
                        <select id="new-model-provider" class="ui-select" name="provider" required value={createProvider.value?.provider}
                            onChange={event => { createProvider.value = providers.value.find(item => item.provider === (event.currentTarget as HTMLSelectElement).value); }}>
                            <SelectValue />{providers.value.map(provider => <option key={provider.provider} value={provider.provider}>{provider.name}</option>)}
                        </select>
                    </div>
                    {createProvider.value && <ProviderFields key={createProvider.value.provider} overview={createProvider.value} />}
                    </div>
                    <h3 class="my-4 border-t border-line pt-4 text-sm font-semibold">模型能力配置</h3>
                    <div class="grid gap-4 md:grid-cols-2">
                    <Field label="模型标识" name="model_code" required maxlength={128} pattern="[A-Za-z0-9][A-Za-z0-9_.:\-]*" />
                    <Field label="模型名称" name="model_name" required maxlength={300} />
                    <Field label="模型输出上限（Token）" name="limit" type="number" min={1} max={2147483647} required />
                    <Field label="上下文窗口（Token）" name="context_window" type="number" min={1} max={2097152} />
                    <label class="flex items-center gap-2 text-sm"><input type="checkbox" name="model_enabled" class="accent-brand" />启用模型</label>
                    </div>
                </fieldset>
            </form>
        </Modal>}
        </>;
    };
}, { name: 'ModelsPage', inheritAttrs: false });

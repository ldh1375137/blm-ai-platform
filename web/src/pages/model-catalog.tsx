import { computed, defineComponent, ref, shallowRef, toRefs, watch } from 'vue';
import { Search, RotateCcw } from '@lucide/vue';

import { RouterLink, useRoute } from 'vue-router';
import { useAuth } from '../auth';
import { ModelPublishingPage } from './model-publishing';
import { PAGE_SIZE, AccessPagination } from '../components/model-access';
import { Badge, Button, ErrorNotice, PageHeader, Panel } from '../components/ui';
import { api, can, type ModelProduct, type Paged } from '../lib/api';

const ModelCatalogPage = defineComponent((props: { management: boolean }) => {
    const page = ref(1);
    const name = ref(''), query = ref('');
    const data = ref<Paged<ModelProduct> | null>(null);
    const loading = ref(false);
    const error = ref<unknown>(null);
    const active = shallowRef<AbortController | null>(null);
    const load = async () => {
        active.value?.abort();
        const controller = new AbortController(); active.value = controller;
        loading.value = true; error.value = null; data.value = null;
        try {
            const result = await api.modelCatalog(page.value, controller.signal, query.value);
            if (!controller.signal.aborted) data.value = result;
        }
        catch (failure) { if (!controller.signal.aborted) error.value = failure; }
        finally { if (!controller.signal.aborted) loading.value = false; }
    };
    watch(() => [page.value, query.value], (_value, _previous, onCleanup) => {
        void load();
        onCleanup(() => active.value?.abort());
    }, { immediate: true, flush: 'post' });
    function search(event?: SubmitEvent) {
        event?.preventDefault();
        const next = name.value.trim();
        if (query.value === next && page.value === 1) void load();
        else { query.value = next; page.value = 1; }
    }
    return () => {
        return <>
        <PageHeader eyebrow="MODEL CATALOG" title="逻辑模型"
            action={props.management && <RouterLink to="/model-catalog" class="ui-button ui-button--secondary">管理逻辑模型</RouterLink>} />
        <ErrorNotice error={error.value}/>
        <Panel><form class="system-filter-bar" onSubmit={search}>
                <label>模型名称<input class="ui-input" placeholder="请输入（支持模糊查询）" maxlength={100} value={name.value} onInput={event => name.value = (event.target as HTMLInputElement).value} /></label>
                <div class="system-filter-actions"><Button type="submit" disabled={loading.value}><Search size={14} />查询</Button><Button type="button" variant="secondary" disabled={loading.value} onClick={() => { name.value = ''; search(); }}><RotateCcw size={14} />重置</Button></div>
            </form><div class="table-scroll"><table class="ui-table">
            <thead><tr>{['序号','模型名称','模型编码','厂商 / 型号','版本','使用状态','操作'].map(title=><th key={title}>{title}</th>)}</tr></thead>
            <tbody>{data.value?.items.map((model,index)=><tr key={model.id}>
                <td>{(page.value-1)*PAGE_SIZE+index+1}</td><td>{model.name}</td><td>{model.code}</td>
                <td>{model.route ? model.route.provider+' / '+model.route.model : '—'}</td><td>{model.route?.version}</td>
                <td><Badge tone={model.available?'success':'warning'}>{model.available?'可直接使用':'暂不可用'}</Badge></td>
                <td>{model.available && <RouterLink to="/" class="text-brand">前往工作台</RouterLink>}</td>
            </tr>)}</tbody>
        </table></div>{!data.value?.items.length && <p role="status" class="p-10 text-center text-sm text-muted">{loading.value ? '正在读取模型…' : error.value ? '逻辑模型读取失败，请重试' : query.value ? '没有匹配的模型' : '暂无已授权的可用模型'}</p>}
            <AccessPagination page={page.value} total={data.value?.total ?? 0} loading={loading.value || !data.value} onPage={value => { page.value = value; }} />
        </Panel></>;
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

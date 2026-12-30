import { dictionaryLabel, dictionaryOptions, clearDictionaries } from '../lib/dictionaries';
import { computed, defineComponent, reactive, ref, toRefs, watch } from 'vue';
import { Activity, ArrowLeftRight, BookOpen, Boxes, Building2, ChartNoAxesCombined, ClipboardList, KeyRound, LayoutDashboard, Menu, Minus, Pencil, Plus, RotateCcw, Search, Settings2, ShieldCheck, Users, Plug } from '@lucide/vue';

import type { VNodeChild } from 'vue';
import { useAuth } from '../auth';
import { Badge, Button, DetailLink, ErrorNotice, Field, Modal, PageHeader, Panel, SelectValue } from '../components/ui';
import { systemRead, systemSave,can } from '../lib/api';
import type { DictionaryItem, DictionaryType, SystemCatalog, SystemMenu, SystemRole } from '../lib/api';

function useConfiguration<T>(path: () => string, allowed: () => boolean) {
    const data = ref<T[]>([]);
    const loading = ref(false);
    const error = ref<unknown>(null);
    const revision = ref(0);
    const reload = () => { revision.value += 1; };
    watch(() => [path(), allowed(), revision.value], (_value, _previous, onCleanup) => {
        if (!allowed()) return;
        const controller = new AbortController(); loading.value = true; error.value = null;
        systemRead<T[]>(path(), controller.signal).then(value => { if (!controller.signal.aborted) data.value = value; })
            .catch(failure => { if (!controller.signal.aborted) error.value = failure; })
            .finally(() => { if (!controller.signal.aborted) loading.value = false; });
        onCleanup(() => controller.abort());
    }, { immediate: true });
    return reactive({ data, loading, error, reload });
}

const ConfigTable = defineComponent((props: { columns: string[]; empty: boolean; loading: boolean }, { slots }) => {

    return () => {
        return <Panel><div class="table-scroll"><table class="ui-table min-w-[760px]"><thead><tr>{props.columns.map(name => <th key={name}>{name}</th>)}</tr></thead><tbody>{(slots.default?.())}{props.empty && <tr><td colspan={props.columns.length} class="text-center">{props.loading ? '正在加载…' : '暂无数据'}</td></tr>}</tbody></table></div></Panel>;
    };
}, { name: 'ConfigTable', inheritAttrs: false, props: ['columns', 'empty', 'loading'] });

const Status = defineComponent((props: { value: number }) => {

    return () => {
        return <Badge tone={props.value === 1 ? 'success' : 'neutral'}>{dictionaryLabel('common_status', props.value)}</Badge>;
    };
}, { name: 'Status', inheritAttrs: false, props: ['value'] });

const StatusField = defineComponent((props: { value?: number; disabled?: boolean }) => {

    return () => {
        return <label class="block"><span class="ui-field-label">状态</span><select required name="status" v-initialValue={(props.value ?? 1)} disabled={(props.disabled ?? false)} class="ui-select"><SelectValue />{dictionaryOptions('common_status').map(item => <option key={item.value} value={item.value}>{item.label}</option>)}</select>{(props.disabled ?? false) && <input type="hidden" name="status" value={(props.value ?? 1)} />}</label>;
    };
}, { name: 'StatusField', inheritAttrs: false, props: ['value', 'disabled'] });

export const RolesPage = defineComponent(() => {
    const { user, forgetSession } = toRefs(useAuth());
    const allowed = computed(() => can(user.value,'system:role:manage'));
    const list = useConfiguration<SystemRole>(() => 'roles', () => allowed.value);
    const menus = ref<SystemMenu[]>([]);
    const catalog = ref<SystemCatalog | null>(null);
    const editing = ref<{ item?: SystemRole; detail?: boolean } | null>(null);
    const busy = ref(false);
    const error = ref<unknown>(null);
    const filters = reactive({ name: '', code: '', status: '' });
    const query = ref({ ...filters });
    const filteredRoles = computed(() => list.data.filter(item =>
        item.name.toLowerCase().includes(query.value.name.trim().toLowerCase())
        && item.code.toLowerCase().includes(query.value.code.trim().toLowerCase())
        && (query.value.status === '' || item.status === Number(query.value.status))));
    watch(() => [allowed.value], (_value, _previous, onCleanup) => {
        if (!allowed.value) return;
        const controller = new AbortController();
        Promise.all([systemRead<SystemMenu[]>('menus', controller.signal), systemRead<SystemCatalog>('catalog', controller.signal)])
            .then(([items, options]) => { if (!controller.signal.aborted) { menus.value = items; catalog.value = options; } })
            .catch(failure => { if (!controller.signal.aborted) error.value = failure; });
        onCleanup(() => controller.abort());
    }, { immediate: true, flush: 'post' });
    async function save(event: SubmitEvent) {
        event.preventDefault(); if (!editing.value) return;
        const values = new FormData((event.currentTarget as HTMLFormElement)); busy.value = true; error.value = null;
        const item = editing.value?.item;
        try {
            await systemSave('roles', { name: String(values.get('name')), code: String(values.get('code')),
                status: Number(values.get('status')), remark: String(values.get('remark')), version: item?.version ?? 0,
                permissions: item?.id === 4 ? item.permissions : values.getAll('permissions').map(String),
                menu_ids: values.getAll('menu_ids').map(String) }, item?.id);
            editing.value = null; list.reload(); window.dispatchEvent(new Event('blm:navigation-changed'));
            if (item && user.value?.role_ids.includes(item.id)) forgetSession.value();
        } catch (failure) { error.value = failure; } finally { busy.value = false; }
    }
    return () => {
        if (!allowed.value) return <Panel class="p-4">没有角色管理权限。</Panel>;
        return <>
        <PageHeader eyebrow="SYSTEM" title="角色管理"
            action={<Button disabled={!catalog.value || list.loading} onClick={() => { error.value = null; editing.value = {}; }}><Plus size={14} />新增</Button>} />
        <ErrorNotice error={list.error || (!editing.value && error.value)} />
        <Panel class="system-management mb-3">
            <form class="system-filter-bar" style={{ borderBottom: '0' }} onSubmit={event => { event.preventDefault(); query.value = { ...filters }; }}>
                <label>角色名称<input class="ui-input" placeholder="请输入角色名称" maxlength={100} value={filters.name} onInput={event => filters.name = (event.target as HTMLInputElement).value} /></label>
                <label>角色编码<input class="ui-input" placeholder="请输入角色编码" maxlength={64} value={filters.code} onInput={event => filters.code = (event.target as HTMLInputElement).value} /></label>
                <label>状态<select class="ui-select" value={filters.status} onChange={event => filters.status = (event.target as HTMLSelectElement).value}><SelectValue /><option value="">全部</option>{dictionaryOptions('common_status').map(item => <option key={item.value} value={item.value}>{item.label}</option>)}</select></label>
                <div class="system-filter-actions"><Button type="submit" disabled={list.loading}><Search size={14} />查询</Button>
                    <Button type="button" variant="secondary" onClick={() => { Object.assign(filters, { name: '', code: '', status: '' }); query.value = { ...filters }; }}><RotateCcw size={14} />重置</Button></div>
            </form>
        </Panel>
        <ConfigTable columns={['序号', '角色名称', '角色编码', '类型', '权限数', '状态', '操作']} empty={!filteredRoles.value.length} loading={list.loading}>{filteredRoles.value.map((item, index) => <tr key={item.id}><td>{index + 1}</td><td><DetailLink disabled={!catalog.value} onClick={() => { error.value = null; editing.value = { item, detail: true }; }}>{item.name}</DetailLink></td><td>{item.code}</td><td>{item.builtin ? '内置角色' : '自定义角色'}</td><td>{item.permissions.length}</td><td><Status value={item.status} /></td><td><Button variant="ghost" disabled={!catalog.value} onClick={() => { error.value = null; editing.value = { item }; }}>编辑</Button></td></tr>)}</ConfigTable>
        {editing.value && catalog.value && <Modal title={editing.value.detail ? '角色详情' : editing.value?.item ? '编辑角色' : '新增'} busy={busy.value} error={error.value} onClose={() => editing.value = null}><form onSubmit={event => void save(event)}><fieldset disabled={busy.value || editing.value.detail} class="space-y-4">
            <div class="grid gap-4 md:grid-cols-2"><Field label="角色名称" name="name" required maxlength={100} defaultValue={editing.value?.item?.name} /><Field label="角色编码" name="code" required pattern="[a-z][a-z0-9_]*" minlength={3} maxlength={64} readonly={!!editing.value?.item} defaultValue={editing.value?.item?.code} /><StatusField value={editing.value?.item?.status} disabled={editing.value?.item?.builtin} /><Field label="说明" name="remark" maxlength={1000} defaultValue={editing.value?.item?.remark} /></div>
            <fieldset class="rounded border border-line p-4"><legend class="text-sm font-medium">操作权限</legend><p class="mb-3 text-sm text-muted">新增能力请在权限中心提交“角色能力变更”申请；此处只允许回收已有能力。</p><div class="grid gap-3 md:grid-cols-2">{catalog.value.permissions.map(permission => <label key={permission.code} class="flex gap-2 text-sm"><input type="checkbox" name="permissions" value={permission.code} v-initialChecked={editing.value?.item?.permissions.includes(permission.code)} disabled={editing.value?.item?.id === 4 || !editing.value?.item?.permissions.includes(permission.code)} />{permission.name}{permission.admin_only && <span class="text-muted">（平台管理员）</span>}</label>)}</div></fieldset>
            <fieldset class="rounded border border-line p-4"><legend class="text-sm font-medium">页面菜单</legend><p class="mb-3 text-xs text-muted">目录自动显示，首页保留。管理员可见全部启用菜单。</p><div class="grid gap-3 md:grid-cols-2">{menus.value.filter(menu => menu.kind === 2).map(menu => <label key={menu.id} class="flex gap-2 text-sm"><input type="checkbox" name="menu_ids" value={menu.id} v-initialChecked={menu.path === '/' || editing.value?.item?.menu_ids.includes(menu.id)} />{menus.value.find(parent => parent.id === menu.parent_id)?.name} / {menu.name}</label>)}</div></fieldset>
            <p class="text-xs text-muted">修改后关联用户需重新登录；内置角色不可停用，编码不可修改。</p>
            {!editing.value.detail && <Button type="submit" busy={busy.value}>保存角色</Button>}
        </fieldset></form></Modal>}
    </>;
    };
}, { name: 'RolesPage', inheritAttrs: false });

export const MenusPage = defineComponent(() => {
    const { user } = toRefs(useAuth());
    const allowed = computed(() => can(user.value,'system:menu:manage'));
    const list = useConfiguration<SystemMenu>(() => 'menus', () => allowed.value);
    const catalog = ref<SystemCatalog | null>(null);
    const editing = ref<{ item?: SystemMenu; detail?: boolean } | null>(null);
    const kind = ref<1 | 2>(2);
    const busy = ref(false);
    const error = ref<unknown>(null);
    const filters = reactive({ name: '', status: '' });
    const query = ref({ ...filters });
    const expandedIds = ref<string[]>([]);
    const newParent = ref('0');
    const menuIcons = { dashboard: LayoutDashboard, boxes: Boxes, users: Users, building: Building2,
        shield: ShieldCheck, menu: Menu, book: BookOpen, audit: ClipboardList, activity: Activity,
        chart: ChartNoAxesCombined, settings: Settings2, key: KeyRound, clipboard: ClipboardList, plug: Plug };
    const matchingIds = computed(() => {
        const ids = new Set<string>();
        for (const item of list.data) {
            if (!item.name.toLowerCase().includes(query.value.name.trim().toLowerCase())
                || (query.value.status !== '' && item.status !== Number(query.value.status))) continue;
            ids.add(item.id);
            let parent = list.data.find(menu => menu.id === item.parent_id);
            while (parent && !ids.has(parent.id)) {
                ids.add(parent.id);
                parent = list.data.find(menu => menu.id === parent!.parent_id);
            }
        }
        return ids;
    });
    const filtering = computed(() => !!(query.value.name.trim() || query.value.status));
    watch(() => [allowed.value], (_value, _previous, onCleanup) => {
        if (!allowed.value) return;
        const controller = new AbortController();
        systemRead<SystemCatalog>('catalog', controller.signal).then(value => { if (!controller.signal.aborted) catalog.value = value; }).catch(failure => { if (!controller.signal.aborted) error.value = failure; });
        onCleanup(() => controller.abort());
    }, { immediate: true, flush: 'post' });
    function open(item?: SystemMenu, detail = false, parent = '0') { error.value = null; kind.value = item?.kind ?? 2; newParent.value = parent; editing.value = { item, detail }; }
    async function save(event: SubmitEvent) {
        event.preventDefault(); if (!editing.value) return;
        const values = new FormData((event.currentTarget as HTMLFormElement)); busy.value = true; error.value = null;
        try {
            await systemSave('menus', { name: String(values.get('name')), parent_id: String(values.get('parent_id')), kind: kind.value,
                path: kind.value === 1 ? '' : String(values.get('path')), icon: String(values.get('icon')),
                sort_order: Number(values.get('sort_order')), visible: Number(values.get('visible')),
                status: Number(values.get('status')), version: editing.value?.item?.version ?? 0 }, editing.value?.item?.id);
            editing.value = null; list.reload(); window.dispatchEvent(new Event('blm:navigation-changed'));
        } catch (failure) { error.value = failure; } finally { busy.value = false; }
    }
    function rows(parent = '0', depth = 0): VNodeChild {
        return list.data.filter(item => item.parent_id === parent && matchingIds.value.has(item.id)).flatMap(item => {
            const hasChildren = list.data.some(child => child.parent_id === item.id);
            const expanded = filtering.value || expandedIds.value.includes(item.id);
            const Icon = menuIcons[item.icon as keyof typeof menuIcons] ?? Menu;
            return [<tr key={item.id}>
                <td><div class="system-tree-name" style={{ paddingLeft: `${depth * 22}px` }}>
                    {hasChildren ? <button class="system-tree-toggle" aria-label={`${expanded ? '折叠' : '展开'}${item.name}`} aria-expanded={expanded}
                        disabled={filtering.value} onClick={() => { expandedIds.value = expanded ? expandedIds.value.filter(id => id !== item.id) : [...expandedIds.value, item.id]; }}>
                        {expanded ? <Minus size={12} /> : <Plus size={12} />}</button> : <span class="system-tree-spacer" />}<DetailLink disabled={!catalog.value} onClick={() => open(item, true)}>{item.name}</DetailLink></div></td>
                <td><Icon size={16} aria-label={item.icon} /></td>
                <td>{item.kind === 1 ? '目录' : '页面'}</td><td>{item.path || '—'}</td><td>{item.sort_order}</td>
                <td>{item.visible === 1 ? '显示' : '隐藏'}</td><td><Status value={item.status} /></td>
                <td class="table-action">{item.kind === 1 && <Button variant="ghost" disabled={!catalog.value} onClick={() => open(undefined, false, item.id)}>新增</Button>}
                    <Button variant="ghost" disabled={!catalog.value} onClick={() => open(item)}>修改</Button></td>
            </tr>, expanded ? rows(item.id, depth + 1) : null];
        });
    }
    return () => {
        if (!allowed.value) return <Panel class="p-4">没有菜单管理权限。</Panel>;
        return <>
        <PageHeader eyebrow="SYSTEM" title="菜单管理" action={<>
            <Button disabled={!catalog.value} onClick={() => open()}><Plus size={14} />新增</Button>
            <Button variant="secondary" class="system-expand-button" disabled={filtering.value} onClick={() => {
                expandedIds.value = expandedIds.value.length ? [] : list.data.filter(item => item.kind === 1).map(item => item.id);
            }}><ArrowLeftRight size={14} />展开/折叠</Button>
        </>} />
        <ErrorNotice error={list.error || (!editing.value && error.value)} />
        <Panel class="system-management">
            <form class="system-filter-bar" onSubmit={event => { event.preventDefault(); query.value = { ...filters }; }}>
                <label>菜单名称<input class="ui-input" placeholder="请输入（支持模糊查询）" value={filters.name} onInput={event => filters.name = (event.target as HTMLInputElement).value} /></label>
                <label>状态<select class="ui-select" value={filters.status} onChange={event => filters.status = (event.target as HTMLSelectElement).value}><SelectValue /><option value="">全部</option>{dictionaryOptions('common_status').map(item => <option key={item.value} value={item.value}>{item.label}</option>)}</select></label>
                <div class="system-filter-actions"><Button type="submit"><Search size={14} />查询</Button>
                    <Button type="button" variant="secondary" onClick={() => { Object.assign(filters, { name: '', status: '' }); query.value = { ...filters }; }}><RotateCcw size={14} />重置</Button></div>
            </form>
            <ConfigTable columns={['菜单名称', '图标', '类型', '路由', '顺序', '显示', '状态', '操作']} empty={!matchingIds.value.size} loading={list.loading}>{rows()}</ConfigTable>
            <div class="system-table-footer">共 {list.data.length} 条菜单{filtering.value && ` · 筛选后含上级目录 ${matchingIds.value.size} 条`}</div>
        </Panel>
        {editing.value && catalog.value && <Modal title={editing.value.detail ? '菜单详情' : editing.value?.item ? '编辑菜单' : '新增'} busy={busy.value} error={error.value} onClose={() => editing.value = null}><form onSubmit={event => void save(event)}><fieldset disabled={busy.value || editing.value.detail} class="grid gap-4 md:grid-cols-2">
            <Field label="菜单名称" name="name" required maxlength={100} defaultValue={editing.value?.item?.name} />
            <label><span class="ui-field-label">上级目录</span><select required class="ui-select" name="parent_id" v-initialValue={editing.value?.item?.parent_id ?? newParent.value}><SelectValue /><option value="0">根目录</option>{list.data.filter(item => item.kind === 1 && item.id !== editing.value?.item?.id).map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label>
            <label><span class="ui-field-label">菜单类型</span><select required class="ui-select" value={kind.value} onChange={event => kind.value = Number((event.target as HTMLSelectElement).value) as 1 | 2}><SelectValue /><option value="1">目录</option><option value="2">页面</option></select></label>
            {kind.value === 2 && <label><span class="ui-field-label">页面路由</span><select class="ui-select" name="path" required v-initialValue={editing.value?.item?.path ?? ''}><SelectValue /><option value="" disabled>请选择已实现页面</option>{Object.keys(catalog.value.routes).map(path => <option key={path} value={path}>{path}</option>)}</select></label>}
            <label><span class="ui-field-label">图标</span><select required class="ui-select" name="icon" v-initialValue={editing.value?.item?.icon ?? 'menu'}><SelectValue />{catalog.value.icons.map(icon => <option key={icon} value={icon}>{icon}</option>)}</select></label><Field label="显示顺序" name="sort_order" type="number" min={0} max={100000} required defaultValue={editing.value?.item?.sort_order ?? 0} />
            <label><span class="ui-field-label">可见性</span><select required class="ui-select" name="visible" v-initialValue={editing.value?.item?.visible ?? 1}><SelectValue /><option value="1">显示</option><option value="0">隐藏</option></select></label><StatusField value={editing.value?.item?.status} />
            <p class="text-xs text-muted md:col-span-2">隐藏或停用目录会隐藏其子菜单；新增页面需分配菜单权限。</p>{!editing.value.detail && <div><Button type="submit" busy={busy.value}>保存菜单</Button></div>}
        </fieldset></form></Modal>}
    </>;
    };
}, { name: 'MenusPage', inheritAttrs: false });

export const DictionariesPage = defineComponent(() => {
    const { user } = toRefs(useAuth());
    const allowed = computed(() => can(user.value,'system:dict:manage'));
    const list = useConfiguration<DictionaryType>(() => 'dictionary-types', () => allowed.value);
    const editing = ref<{ item?: DictionaryType } | null>(null);
    const selected = ref<DictionaryType | null>(null);
    const typeSearch = ref('');
    const types = computed(() => list.data.filter(item => `${item.name} ${item.code}`.toLowerCase().includes(typeSearch.value.trim().toLowerCase())));
    const busy = ref(false);
    const error = ref<unknown>(null);
    watch(() => list.data, items => {
        selected.value = items.find(item => item.id === selected.value?.id) ?? items[0] ?? null;
    });
    async function save(event: SubmitEvent) {
        event.preventDefault(); if (!editing.value) return;
        const values = new FormData((event.currentTarget as HTMLFormElement)); busy.value = true; error.value = null;
        try { await systemSave('dictionary-types', { name: String(values.get('name')), code: String(values.get('code')), status: Number(values.get('status')), remark: String(values.get('remark')), version: editing.value?.item?.version ?? 0 }, editing.value?.item?.id); clearDictionaries(); editing.value = null; list.reload(); }
        catch (failure) { error.value = failure; } finally { busy.value = false; }
    }
    return () => {
        if (!allowed.value) return <Panel class="p-4">没有字典管理权限。</Panel>;
        return <>
        <h1 class="sr-only">字典管理</h1>
        <ErrorNotice error={list.error || (!editing.value && error.value)} />
        <div class="system-dictionary-layout">
            <Panel class="system-dictionary-sidebar">
                <div class="system-type-heading">
                    <div class="system-type-search"><input class="ui-input" aria-label="搜索字典类型" placeholder="搜索" value={typeSearch.value} onInput={event => typeSearch.value = (event.target as HTMLInputElement).value} /><Search size={16} aria-hidden="true" /></div>
                    <Button onClick={() => { error.value = null; editing.value = {}; }}><Plus size={14} />新增</Button>
                </div>
                <div class="system-type-list" aria-label="字典类型">{types.value.map(item =>
                    <div key={item.id} class="system-type-entry">
                        <button type="button" class={['system-type-row', selected.value?.id === item.id && 'is-selected']}
                            aria-pressed={selected.value?.id === item.id} onClick={() => selected.value = item}>
                            <span title={item.name}>{item.name}{item.status === 0 && <span class="system-type-disabled">（停用）</span>}</span>
                            <span title={item.code}>{item.code}</span>
                        </button>
                        <button type="button" class="system-type-edit" title="修改" aria-label={`修改${item.name}`}
                            onClick={() => { selected.value = item; error.value = null; editing.value = { item }; }}>
                            <Pencil size={14} aria-hidden="true" />
                        </button>
                    </div>)}
                    {!types.value.length && <p class="system-list-empty">{list.loading ? '正在加载…' : typeSearch.value ? '没有匹配的字典类型' : '暂无字典类型，请点击新增'}</p>}</div>
            </Panel>
            {selected.value ? <DictionaryItems key={selected.value.id} type={selected.value} /> : <Panel class="system-dictionary-content"><p class="system-list-empty">{list.loading ? '正在加载…' : list.error ? '字典类型加载失败，请重新打开页面' : '选择或新增字典类型后查看数据'}</p></Panel>}
        </div>
        {editing.value && <Modal title={editing.value?.item ? '编辑字典' : '新增'} busy={busy.value} error={error.value} onClose={() => editing.value = null}
            v-slots={{ footer: () => <>
                <Button type="submit" form="dictionary-type-form" busy={busy.value}>保存</Button>
                <Button type="button" variant="secondary" disabled={busy.value} onClick={() => editing.value = null}>关闭</Button>
            </> }}>
            <form id="dictionary-type-form" onSubmit={event => void save(event)}><fieldset disabled={busy.value} class="grid gap-4 md:grid-cols-2"><Field label="字典名称" name="name" required maxlength={100} defaultValue={editing.value?.item?.name} /><Field label="字典编码" name="code" required minlength={3} maxlength={64} pattern="[a-z][a-z0-9_]*" readonly={!!editing.value?.item} defaultValue={editing.value?.item?.code} /><StatusField value={editing.value?.item?.status} /><Field label="说明" name="remark" maxlength={1000} defaultValue={editing.value?.item?.remark} /></fieldset></form></Modal>}
    </>;
    };
}, { name: 'DictionariesPage', inheritAttrs: false });

const DictionaryItems = defineComponent((props: { type: DictionaryType }) => {
    const list = useConfiguration<DictionaryItem>(() => `dictionary-types/${props.type.id}/items`, () => true);
    const editing = ref<{ item?: DictionaryItem; detail?: boolean } | null>(null);
    const busy = ref(false);
    const error = ref<unknown>(null);
    const label = ref('');
    const query = ref('');
    const items = computed(() => list.data.filter(item => item.label.toLowerCase().includes(query.value.trim().toLowerCase())));
    async function save(event: SubmitEvent) {
        event.preventDefault(); if (!editing.value) return;
        const values = new FormData((event.currentTarget as HTMLFormElement)); busy.value = true; error.value = null;
        try { await systemSave(`dictionary-types/${props.type.id}/items`, { label: String(values.get('label')), value: Number(values.get('value')), sort_order: Number(values.get('sort_order')), status: Number(values.get('status')), remark: String(values.get('remark')), version: editing.value?.item?.version ?? 0 }, editing.value?.item?.id); clearDictionaries(); editing.value = null; list.reload(); }
        catch (failure) { error.value = failure; } finally { busy.value = false; }
    }
    return () => {
        return <><div class="flex min-w-0 flex-col">
            <h2 class="sr-only">{props.type.name}字典数据</h2>
            <Panel class="system-management system-dictionary-content flex-1">
            <ErrorNotice error={list.error} />
            <form class="system-filter-bar" onSubmit={event => { event.preventDefault(); query.value = label.value; }}>
                <label>字典编码<input class="ui-input" value={props.type.code} readonly /></label>
                <label>字典标签<input class="ui-input" placeholder="请输入" value={label.value} onInput={event => label.value = (event.target as HTMLInputElement).value} /></label>
                <div class="system-filter-actions"><Button type="submit"><Search size={14} />查询</Button><Button type="button" variant="secondary" onClick={() => { label.value = ''; query.value = ''; }}><RotateCcw size={14} />重置</Button></div>
            </form>
            <div class="flex px-4 pt-4"><Button disabled={list.loading} onClick={() => { error.value = null; editing.value = {}; }}><Plus size={14} />新增</Button></div>
            <ConfigTable columns={['序号', '数据名称', '数据代码', '顺序', '备注', '状态', '操作']} empty={!items.value.length} loading={list.loading}>{items.value.map((item, index) => <tr key={item.id}><td class="table-index">{index + 1}</td><td><DetailLink onClick={() => { error.value = null; editing.value = { item, detail: true }; }}>{item.label}</DetailLink></td><td>{item.value}</td><td>{item.sort_order}</td><td class="system-remark">{item.remark || '—'}</td><td><Status value={item.status} /></td><td class="table-action"><Button variant="ghost" onClick={() => { error.value = null; editing.value = { item }; }}>编辑</Button></td></tr>)}</ConfigTable>
            <div class="system-table-footer">共 {items.value.length} 条{query.value && ` · 全部 ${list.data.length} 条`}</div>
        </Panel></div>
        {editing.value && <Modal title={editing.value.detail ? '字典项详情' : editing.value?.item ? '编辑字典项' : '新增'} busy={busy.value} error={error.value} onClose={() => editing.value = null}
            v-slots={{ footer: () => <>
                {!editing.value?.detail && <Button type="submit" form="dictionary-item-form" busy={busy.value}>保存</Button>}
                <Button type="button" variant="secondary" disabled={busy.value} onClick={() => editing.value = null}>关闭</Button>
            </> }}>
            <form id="dictionary-item-form" onSubmit={event => void save(event)}><fieldset disabled={busy.value || editing.value.detail} class="grid gap-4 md:grid-cols-2"><Field label="选项名称" name="label" required maxlength={100} defaultValue={editing.value?.item?.label} /><Field label="数字值" name="value" type="number" required min={1} max={2147483647} readonly={!!editing.value?.item} defaultValue={editing.value?.item?.value} /><Field label="显示顺序" name="sort_order" type="number" min={0} max={100000} required defaultValue={editing.value?.item?.sort_order ?? 0} /><StatusField value={editing.value?.item?.status} /><Field label="说明" name="remark" maxlength={1000} defaultValue={editing.value?.item?.remark} /></fieldset></form></Modal>}</>;
    };
}, { name: 'DictionaryItems', inheritAttrs: false, props: ['type'] });

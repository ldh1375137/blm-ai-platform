import { useRoute } from 'vue-router';
import { useEditorRoute } from '../components/editor-page';
import { notifySuccess } from '../components/tips';
import { AccessPagination, useLocalPagination } from '../components/model-access';
import { dictionaryLabel, dictionaryOptions, clearDictionaries } from '../lib/dictionaries';
import { computed, defineComponent, h, reactive, ref, toRefs, watch } from 'vue';
import { menuIcon } from '../components/menu-icons';
import { ArrowLeftRight, Minus, Pencil, Plus, RotateCcw, Search } from '@lucide/vue';

import type { VNodeChild } from 'vue';
import { useAuth } from '../auth';
import { Badge, Button, DetailLink, ErrorNotice, Field, Modal, PageHeader, Panel, SelectValue } from '../components/ui';
import { agentRead, api, deleteRole, systemRead, systemSave,can } from '../lib/api';
import type { ManagedUser, DictionaryItem, DictionaryType, SystemCatalog, SystemMenu, SystemRole } from '../lib/api';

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
    const groups = computed(() => {
        const result = new Map<string, {name:string; items:SystemCatalog['permissions']}>();
        for (const item of catalog.value?.permissions ?? []) {
            const group = result.get(item.menu_id) ?? {name:item.menu_name || '未分组', items:[]};
            group.items.push(item);
            result.set(item.menu_id,group);
        }
        return [...result.values()];
    });
    const assigning = ref<SystemRole>();
    const employees = ref<ManagedUser[]>([]);
    const employeeSearch = ref('');
    const employeePage = ref(1);
    const employeeTotal = ref(0);
    const changes = ref(new Map<string, ManagedUser>());
    const loadingMembers = ref(false);
    watch([assigning, employeeSearch, employeePage], async ([role, name, page], _, cleanup) => {
        if (!role) return;
        const controller = new AbortController();
        cleanup(() => controller.abort());
        employees.value = [];
        loadingMembers.value = true;
        try {
            const result = await api.users(page, name, '', controller.signal);
            if (!controller.signal.aborted) {
                employees.value = result.items;
                employeeTotal.value = result.total;
            }
        } catch (failure) { if (!controller.signal.aborted) error.value = failure; }
        finally { if (!controller.signal.aborted) loadingMembers.value = false; }
    });
    async function saveMembers(role:SystemRole) {
        busy.value = true;
        try {
            for (const member of changes.value.values()) {
                const ids = member.role_ids.includes(role.id)
                    ? member.role_ids.filter(id => id !== role.id) : [...member.role_ids, role.id];
                await api.assignRoles(member.id, {role_ids:ids, version:member.version,
                    managed_department_ids:member.managed_department_ids});
                changes.value.delete(member.id);
                member.role_ids = ids;
                member.version++;
            }
            assigning.value = undefined; notifySuccess('角色分配已保存');
        } catch (failure) { error.value = failure; }
        finally { busy.value = false; }
    }
    const removing = ref<SystemRole>();
    async function removeRole() {
        if (!removing.value) return;
        busy.value = true;
        try {
            await deleteRole(removing.value); notifySuccess('角色已删除');
            removing.value = undefined;
            list.reload();
        } catch (failure) { error.value = failure; }
        finally { busy.value = false; }
    }
    const tab = ref('base');
    const selected = ref<string[]>([]);
    const keyword = ref('');
    const onlySelected = ref(false);
    const tabs = {base:'菜单及操作', model:'模型', mcp_server:'MCP', skill:'Skill', agent:'Agent'};
    const dependencies = ref<string[]>([]);
    const dependencyNote = ref('');
    let dependencyRequest:AbortController | undefined;
    async function inspectAgent(key:string) {
        dependencyRequest?.abort();
        const controller = new AbortController();
        dependencyRequest = controller;
        const path = '/'+key.split(':')[1];
        dependencies.value = [];
        dependencyNote.value = '正在读取发布版本…';
        try {
            const agent = await agentRead<{published_version_id:string}>(path,controller.signal);
            if (controller.signal.aborted) return;
            if (!agent.published_version_id || agent.published_version_id==='0') {
                dependencyNote.value='该 Agent 尚未发布';
                return;
            }
            type Artifact = {model:{product_id:string};skills:{id:string}[];tools:{name:string;contract:{business_system:string}}[]};
            const {artifact} = await agentRead<{artifact:Artifact}>(path+'/versions/'+agent.published_version_id,controller.signal);
            if (controller.signal.aborted) return;
            const required = new Set(['model:'+artifact.model.product_id,...artifact.skills.map(s=>'skill:'+s.id)]);
            for (const tool of artifact.tools) {
                required.add('mcp_server:'+tool.contract.business_system);
                required.add('tool:'+tool.contract.business_system+':'+tool.name);
            }
            const missing = [...required].filter(k=>!selected.value.includes(k));
            const options = catalog.value!.ai_resources;
            const available = missing.filter(k=>options.some(item=>item.key===k));
            dependencies.value = available;
            dependencyNote.value = missing.length ? '缺少依赖：'+missing.map(k=>options.find(v=>v.key===k)?.name ?? k+'（不可用）').join('、') : '当前发布版本的依赖已齐全';
        } catch (failure) {
            if (!controller.signal.aborted) { dependencyNote.value='无法读取依赖，请手动核对'; error.value=failure; }
        }
    }
    function toggle(key:string, checked:boolean, parent?:string) {
        dependencyRequest?.abort();
        dependencies.value = [];
        dependencyNote.value = '';
        const keys = new Set(selected.value);
        if (checked) {
            keys.add(key);
            if (parent) keys.add(parent);
        } else {
            keys.delete(key);
            for (const item of catalog.value?.ai_resources ?? []) if (item.parent === key) keys.delete(item.key);
        }
        selected.value = [...keys];
        if (checked && key.startsWith('agent:')) void inspectAgent(key);
    }
    const editing = ref<{ item?: SystemRole; detail?: boolean } | null>(null);
    const busy = ref(false);
    const error = ref<unknown>(null);
    const editPage = useEditorRoute({
        ready: () => !!catalog.value && !list.loading,
        active: () => !!assigning.value || !!editing.value,
        busy: () => busy.value,
        close() { editing.value = null; assigning.value = undefined; },
        detail(id) {
            const item = list.data.find(row => String(row.id) === id);
            if (!allowed.value || !item) return false;
            error.value = null;
            editing.value = { item, detail: true };
            return true;
        },
        open(id, _parent, section) {
            const item = list.data.find(row => String(row.id) === id);
            if (!allowed.value || !user.value?.admin || id && (!item || item.id === 4)) return false;
            error.value = null;
            if (section === 'members') {
                if (!item || item.id === 2 || item.status !== 1) return false;
                changes.value.clear();
                employeeSearch.value = '';
                employeePage.value = 1;
                assigning.value = item;
            } else editing.value = { item };
            return true;
        },
    });
    watch(editing, (value, _, cleanup) => {
        cleanup(() => dependencyRequest?.abort());
        dependencies.value = [];
        dependencyNote.value = '';
        tab.value = 'base';
        selected.value = [...(value?.item?.ai_resources ?? [])];
        keyword.value = '';
        onlySelected.value = false;
    });
    const filters = reactive({ name: '', code: '', status: '' });
    const query = ref({ ...filters });
    const filteredRoles = computed(() => list.data.filter(item =>
        item.name.toLowerCase().includes(query.value.name.trim().toLowerCase())
        && item.code.toLowerCase().includes(query.value.code.trim().toLowerCase())
        && (query.value.status === '' || item.status === Number(query.value.status))));
    const { page, offset, visible } = useLocalPagination(filteredRoles);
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
                ai_resources:selected.value, menu_ids: values.getAll('menu_ids').map(String) }, item?.id);
            notifySuccess('保存成功'); editing.value = null; list.reload(); window.dispatchEvent(new Event('blm:navigation-changed'));
            if (item && user.value?.role_ids.includes(Number(item.id))) forgetSession.value();
        } catch (failure) { error.value = failure; } finally { busy.value = false; }
    }
    return () => {
        if (!allowed.value) return <Panel class="p-4">没有角色管理权限。</Panel>;
        return <>
        <PageHeader eyebrow="SYSTEM" title="角色管理"
            action={<Button disabled={!user.value?.admin || !catalog.value || list.loading} onClick={() => editPage()}><Plus size={14} />新增</Button>} />
        <ErrorNotice error={list.error || (!editing.value && error.value)} />
        <Panel class="system-management mb-3">
            <form class="system-filter-bar" style={{ borderBottom: '0' }} onSubmit={event => { event.preventDefault(); page.value = 1; query.value = { ...filters }; }}>
                <label>角色名称<input class="ui-input" placeholder="请输入角色名称" maxlength={100} value={filters.name} onInput={event => filters.name = (event.target as HTMLInputElement).value} /></label>
                <label>角色编码<input class="ui-input" placeholder="请输入角色编码" maxlength={64} value={filters.code} onInput={event => filters.code = (event.target as HTMLInputElement).value} /></label>
                <label>状态<select class="ui-select" value={filters.status} onChange={event => filters.status = (event.target as HTMLSelectElement).value}><SelectValue /><option value="">全部</option>{dictionaryOptions('common_status').map(item => <option key={item.value} value={item.value}>{item.label}</option>)}</select></label>
                <div class="system-filter-actions"><Button type="submit" disabled={list.loading}><Search size={14} />查询</Button>
                    <Button type="button" variant="secondary" onClick={() => { Object.assign(filters, { name: '', code: '', status: '' }); page.value = 1; query.value = { ...filters }; }}><RotateCcw size={14} />重置</Button></div>
            </form>
        </Panel>
        <ConfigTable columns={['序号', '角色名称', '角色编码', '类型', '权限数', '状态', '操作']} empty={!filteredRoles.value.length} loading={list.loading}>{visible.value.map((item, index) => <tr key={item.id}><td>{offset.value + index + 1}</td><td><DetailLink disabled={!catalog.value} to={editPage.detailTo(item.id)}>{item.name}</DetailLink></td><td>{item.code}</td><td>{item.builtin ? '内置角色' : '自定义角色'}</td><td>{item.permissions.length}</td><td><Status value={item.status} /></td><td><Button variant="ghost" disabled={!user.value?.admin || item.id === 4 || !catalog.value} onClick={() => editPage(item.id)}>编辑</Button>
            {user.value?.admin && item.id !== 4 && item.id !== 2 && item.status === 1 &&
                <Button variant="ghost" onClick={() => editPage(item.id, undefined, 'members')}>分配用户</Button>}
            {user.value?.admin && !item.builtin && <Button variant="ghost" onClick={() => { error.value=null; removing.value=item; }}>删除</Button>}
        </td></tr>)}</ConfigTable>
        <AccessPagination page={page.value} total={filteredRoles.value.length} loading={list.loading} onPage={v => page.value = v}/>
        {assigning.value && <Modal page title={'分配用户 · '+assigning.value.name} busy={busy.value} error={error.value} onClose={()=>assigning.value=undefined}
            v-slots={{ footer: () => <Button type="button" busy={busy.value} disabled={!changes.value.size || loadingMembers.value}
                onClick={()=>void saveMembers(assigning.value!)}>保存变更（{changes.value.size}）</Button> }}>
            <fieldset disabled={busy.value} class="space-y-3">
                <input class="ui-input" placeholder="按账号前缀查询" value={employeeSearch.value}
                    onInput={e=>{employeePage.value=1;employeeSearch.value=(e.target as HTMLInputElement).value.trim();}}/>
                <p>逐人保存，遇错停止。已保存的用户需重新登录，至少保留一个角色。</p>
                {loadingMembers.value ? '正在加载…' : employees.value.map(member=>{
                    const assigned = member.role_ids.includes(assigning.value!.id);
                    return <label class="block" key={member.id}><input type="checkbox"
                        disabled={member.role_ids.includes(4) || assigned && member.role_ids.length===1}
                        checked={changes.value.has(member.id) !== assigned}
                        onChange={()=>changes.value.has(member.id) ? changes.value.delete(member.id) : changes.value.set(member.id,member)}/>
                        {member.display_name}（{member.username}）</label>;
                })}
                <AccessPagination page={employeePage.value} total={employeeTotal.value} loading={loadingMembers.value} onPage={v=>employeePage.value=v}/>
            </fieldset>
        </Modal>}
        {removing.value && <Modal title="删除角色" busy={busy.value} error={error.value} onClose={()=>removing.value=undefined}>
            <p class="mb-4">确认删除角色“{removing.value.name}”？</p>
            <Button busy={busy.value} onClick={()=>void removeRole()}>确认删除</Button>
        </Modal>}
        {editing.value && catalog.value && <Modal page title={editing.value.detail ? '角色详情' : editing.value?.item ? '编辑角色' : '新增角色'} busy={busy.value} error={error.value} onClose={() => editing.value = null}
            v-slots={editing.value.detail ? {} : { footer: () => <Button type="submit" form="role-editor" busy={busy.value}>保存角色</Button> }}>
            <form id="role-editor" onSubmit={event => editing.value?.detail ? event.preventDefault() : void save(event)}><fieldset disabled={busy.value} class="space-y-4">
            <fieldset disabled={editing.value.detail} class="grid gap-4 md:grid-cols-2"><Field label="角色名称" name="name" required maxlength={100} defaultValue={editing.value?.item?.name} /><Field label="角色编码" name="code" required pattern="[a-z][a-z0-9_]*" minlength={3} maxlength={64} readonly={!!editing.value?.item} defaultValue={editing.value?.item?.code} /><StatusField value={editing.value?.item?.status} disabled={editing.value?.item?.builtin} /><Field label="说明" name="remark" maxlength={1000} defaultValue={editing.value?.item?.remark} /></fieldset>
            <div class="flex flex-wrap gap-2">{Object.entries(tabs).map(([key,label]) =>
                <Button type="button" variant={tab.value === key ? 'primary':'secondary'} onClick={() => tab.value=key}>{label}</Button>)}</div>
            <div style={{display:tab.value === 'base' ? 'grid':'none'}} class="gap-3">
            <fieldset class="rounded border border-line p-4"><legend class="text-sm font-medium">操作权限</legend>
                {groups.value.map(group=><div class="mb-4">
                    <h3 class="mb-2 font-medium">{group.name}</h3>
                    <div class="grid gap-3 md:grid-cols-2">{group.items.map(permission=>{
                        const granted = editing.value?.item?.permissions.includes(permission.code);
                        return <label key={permission.code} title={permission.code}>
                            <input type="checkbox" name="permissions" value={permission.code} v-initialChecked={granted}
                                disabled={editing.value?.detail || permission.code==='*' || permission.code==='role:assign' ||
                                    permission.status===0 && !granted}/> {permission.name}
                            {permission.status===0 && <span class="text-muted">（已停用）</span>}
                            {permission.admin_only && <span class="text-muted">（平台管理员）</span>}
                        </label>;
                    })}</div>
                </div>)}
            </fieldset>
            <fieldset class="rounded border border-line p-4"><legend class="text-sm font-medium">页面菜单</legend><p class="mb-3 text-xs text-muted">目录自动显示，首页保留。管理员可见全部启用菜单。</p><div class="grid gap-3 md:grid-cols-2">{menus.value.filter(menu => menu.kind === 2).map(menu => <label key={menu.id} class="flex gap-2 text-sm"><input type="checkbox" name="menu_ids" disabled={editing.value?.detail} value={menu.id} v-initialChecked={menu.path === '/' || editing.value?.item?.menu_ids.includes(menu.id)} />{menus.value.find(parent => parent.id === menu.parent_id)?.name} / {menu.name}</label>)}</div></fieldset>
            </div>
            {tab.value !== 'base' && <div class="space-y-3">
                <input class="ui-input" placeholder="搜索资源" value={keyword.value} onInput={e => keyword.value=(e.target as HTMLInputElement).value}/>
                <label><input type="checkbox" checked={onlySelected.value} onChange={() => onlySelected.value=!onlySelected.value}/> 仅显示已授权</label>
                {tab.value==='agent' && dependencyNote.value && <div class="space-y-2 text-sm">
                    <p>{dependencyNote.value}</p>
                    {!!dependencies.value.length && <Button type="button" variant="secondary" onClick={()=>{
                        selected.value=[...new Set([...selected.value,...dependencies.value])];
                        dependencies.value=[];
                        dependencyNote.value=''; notifySuccess('已补充可用依赖，请保存角色');
                    }}>一并授权（同时允许独立使用）</Button>}
                </div>}
                {catalog.value.ai_resources.filter(v => v.key.startsWith(tab.value+':')).map(v => {
                    const children = catalog.value!.ai_resources.filter(c => c.parent === v.key);
                    const matches = (name:string) => name.toLowerCase().includes(keyword.value.toLowerCase());
                    if (onlySelected.value && !selected.value.includes(v.key) || !matches(v.name) && !children.some(c=>matches(c.name))) return null;
                    return <div key={v.key}><label><input type="checkbox" disabled={editing.value?.detail} checked={selected.value.includes(v.key)}
                        onChange={e=>toggle(v.key,(e.target as HTMLInputElement).checked)}/> {v.name}</label>
                        {v.key.startsWith('agent:') && selected.value.includes(v.key) && !editing.value?.detail &&
                            <Button type="button" variant="ghost" onClick={()=>void inspectAgent(v.key)}>检查依赖</Button>}
                        {!!children.length && !editing.value?.detail && <Button type="button" variant="ghost" onClick={()=>{
                            selected.value=[...new Set([...selected.value,v.key,...children.map(c=>c.key)])];
                        }}>全选工具</Button>}
                        {children.filter(c=>(matches(v.name)||matches(c.name)) && (!onlySelected.value || selected.value.includes(c.key))).map(c=>
                            <label key={c.key} class="block ml-6"><input type="checkbox" disabled={editing.value?.detail} checked={selected.value.includes(c.key)}
                                onChange={e=>toggle(c.key,(e.target as HTMLInputElement).checked,c.parent)}/> {c.name}</label>)}</div>;
                })}
            </div>}
            <p class="text-xs text-muted">修改后关联用户需重新登录；内置角色不可停用，编码不可修改。</p>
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
    const selectedIcon = ref('menu');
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
    const editPage = useEditorRoute({
        ready: () => !!catalog.value && !list.loading,
        active: () => !!editing.value,
        busy: () => busy.value,
        close() { editing.value = null; },
        detail(id) {
            const item = list.data.find(row => row.id === id);
            if (!allowed.value || !item) return false;
            open(item, true);
            return true;
        },
        open(id, parent) {
            const item = list.data.find(row => row.id === id);
            if (!allowed.value || id && !item || parent && !list.data.some(row => row.id === parent && row.kind === 1)) return false;
            open(item, false, parent || '0');
            return true;
        },
    });
    function open(item?: SystemMenu, detail = false, parent = '0') { error.value = null; kind.value = item?.kind ?? 2; newParent.value = parent; selectedIcon.value = item?.icon ?? 'menu'; editing.value = { item, detail }; }
    async function save(event: SubmitEvent) {
        event.preventDefault(); if (!editing.value) return;
        const values = new FormData((event.currentTarget as HTMLFormElement)); busy.value = true; error.value = null;
        try {
            await systemSave('menus', { name: String(values.get('name')), parent_id: String(values.get('parent_id')), kind: kind.value,
                path: kind.value === 1 ? '' : String(values.get('path')), icon: String(values.get('icon')),
                sort_order: Number(values.get('sort_order')), visible: Number(values.get('visible')),
                status: Number(values.get('status')), version: editing.value?.item?.version ?? 0 }, editing.value?.item?.id);
            notifySuccess('保存成功'); editing.value = null; list.reload(); window.dispatchEvent(new Event('blm:navigation-changed'));
        } catch (failure) { error.value = failure; } finally { busy.value = false; }
    }
    function rows(parent = '0', depth = 0): VNodeChild {
        return list.data.filter(item => item.parent_id === parent && matchingIds.value.has(item.id)).flatMap(item => {
            const hasChildren = list.data.some(child => child.parent_id === item.id);
            const expanded = filtering.value || expandedIds.value.includes(item.id);
            const Icon = menuIcon(item.icon).component;
            return [<tr key={item.id}>
                <td><div class="system-tree-name" style={{ paddingLeft: `${depth * 22}px` }}>
                    {hasChildren ? <button class="system-tree-toggle" aria-label={`${expanded ? '折叠' : '展开'}${item.name}`} aria-expanded={expanded}
                        disabled={filtering.value} onClick={() => { expandedIds.value = expanded ? expandedIds.value.filter(id => id !== item.id) : [...expandedIds.value, item.id]; }}>
                        {expanded ? <Minus size={12} /> : <Plus size={12} />}</button> : <span class="system-tree-spacer" />}<DetailLink disabled={!catalog.value} to={editPage.detailTo(item.id)}>{item.name}</DetailLink></div></td>
                <td><Icon size={16} aria-label={menuIcon(item.icon).label} /></td>
                <td>{item.kind === 1 ? '目录' : '页面'}</td><td>{item.path || '—'}</td><td>{item.sort_order}</td>
                <td>{item.visible === 1 ? '显示' : '隐藏'}</td><td><Status value={item.status} /></td>
                <td class="table-action">{item.kind === 1 && <Button variant="ghost" disabled={!catalog.value} onClick={() => editPage(undefined, item.id)}>新增</Button>}
                    <Button variant="ghost" disabled={!catalog.value} onClick={() => editPage(item.id)}>修改</Button></td>
            </tr>, expanded ? rows(item.id, depth + 1) : null];
        });
    }
    return () => {
        if (!allowed.value) return <Panel class="p-4">没有菜单管理权限。</Panel>;
        return <>
        <PageHeader eyebrow="SYSTEM" title="菜单管理" action={<>
            <Button disabled={!catalog.value} onClick={() => editPage()}><Plus size={14} />新增</Button>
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
        {editing.value && catalog.value && <Modal page title={editing.value.detail ? '菜单详情' : editing.value?.item ? '编辑菜单' : '新增菜单'} busy={busy.value} error={error.value} onClose={() => editing.value = null}
            v-slots={editing.value.detail ? {} : { footer: () => <Button type="submit" form="menu-editor" busy={busy.value}>保存菜单</Button> }}>
            <form id="menu-editor" onSubmit={event => editing.value?.detail ? event.preventDefault() : void save(event)}><fieldset disabled={busy.value || editing.value.detail} class="grid gap-4 md:grid-cols-2">
            <Field label="菜单名称" name="name" required maxlength={100} defaultValue={editing.value?.item?.name} />
            <label><span class="ui-field-label">上级目录</span><select required class="ui-select" name="parent_id" v-initialValue={editing.value?.item?.parent_id ?? newParent.value}><SelectValue /><option value="0">根目录</option>{list.data.filter(item => item.kind === 1 && item.id !== editing.value?.item?.id).map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label>
            <label><span class="ui-field-label">菜单类型</span><select required class="ui-select" value={kind.value} onChange={event => kind.value = Number((event.target as HTMLSelectElement).value) as 1 | 2}><SelectValue /><option value="1">目录</option><option value="2">页面</option></select></label>
            {kind.value === 2 && <label><span class="ui-field-label">页面路由</span><select class="ui-select" name="path" required v-initialValue={editing.value?.item?.path ?? ''}><SelectValue /><option value="" disabled>请选择已实现页面</option>{Object.keys(catalog.value.routes).map(path => <option key={path} value={path}>{path}</option>)}</select></label>}
            <label><span class="ui-field-label">图标</span><span class="flex items-center gap-2">
                {h(menuIcon(selectedIcon.value).component, { size: 18, class: 'shrink-0 text-brand', 'aria-hidden': true })}
                <select required class="ui-select" name="icon" value={selectedIcon.value} onChange={event=>selectedIcon.value=(event.target as HTMLSelectElement).value}>
                    <SelectValue />{catalog.value.icons.map(icon => <option key={icon} value={icon}>{menuIcon(icon).label}</option>)}
                </select></span></label><Field label="显示顺序" name="sort_order" type="number" min={0} max={100000} required defaultValue={editing.value?.item?.sort_order ?? 0} />
            <label><span class="ui-field-label">可见性</span><select required class="ui-select" name="visible" v-initialValue={editing.value?.item?.visible ?? 1}><SelectValue /><option value="1">显示</option><option value="0">隐藏</option></select></label><StatusField value={editing.value?.item?.status} />
            <p class="text-xs text-muted md:col-span-2">隐藏或停用目录会隐藏其子菜单；新增页面需分配菜单权限。</p>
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
    const route = useRoute();
    watch(() => list.data, items => {
        selected.value = items.find(item => item.id === (route.query.parent || selected.value?.id)) ?? items[0] ?? null;
    });
    async function save(event: SubmitEvent) {
        event.preventDefault(); if (!editing.value) return;
        const values = new FormData((event.currentTarget as HTMLFormElement)); busy.value = true; error.value = null;
        try { await systemSave('dictionary-types', { name: String(values.get('name')), code: String(values.get('code')), status: Number(values.get('status')), remark: String(values.get('remark')), version: editing.value?.item?.version ?? 0 }, editing.value?.item?.id); clearDictionaries(); notifySuccess('字典已保存'); editing.value = null; list.reload(); }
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
    const editPage = useEditorRoute({
        ready: () => !list.loading,
        active: () => !!editing.value,
        busy: () => busy.value,
        close() { editing.value = null; },
        detail(id, parent) {
            const item = list.data.find(row => row.id === id);
            if (!item || parent !== props.type.id) return false;
            error.value = null;
            editing.value = { item, detail: true };
            return true;
        },
        open(id, parent) {
            const item = list.data.find(row => row.id === id);
            if (parent !== props.type.id || id && !item) return false;
            error.value = null;
            editing.value = { item };
            return true;
        },
    });
    const items = computed(() => list.data.filter(item => item.label.toLowerCase().includes(query.value.trim().toLowerCase())));
    const { page, offset, visible } = useLocalPagination(items);
    async function save(event: SubmitEvent) {
        event.preventDefault(); if (!editing.value) return;
        const values = new FormData((event.currentTarget as HTMLFormElement)); busy.value = true; error.value = null;
        try { await systemSave(`dictionary-types/${props.type.id}/items`, { label: String(values.get('label')), value: Number(values.get('value')), sort_order: Number(values.get('sort_order')), status: Number(values.get('status')), remark: String(values.get('remark')), version: editing.value?.item?.version ?? 0 }, editing.value?.item?.id); clearDictionaries(); notifySuccess('字典已保存'); editing.value = null; list.reload(); }
        catch (failure) { error.value = failure; } finally { busy.value = false; }
    }
    return () => {
        return <><div class="flex min-w-0 flex-col">
            <h2 class="sr-only">{props.type.name}字典数据</h2>
            <Panel class="system-management system-dictionary-content flex-1">
            <ErrorNotice error={list.error} />
            <div class="flex px-4 pt-4"><Button disabled={list.loading} onClick={() => editPage(undefined, props.type.id)}><Plus size={14} />新增</Button></div>
            <form class="system-filter-bar" onSubmit={event => { event.preventDefault(); page.value = 1; query.value = label.value; }}>
                <label>字典编码<input class="ui-input" value={props.type.code} readonly /></label>
                <label>字典标签<input class="ui-input" placeholder="请输入" value={label.value} onInput={event => label.value = (event.target as HTMLInputElement).value} /></label>
                <div class="system-filter-actions"><Button type="submit"><Search size={14} />查询</Button><Button type="button" variant="secondary" onClick={() => { label.value = ''; page.value = 1; query.value = ''; }}><RotateCcw size={14} />重置</Button></div>
            </form>
            <ConfigTable columns={['序号', '数据名称', '数据代码', '顺序', '备注', '状态', '操作']} empty={!items.value.length} loading={list.loading}>{visible.value.map((item, index) => <tr key={item.id}><td class="table-index">{offset.value + index + 1}</td><td><DetailLink to={editPage.detailTo(item.id, props.type.id)}>{item.label}</DetailLink></td><td>{item.value}</td><td>{item.sort_order}</td><td class="system-remark">{item.remark || '—'}</td><td><Status value={item.status} /></td><td class="table-action"><Button variant="ghost" onClick={() => editPage(item.id, props.type.id)}>编辑</Button></td></tr>)}</ConfigTable>
        <AccessPagination page={page.value} total={items.value.length} loading={list.loading} onPage={v => page.value = v}/>
        </Panel></div>
        {editing.value && <Modal page title={editing.value.detail ? '字典项详情' : editing.value?.item ? '编辑字典项' : '新增字典项'} busy={busy.value} error={error.value} onClose={() => editing.value = null}
            v-slots={{ footer: () => <>
                {!editing.value?.detail && <Button type="submit" form="dictionary-item-form" busy={busy.value}>保存</Button>}
                {editing.value?.detail && <Button type="button" variant="secondary" onClick={() => editing.value = null}>关闭</Button>}
            </> }}>
            <form id="dictionary-item-form" onSubmit={event => editing.value?.detail ? event.preventDefault() : void save(event)}><fieldset disabled={busy.value || editing.value.detail} class="grid gap-4 md:grid-cols-2"><Field label="选项名称" name="label" required maxlength={100} defaultValue={editing.value?.item?.label} /><Field label="数字值" name="value" type="number" required min={1} max={2147483647} readonly={!!editing.value?.item} defaultValue={editing.value?.item?.value} /><Field label="显示顺序" name="sort_order" type="number" min={0} max={100000} required defaultValue={editing.value?.item?.sort_order ?? 0} /><StatusField value={editing.value?.item?.status} /><Field label="说明" name="remark" maxlength={1000} defaultValue={editing.value?.item?.remark} /></fieldset></form></Modal>}</>;
    };
}, { name: 'DictionaryItems', inheritAttrs: false, props: ['type'] });

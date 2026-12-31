import { useEditorRoute } from '../components/editor-page';
import { notifySuccess } from '../components/tips';
import { AccessPagination, PAGE_SIZE } from '../components/model-access';
import { computed, defineComponent, ref, shallowRef, toRefs, watch } from 'vue';
import { Users } from '@lucide/vue';

import { useAuth } from '../auth';
import { FeishuDirectorySync } from '../components/feishu-directory-sync';
import { BusinessPermissions } from '../components/business-permissions';
import { Badge, Button, DetailLink, ErrorNotice, Field, FilterActions, PageHeader, Panel, Modal, SelectValue } from '../components/ui';
import { api,can } from '../lib/api';
import type { BusinessAccountSummary, Department, ManagedUser, Role, UserPage } from '../lib/api';
const selectClass = 'ui-select';

export const AccountsPage = defineComponent(() => {
    const { user, refresh: refreshIdentity } = toRefs(useAuth());
    const canManage = computed(() => !!user.value?.admin);
    const page = ref(1);
    const prefix = ref('');
    const departmentFilter = ref('');
    const data = ref<UserPage | null>(null);
    const departments = ref<Department[]>([]);
    const roles = ref<Role[]>([]);
    const selectedId = ref('');
    const businessAccount = ref<ManagedUser | null>(null);
    const businessBindings = ref<Record<string, BusinessAccountSummary> | null>(null);
    const businessError = ref<unknown>(null);
    const loading = ref(false);
    const pending = ref(false);
    const error = ref<unknown>(null);
    const active = shallowRef<AbortController | null>(null);
    const load = async () => {
        active.value?.abort();
        const controller = new AbortController();
        active.value = controller;
        loading.value = true; error.value = null; businessBindings.value = null; businessError.value = null;
        try {
            const [users, depts, catalog] = await Promise.all([
                api.users(page.value, prefix.value, departmentFilter.value, controller.signal),
                api.departments(controller.signal), api.roles(controller.signal),
            ]);
            if (controller.signal.aborted) return;
            data.value = users; departments.value = depts; roles.value = catalog;
            if (can(user.value,'business:identity:manage') && users.items.length) {
                try {
                    const bindings = await api.businessBindings(users.items.map(item => item.id), controller.signal);
                    if (!controller.signal.aborted) businessBindings.value = Object.fromEntries(bindings.items.map(item => [item.user_id, item]));
                } catch (failure) { if (!controller.signal.aborted) businessError.value = failure; }
            }
        } catch (failure) {
            if (!controller.signal.aborted) { error.value = failure; data.value = null; }
        } finally { if (!controller.signal.aborted) loading.value = false; }
    };
    watch(() => [page.value, prefix.value, departmentFilter.value], (_value, _previous, onCleanup) => {
        void load();
        onCleanup(() => active.value?.abort());
    }, { immediate: true, flush: 'post' });
    async function mutate(work: () => Promise<unknown>, message: string, selfChange = false) {
        pending.value = true; error.value = null;
        try {
            await work(); notifySuccess(message); selectedId.value = ''; await load();
            if (selfChange) await refreshIdentity.value();
        } catch (failure) { error.value = failure; } finally { pending.value = false; }
    }
    function search(event: SubmitEvent) {
        event.preventDefault();
        const values = new FormData((event.currentTarget as HTMLFormElement));
        prefix.value = String(values.get('prefix')).trim(); departmentFilter.value = String(values.get('department')); page.value = 1;
        selectedId.value = '';
    }
    const selected = computed(() => data.value?.items.find(item => item.id === selectedId.value));
    const roleName = (id: number | string) => roles.value.find(role => role.id === id)?.name ?? '角色名称不可用';
    const departmentName = (id: string) => departments.value.find(dept => dept.id === id)?.name ?? (id === '0' ? '未分配' : '范围外部门');
    const businessAccountName = (id: string) => {
        const binding = businessBindings.value?.[id];
        if (!binding) return loading.value ? '读取中…' : '读取失败';
        if (!binding.account) return '未绑定';
        return `${binding.account.username || binding.account.id}${binding.unavailable ? '（不可用）' : ''}`;
    };
    const viewing = ref(false);
    const editPage = useEditorRoute({
        ready: () => !loading.value,
        active: () => !!selectedId.value,
        busy: () => pending.value,
        close() { selectedId.value = ''; viewing.value = false; },
        detail(id) {
            if (!data.value?.items.some(item => item.id === id)) return false;
            viewing.value = true;
            selectedId.value = id;
            return true;
        },
        open(id) {
            if (!canManage.value || !data.value?.items.some(item => item.id === id)) return false;
            viewing.value = false;
            selectedId.value = id;
            return true;
        },
    });

    return () => {
        return <>
        <PageHeader eyebrow="PEOPLE & ACCESS" title="用户管理" />
        <ErrorNotice error={error.value} /><ErrorNotice error={businessError.value} />
        <Panel>
            <div class="page-actions flex"><FeishuDirectorySync onSynced={load} /></div>
            <div class="flex flex-wrap items-end gap-4 border-b border-line p-5"><form onSubmit={search} onReset={() => { prefix.value = ''; departmentFilter.value = ''; page.value = 1; selectedId.value = ''; }} class="min-w-0 flex-1"><fieldset disabled={pending.value || loading.value} class="flex w-full flex-wrap items-end gap-4">
                <Field label="账号前缀" name="prefix" maxlength={64} placeholder="输入账号开头" class="min-w-40 flex-1" />
                <div class="min-w-40 flex-1"><label for="department-filter" class="ui-field-label">部门（含下级）</label><select id="department-filter" name="department" class={selectClass}><SelectValue /><option value="">授权范围内全部</option><option value="0">未分配</option>{departments.value.map(dept => <option key={dept.id} value={dept.id}>{dept.name}</option>)}</select></div>
                <FilterActions />
            </fieldset></form></div>
            <div class="table-scroll"><table class="ui-table min-w-[760px]"><caption class="sr-only">当前授权范围内的员工账号</caption><thead><tr>{['序号', '员工', '账号', '部门', '角色', ...(can(user.value,'business:identity:manage') ? ['绑定业务账号'] : []), '状态', ...(canManage.value ? ['操作'] : [])].map(label => <th key={label} scope="col" class={label === '序号' ? 'table-index' : label === '状态' || label === '操作' ? 'table-action' : undefined}>{label}</th>)}</tr></thead>
                <tbody>{data.value?.items.map((item, index) => <tr key={item.id}><td class="table-index">{((data.value?.page ?? 1) - 1) * (data.value?.page_size ?? PAGE_SIZE) + index + 1}</td><td><DetailLink to={editPage.detailTo(item.id)}>{item.display_name}</DetailLink></td><td>{item.username}</td><td>{(item.department_ids?.length ? item.department_ids : [item.department_id]).map(departmentName).join('、')}</td><td class="max-w-56">{item.role_ids.map(roleName).join('、') || '未分配'}</td>{can(user.value,'business:identity:manage') && <td>{businessAccountName(item.id)}</td>}<td class="table-action"><Badge tone={item.status === 1 ? 'success' : 'warning'}>{item.status === 1 ? '启用' : item.status === 2 ? '未激活' : '停用'}</Badge></td>{canManage.value && <td class="table-action"><Button variant="ghost" disabled={pending.value || loading.value} onClick={() => { void editPage(item.id); }}>管理</Button>{can(user.value,'business:identity:manage') && <Button variant="ghost" disabled={pending.value || loading.value || item.status !== 1} onClick={() => businessAccount.value = item}>绑定业务账号</Button>}</td>}</tr>)}</tbody>
            </table></div>
            {!data.value?.items.length && <div role="status" class="px-4 py-12 text-center text-sm text-muted"><Users size={25} class="mx-auto mb-3" aria-hidden="true" />{loading.value ? '正在读取员工…' : data.value ? '当前范围没有匹配的员工' : '暂时无法读取员工，请重新打开页面'}</div>}
            <AccessPagination page={page.value} total={data.value?.total ?? 0} loading={pending.value || loading.value} onPage={v=>{page.value=v; selectedId.value='';}}/>
        </Panel>
        {businessAccount.value && can(user.value,'business:identity:manage') && <BusinessPermissions key={businessAccount.value.id} account={businessAccount.value} onSaved={() => void load()} onClose={() => businessAccount.value = null} />}
        {selected.value && (viewing.value || canManage.value) && <Modal page title={viewing.value ? '用户详情' : `管理员工 · ${selected.value.display_name}`} busy={pending.value || loading.value} error={error.value} onClose={() => { viewing.value = false; selectedId.value = ''; }}
            v-slots={viewing.value ? {} : { footer: () => <Button type="submit" form="account-roles" busy={pending.value}
                disabled={loading.value || selected.value?.id === user.value?.id || selected.value?.role_ids.includes(4)}>保存角色</Button> }}>
            <fieldset disabled class="mb-4 grid gap-4 md:grid-cols-2">
                <Field label="姓名" defaultValue={selected.value.display_name}/>
                <Field label="账号" defaultValue={selected.value.username}/>
                <Field label="所属部门" defaultValue={(selected.value.department_ids?.length ? selected.value.department_ids : [selected.value.department_id]).map(departmentName).join('、')}/>
                <Field label="已分配角色" defaultValue={selected.value.role_ids.map(roleName).join('、') || '未分配'}/>
            </fieldset>
            <AccountEditor viewing={viewing.value} key={`${selected.value.id}-${selected.value.version}`} account={selected.value} departments={departments.value} roles={roles.value} pending={pending.value || loading.value}
            self={selected.value.id === user.value?.id} mutate={mutate} onClose={() => { viewing.value = false; selectedId.value = ''; }} /></Modal>}
    </>;
    };
}, { name: 'AccountsPage', inheritAttrs: false });

const AccountEditor = defineComponent((props: {
    viewing: boolean; account: ManagedUser; departments: Department[]; roles: Role[]; pending: boolean; self: boolean;
    mutate: (work: () => Promise<unknown>, message: string, selfChange?: boolean) => Promise<void>; onClose: () => void;
}) => () => <div class="space-y-4">{!props.viewing && <p>分配角色后，员工需重新登录。</p>}
    <form id="account-roles" class="space-y-4" onSubmit={event => {
        event.preventDefault();
        if (props.viewing) return;
        const values = new FormData(event.currentTarget as HTMLFormElement);
        const role_ids = props.roles.filter(r => values.getAll('role').includes(String(r.id))).map(r => r.id);
        void props.mutate(() => api.assignRoles(props.account.id, {role_ids, version:props.account.version,
            managed_department_ids:role_ids.includes(2) ? values.getAll('department').map(String) : []}), '角色已更新');
    }}>
        <fieldset disabled={props.viewing || props.pending || props.self || props.account.role_ids.includes(4)} class="space-y-3">
            <div class="grid grid-cols-2 gap-3">{props.roles.filter(r => r.id !== 4).map(r =>
                <label key={r.id}><input type="checkbox" name="role" value={r.id}
                    v-initialChecked={props.account.role_ids.includes(r.id)}/> {r.name}</label>)}</div>
            <details><summary>部门负责人管理范围</summary>{props.departments.map(d =>
                <label key={d.id} class="block"><input type="checkbox" name="department" value={d.id}
                    v-initialChecked={props.account.managed_department_ids.includes(d.id)}/> {d.name}</label>)}</details>
        </fieldset>
    </form>
</div>, {name:'AccountEditor',props:['viewing','account','departments','roles','pending','self','mutate','onClose']});

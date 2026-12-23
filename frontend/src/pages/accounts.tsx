import { computed, defineComponent, ref, shallowRef, toRefs, watch } from 'vue';
import { Search, Users } from '@lucide/vue';

import { useAuth } from '../auth';
import { FeishuDirectorySync } from '../components/feishu-directory-sync';
import { BusinessPermissions } from '../components/business-permissions';
import { Badge, Button, ErrorNotice, Field, PageHeader, Panel, Modal, SelectValue } from '../components/ui';
import { api } from '../lib/api';
import type { BusinessAccountSummary, Department, ManagedUser, Role, UserPage } from '../lib/api';
const selectClass = 'ui-select';

export const AccountsPage = defineComponent(() => {
    const { user, refresh: refreshIdentity } = toRefs(useAuth());
    const canManage = computed(() => user.value?.permissions?.includes('role:assign') ?? false);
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
    const success = ref('');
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
            if (user.value?.admin && users.items.length) {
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
        pending.value = true; error.value = null; success.value = '';
        try {
            await work(); success.value = message; await load();
            if (selfChange) await refreshIdentity.value();
        } catch (failure) { error.value = failure; } finally { pending.value = false; }
    }
    function search(event: SubmitEvent) {
        event.preventDefault();
        const values = new FormData((event.currentTarget as HTMLFormElement));
        prefix.value = String(values.get('prefix')).trim(); departmentFilter.value = String(values.get('department')); page.value = 1;
        selectedId.value = ''; success.value = '';
    }
    const selected = computed(() => data.value?.items.find(item => item.id === selectedId.value));
    const roleName = (id: number) => roles.value.find(role => role.id === id)?.name ?? '角色名称不可用';
    const departmentName = (id: string) => departments.value.find(dept => dept.id === id)?.name ?? (id === '0' ? '未分配' : '范围外部门');
    const businessAccountName = (id: string) => {
        const binding = businessBindings.value?.[id];
        if (!binding) return loading.value ? '读取中…' : '读取失败';
        if (!binding.account) return '未绑定';
        return `${binding.account.username || binding.account.id}${binding.unavailable ? '（不可用）' : ''}`;
    };
    return () => {
        return <>
        <PageHeader eyebrow="PEOPLE & ACCESS" title="用户管理" />
        <div class="mb-5 space-y-3"><ErrorNotice error={error.value} /><ErrorNotice error={businessError.value} />{success.value && <p role="status" class="rounded bg-brand-soft p-4 text-sm text-brand">{success.value}</p>}</div>
        <Panel>
            <div class="flex flex-wrap items-end gap-4 border-b border-line p-5"><form onSubmit={search} class="min-w-0 flex-1"><fieldset disabled={pending.value || loading.value} class="flex w-full flex-wrap items-end gap-4">
                <Field label="账号前缀" name="prefix" defaultValue={prefix.value} maxlength={64} placeholder="输入账号开头" class="min-w-40 flex-1" />
                <div class="min-w-40 flex-1"><label for="department-filter" class="ui-field-label">部门（含下级）</label><select id="department-filter" name="department" v-initialValue={departmentFilter.value} class={selectClass}><SelectValue /><option value="">授权范围内全部</option><option value="0">未分配</option>{departments.value.map(dept => <option key={dept.id} value={dept.id}>{dept.name}</option>)}</select></div>
                <Button type="submit"><Search size={15} aria-hidden="true" />搜索</Button>
            </fieldset></form>
            <FeishuDirectorySync onSynced={load} /></div>
            <div class="table-scroll"><table class="ui-table min-w-[760px]"><caption class="sr-only">当前授权范围内的员工账号</caption><thead><tr>{['序号', '员工', '账号', '部门', '角色', ...(user.value?.admin ? ['绑定业务账号'] : []), '状态', ...(canManage.value ? ['操作'] : [])].map(label => <th key={label} scope="col" class={label === '序号' ? 'table-index' : label === '状态' || label === '操作' ? 'table-action' : undefined}>{label}</th>)}</tr></thead>
                <tbody>{data.value?.items.map((item, index) => <tr key={item.id}><td class="table-index">{((data.value?.page ?? 1) - 1) * (data.value?.page_size ?? 20) + index + 1}</td><td>{item.display_name}</td><td>{item.username}</td><td>{(item.department_ids?.length ? item.department_ids : [item.department_id]).map(departmentName).join('、')}</td><td class="max-w-56">{item.role_ids.map(roleName).join('、') || '未分配'}</td>{user.value?.admin && <td>{businessAccountName(item.id)}</td>}<td class="table-action"><Badge tone={item.status === 1 ? 'success' : 'warning'}>{item.status === 1 ? '启用' : item.status === 2 ? '未激活' : '停用'}</Badge></td>{canManage.value && <td class="table-action"><Button variant="ghost" disabled={pending.value || loading.value} onClick={() => { selectedId.value = item.id; success.value = ''; }}>管理</Button>{user.value?.admin && <Button variant="ghost" disabled={pending.value || loading.value || item.status !== 1} onClick={() => businessAccount.value = item}>绑定业务账号</Button>}</td>}</tr>)}</tbody>
            </table></div>
            {!data.value?.items.length && <div role="status" class="px-4 py-12 text-center text-sm text-muted"><Users size={25} class="mx-auto mb-3" aria-hidden="true" />{loading.value ? '正在读取员工…' : data.value ? '当前范围没有匹配的员工' : '暂时无法读取员工，请重新打开页面'}</div>}
            <div class="table-pagination"><span>{data.value ? `共 ${data.value.total} 人 · 第 ${page.value} 页` : '等待读取'}</span><div class="flex gap-2"><Button variant="secondary" disabled={pending.value || loading.value || page.value === 1} onClick={() => { page.value = page.value - 1; selectedId.value = ''; }}>上一页</Button><Button variant="secondary" disabled={pending.value || loading.value || !data.value || page.value * data.value.page_size >= data.value.total} onClick={() => { page.value = page.value + 1; selectedId.value = ''; }}>下一页</Button></div></div>
        </Panel>
        {businessAccount.value && user.value?.admin && <BusinessPermissions key={businessAccount.value.id} account={businessAccount.value} onSaved={() => void load()} onClose={() => businessAccount.value = null} />}
        {selected.value && canManage.value && <Modal title={`管理员工 · ${selected.value.display_name}`} busy={pending.value || loading.value} error={error.value} onClose={() => selectedId.value = ''}><AccountEditor key={`${selected.value.id}-${selected.value.version}`} account={selected.value} departments={departments.value} roles={roles.value} pending={pending.value || loading.value}
            self={selected.value.id === user.value?.id} mutate={mutate} onClose={() => selectedId.value = ''} /></Modal>}
    </>;
    };
}, { name: 'AccountsPage', inheritAttrs: false });

const AccountEditor = defineComponent((props: {
    account: ManagedUser; departments: Department[]; roles: Role[]; pending: boolean; self: boolean;
    mutate: (work: () => Promise<unknown>, message: string, selfChange?: boolean) => Promise<void>; onClose: () => void;
}) => {
    const roleIds = ref(props.account.role_ids);
    const managedIds = ref(props.account.managed_department_ids);
    async function assign(event: SubmitEvent) {
        event.preventDefault();
        await props.mutate(() => api.assignRoles(props.account.id, { role_ids: roleIds.value, managed_department_ids: roleIds.value.includes(2) ? managedIds.value : [], version: props.account.version }),
            '角色与管理范围已更新，该员工的旧会话已失效。', props.self);
    }
    return () => {
        return <Panel class="mt-4 p-4"><div class="mb-4 flex items-center justify-between gap-3"><div><h2 class="text-lg font-semibold">管理 · {props.account.display_name}</h2><p class="mt-1 font-mono text-xs text-muted">{props.account.username}</p></div><Button variant="ghost" disabled={props.pending} onClick={props.onClose}>关闭</Button></div>
        <div class="space-y-4">

            <form onSubmit={event => void assign(event)}><fieldset disabled={props.pending} class="space-y-3"><legend class="ui-required mb-4 text-sm font-semibold">角色与数据范围</legend>
                {props.roles.map(role => <label key={role.id} class="flex items-start gap-3 rounded border border-line p-3"><input type="checkbox" checked={roleIds.value.includes(role.id)} disabled={props.self && role.id === 4} onInput={event => roleIds.value = (event.target as HTMLInputElement).checked ? [...roleIds.value, role.id] : roleIds.value.filter(id => id !== role.id)} class="mt-1 accent-brand" /><span><span class="block text-sm font-medium">{role.name}</span><span class="mt-1 block text-xs leading-5 text-muted">{role.data_scope}</span></span></label>)}
                {roleIds.value.includes(2) && <fieldset class="space-y-2 rounded bg-surface p-3"><legend class="ui-required text-xs font-medium">明确管理的部门（至少一个）</legend>{props.departments.filter(dept => dept.status === 1).map(dept => <label key={dept.id} class="flex gap-2 text-sm"><input type="checkbox" checked={managedIds.value.includes(dept.id)} onInput={event => managedIds.value = (event.target as HTMLInputElement).checked ? [...managedIds.value, dept.id] : managedIds.value.filter(id => id !== dept.id)} class="accent-brand" />{dept.name}</label>)}{!props.departments.some(dept => dept.status === 1) && <p class="text-xs text-muted">等待管理员同步飞书部门</p>}</fieldset>}
                <Button type="submit" busy={props.pending} disabled={!roleIds.value.length || (roleIds.value.includes(2) && !managedIds.value.length)}>保存角色并撤销旧会话</Button>
            </fieldset></form>

        </div>
    </Panel>;
    };
}, { name: 'AccountEditor', inheritAttrs: false, props: ['account', 'departments', 'roles', 'pending', 'self', 'mutate', 'onClose'] });

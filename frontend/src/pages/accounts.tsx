import { computed, defineComponent, ref, shallowRef, toRefs, watch } from 'vue';
import { RefreshCw, Search, UserPlus, Users } from '@lucide/vue';

import { useAuth } from '../auth';
import { Badge, Button, ErrorNotice, Field, PageHeader, Panel, Modal, PasswordField } from '../components/ui';
import { api } from '../lib/api';
import type { Department, ManagedUser, Role, UserPage } from '../lib/api';
const selectClass = 'ui-select';

export const AccountsPage = defineComponent(() => {
    const { user, refresh: refreshIdentity } = toRefs(useAuth());
    const canManage = computed(() => user.value?.permissions?.includes('user:manage') ?? false);
    const page = ref(1);
    const prefix = ref('');
    const departmentFilter = ref('');
    const data = ref<UserPage | null>(null);
    const departments = ref<Department[]>([]);
    const roles = ref<Role[]>([]);
    const selectedId = ref('');
    const creating = ref(false);
    const createPassword = ref('');
    const loading = ref(false);
    const pending = ref(false);
    const error = ref<unknown>(null);
    const success = ref('');
    const active = shallowRef<AbortController | null>(null);
    const load = async () => {
        active.value?.abort();
        const controller = new AbortController();
        active.value = controller;
        loading.value = true; error.value = null;
        try {
            const [users, depts, catalog] = await Promise.all([
                api.users(page.value, prefix.value, departmentFilter.value, controller.signal),
                api.departments(controller.signal), api.roles(controller.signal),
            ]);
            if (controller.signal.aborted) return;
            data.value = users; departments.value = depts; roles.value = catalog;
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
    async function create(event: SubmitEvent) {
        event.preventDefault();
        const form = (event.currentTarget as HTMLFormElement);
        const fields = new FormData(form);
        await mutate(async () => {
            await api.createAccount({ username: String(fields.get('username')),
                display_name: String(fields.get('display_name')), password: String(fields.get('password')) });
            form.reset(); creating.value = false;
        }, '员工账号已创建。可在列表中设置部门与角色。');
        createPassword.value = '';
    }
    function search(event: SubmitEvent) {
        event.preventDefault();
        const values = new FormData((event.currentTarget as HTMLFormElement));
        prefix.value = String(values.get('prefix')).trim(); departmentFilter.value = String(values.get('department')); page.value = 1;
        selectedId.value = ''; success.value = '';
    }
    const selected = computed(() => data.value?.items.find(item => item.id === selectedId.value));
    const roleName = (id: number) => roles.value.find(role => role.id === id)?.name ?? `角色 ${id}`;
    const departmentName = (id: string) => departments.value.find(dept => dept.id === id)?.name ?? (id === '0' ? '未分配' : '范围外部门');
    return () => {
        return <>
        <PageHeader eyebrow="PEOPLE & ACCESS" title="用户管理" description={canManage.value ? '管理团队身份、部门归属与角色，让每一次访问都有清晰边界。' : '查看本人及明确授权部门内的员工资料。'}
            action={<div class="flex gap-2"><Button variant="secondary" disabled={pending.value} busy={loading.value} onClick={() => void load()}><RefreshCw size={15} aria-hidden="true" />刷新</Button>
                {canManage.value && <Button disabled={pending.value || loading.value} onClick={() => { creating.value = !creating.value; createPassword.value = ''; selectedId.value = ''; }}><UserPlus size={15} aria-hidden="true" />创建账号</Button>}</div>} />
        <div class="mb-5 space-y-3"><ErrorNotice error={error.value} />{success.value && <p role="status" class="rounded bg-brand-soft p-4 text-sm text-brand">{success.value}</p>}</div>
        {creating.value && canManage.value && <Modal title="创建员工账号" busy={pending.value} error={error.value} onClose={() => { creating.value = false; createPassword.value = ''; }}>
            <form onSubmit={event => void create(event)}><fieldset disabled={pending.value} class="grid items-end gap-4 md:grid-cols-2">
                <Field label="员工姓名" name="display_name" required maxlength={100} autocomplete="off" />
                <Field label="员工账号" name="username" required minlength={3} maxlength={64} pattern="[a-zA-Z0-9][a-zA-Z0-9_.\-]*" autocomplete="off" />
                <PasswordField label="初始密码" name="password" value={createPassword.value} onInput={event => createPassword.value = (event.target as HTMLInputElement).value} required maxlength={128} autocomplete="off" placeholder="请手动输入初始密码" />
                <Button type="submit" busy={pending.value}>创建普通员工</Button>
            </fieldset><p class="mt-4 text-xs text-muted">请手动设置初始密码，不能为空，最多128字符，并通过安全渠道交付。创建账号不会自动获得模型使用权。</p></form>
        </Modal>}
        <Panel>
            <form onSubmit={search} class="border-b border-line p-5"><fieldset disabled={pending.value || loading.value} class="flex w-full flex-wrap items-end gap-4">
                <Field label="账号前缀" name="prefix" defaultValue={prefix.value} maxlength={64} placeholder="输入账号开头" class="min-w-40 flex-1" />
                <div class="min-w-40 flex-1"><label for="department-filter" class="ui-field-label">部门</label><select id="department-filter" name="department" v-initialValue={departmentFilter.value} class={selectClass}><option value="">授权范围内全部</option><option value="0">未分配</option>{departments.value.map(dept => <option key={dept.id} value={dept.id}>{dept.name}</option>)}</select></div>
                <Button type="submit"><Search size={15} aria-hidden="true" />搜索</Button>
            </fieldset></form>
            <div class="table-scroll"><table class="ui-table min-w-[760px]"><caption class="sr-only">当前授权范围内的员工账号</caption><thead><tr>{['序号', '员工', '账号', '部门', '角色', '状态', ...(canManage.value ? ['操作'] : [])].map(label => <th key={label} scope="col" class={label === '序号' ? 'table-index' : label === '状态' || label === '操作' ? 'table-action' : undefined}>{label}</th>)}</tr></thead>
                <tbody>{data.value?.items.map((item, index) => <tr key={item.id}><td class="table-index">{((data.value?.page ?? 1) - 1) * (data.value?.page_size ?? 20) + index + 1}</td><td>{item.display_name}</td><td>{item.username}</td><td>{departmentName(item.department_id)}</td><td class="max-w-56">{item.role_ids.map(roleName).join('、') || '未分配'}</td><td class="table-action"><Badge tone={item.status === 1 ? 'success' : 'warning'}>{item.status === 1 ? '启用' : '停用'}</Badge></td>{canManage.value && <td class="table-action"><Button variant="ghost" disabled={pending.value || loading.value} onClick={() => { selectedId.value = item.id; creating.value = false; success.value = ''; }}>管理</Button></td>}</tr>)}</tbody>
            </table></div>
            {!data.value?.items.length && <div role="status" class="px-4 py-12 text-center text-sm text-muted"><Users size={25} class="mx-auto mb-3" aria-hidden="true" />{loading.value ? '正在读取员工…' : data.value ? '当前范围没有匹配的员工' : '暂时无法读取员工，请刷新重试'}</div>}
            <div class="table-pagination"><span>{data.value ? `共 ${data.value.total} 人 · 第 ${page.value} 页` : '等待读取'}</span><div class="flex gap-2"><Button variant="secondary" disabled={pending.value || loading.value || page.value === 1} onClick={() => { page.value = page.value - 1; selectedId.value = ''; }}>上一页</Button><Button variant="secondary" disabled={pending.value || loading.value || !data.value || page.value * data.value.page_size >= data.value.total} onClick={() => { page.value = page.value + 1; selectedId.value = ''; }}>下一页</Button></div></div>
        </Panel>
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
    async function update(event: SubmitEvent) {
        event.preventDefault();
        const fields = new FormData((event.currentTarget as HTMLFormElement));
        const department = String(fields.get('department'));
        await props.mutate(() => api.updateUser(props.account.id, { display_name: String(fields.get('display_name')),
            department_id: department, status: Number(fields.get('status')), version: props.account.version }),
        '员工资料已更新；状态或部门变化后，旧会话需要重新登录。', props.self);
    }
    async function assign(event: SubmitEvent) {
        event.preventDefault();
        await props.mutate(() => api.assignRoles(props.account.id, { role_ids: roleIds.value, managed_department_ids: roleIds.value.includes(2) ? managedIds.value : [], version: props.account.version }),
            '角色与管理范围已更新，该员工的旧会话已失效。', props.self);
    }
    async function reset(event: SubmitEvent) {
        event.preventDefault();
        const form = (event.currentTarget as HTMLFormElement);
        const fields = new FormData(form);
        await props.mutate(() => api.resetPassword(props.account.id, String(fields.get('new_password')), props.account.version), '密码已重置，全部旧会话已失效。请通过安全渠道交付新密码。');
        form.reset();
    }
    return () => {
        return <Panel class="mt-4 p-4"><div class="mb-4 flex items-center justify-between gap-3"><div><h2 class="text-lg font-semibold">管理 · {props.account.display_name}</h2><p class="mt-1 font-mono text-xs text-muted">{props.account.username}</p></div><Button variant="ghost" disabled={props.pending} onClick={props.onClose}>关闭</Button></div>
        <div class="grid items-start gap-4 xl:grid-cols-3">
            <form onSubmit={event => void update(event)}><fieldset disabled={props.pending} class="space-y-4"><legend class="mb-4 text-sm font-semibold">基本资料</legend><Field name="display_name" label="员工姓名" defaultValue={props.account.display_name} required maxlength={100} />
                <div><label for="user-department" class="ui-field-label">部门归属</label><select id="user-department" name="department" v-initialValue={props.account.department_id} class={selectClass}><option value="0">未分配</option>{props.departments.filter(dept => dept.status === 1 || dept.id === props.account.department_id).map(dept => <option key={dept.id} value={dept.id}>{dept.name}</option>)}</select></div>
                <div><label for="user-status" class="ui-field-label">账号状态</label><select id="user-status" name="status" v-initialValue={props.account.status} class={selectClass}><option value="1">启用</option><option value="0" disabled={props.self}>停用</option></select></div><Button type="submit" busy={props.pending}>保存资料</Button></fieldset></form>
            <form onSubmit={event => void assign(event)}><fieldset disabled={props.pending} class="space-y-3"><legend class="mb-4 text-sm font-semibold">角色与数据范围</legend>
                {props.roles.map(role => <label key={role.id} class="flex items-start gap-3 rounded border border-line p-3"><input type="checkbox" checked={roleIds.value.includes(role.id)} disabled={props.self && role.id === 4} onInput={event => roleIds.value = (event.target as HTMLInputElement).checked ? [...roleIds.value, role.id] : roleIds.value.filter(id => id !== role.id)} class="mt-1 accent-brand" /><span><span class="block text-sm font-medium">{role.name}</span><span class="mt-1 block text-xs leading-5 text-muted">{role.data_scope}</span></span></label>)}
                {roleIds.value.includes(2) && <fieldset class="space-y-2 rounded bg-surface p-3"><legend class="text-xs font-medium">明确管理的部门（至少一个）</legend>{props.departments.filter(dept => dept.status === 1).map(dept => <label key={dept.id} class="flex gap-2 text-sm"><input type="checkbox" checked={managedIds.value.includes(dept.id)} onInput={event => managedIds.value = (event.target as HTMLInputElement).checked ? [...managedIds.value, dept.id] : managedIds.value.filter(id => id !== dept.id)} class="accent-brand" />{dept.name}</label>)}{!props.departments.some(dept => dept.status === 1) && <p class="text-xs text-muted">请先创建启用的部门</p>}</fieldset>}
                <Button type="submit" busy={props.pending} disabled={!roleIds.value.length || (roleIds.value.includes(2) && !managedIds.value.length)}>保存角色并撤销旧会话</Button>
            </fieldset></form>
            <form onSubmit={event => void reset(event)}><fieldset disabled={props.pending || props.self} class="space-y-4"><legend class="mb-4 text-sm font-semibold">重置本地密码</legend><PasswordField label="新密码" name="new_password" required maxlength={128} autocomplete="new-password" /><p class="text-xs leading-6 text-muted">{props.self ? '本人请在账号与安全页面验证当前密码后修改。' : '重置后立即使全部旧会话失效，不会显示或恢复原密码。'}</p><Button variant="secondary" type="submit" busy={props.pending}>确认重置密码</Button></fieldset></form>
        </div>
    </Panel>;
    };
}, { name: 'AccountEditor', inheritAttrs: false, props: ['account', 'departments', 'roles', 'pending', 'self', 'mutate', 'onClose'] });

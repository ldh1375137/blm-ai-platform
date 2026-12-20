import { RefreshCw, Search, UserPlus, Users } from 'lucide-react';
import { useCallback, useEffect, useRef, useState } from 'react';
import type { FormEvent } from 'react';

import { useAuth } from '../auth';
import { Badge, Button, ErrorNotice, Field, PageHeader, Panel, PasswordField } from '../components/ui';
import { api } from '../lib/api';
import type { Department, ManagedUser, Role, UserPage } from '../lib/api';

const selectClass = 'min-h-11 w-full rounded-lg border border-line bg-white px-3 text-sm disabled:bg-surface';

export function AccountsPage() {
    const { user, refresh: refreshIdentity } = useAuth();
    const canManage = user?.permissions?.includes('user:manage') ?? false;
    const [page, setPage] = useState(1);
    const [prefix, setPrefix] = useState('');
    const [departmentFilter, setDepartmentFilter] = useState('');
    const [data, setData] = useState<UserPage | null>(null);
    const [departments, setDepartments] = useState<Department[]>([]);
    const [roles, setRoles] = useState<Role[]>([]);
    const [selectedId, setSelectedId] = useState('');
    const [creating, setCreating] = useState(false);
    const [loading, setLoading] = useState(false);
    const [pending, setPending] = useState(false);
    const [error, setError] = useState<unknown>(null);
    const [success, setSuccess] = useState('');
    const active = useRef<AbortController | null>(null);

    const load = useCallback(async () => {
        active.current?.abort();
        const controller = new AbortController();
        active.current = controller;
        setLoading(true); setError(null);
        try {
            const [users, depts, catalog] = await Promise.all([
                api.users(page, prefix, departmentFilter, controller.signal),
                api.departments(controller.signal), api.roles(controller.signal),
            ]);
            if (controller.signal.aborted) return;
            setData(users); setDepartments(depts); setRoles(catalog);
        } catch (failure) {
            if (!controller.signal.aborted) { setError(failure); setData(null); }
        } finally { if (!controller.signal.aborted) setLoading(false); }
    }, [page, prefix, departmentFilter]);

    useEffect(() => { void load(); return () => active.current?.abort(); }, [load]);

    async function mutate(work: () => Promise<unknown>, message: string, selfChange = false) {
        setPending(true); setError(null); setSuccess('');
        try {
            await work(); setSuccess(message); await load();
            if (selfChange) await refreshIdentity();
        } catch (failure) { setError(failure); } finally { setPending(false); }
    }

    async function create(event: FormEvent<HTMLFormElement>) {
        event.preventDefault();
        const form = event.currentTarget;
        const fields = new FormData(form);
        await mutate(async () => {
            await api.createAccount({ username: String(fields.get('username')),
                display_name: String(fields.get('display_name')), password: String(fields.get('password')) });
            form.reset(); setCreating(false);
        }, '员工账号已创建。可在列表中设置部门与角色。');
        const password = form.elements.namedItem('password');
        if (password instanceof HTMLInputElement) password.value = '';
    }

    function search(event: FormEvent<HTMLFormElement>) {
        event.preventDefault();
        const values = new FormData(event.currentTarget);
        setPrefix(String(values.get('prefix')).trim()); setDepartmentFilter(String(values.get('department'))); setPage(1);
        setSelectedId(''); setSuccess('');
    }

    const selected = data?.items.find(item => item.id === selectedId);
    const roleName = (id: number) => roles.find(role => role.id === id)?.name ?? `角色 ${id}`;
    const departmentName = (id: string) => departments.find(dept => dept.id === id)?.name ?? (id === '0' ? '未分配' : '范围外部门');
    return <>
        <PageHeader eyebrow="PEOPLE & ACCESS" title="员工账号" description={canManage ? '管理团队身份、部门归属与角色，让每一次访问都有清晰边界。' : '查看本人及明确授权部门内的员工资料。'}
            action={<div className="flex gap-2"><Button variant="secondary" disabled={pending} busy={loading} onClick={() => void load()}><RefreshCw size={15} aria-hidden="true" />刷新</Button>
                {canManage && <Button disabled={pending || loading} onClick={() => { setCreating(!creating); setSelectedId(''); }}><UserPlus size={15} aria-hidden="true" />创建账号</Button>}</div>} />
        <div className="mb-5 space-y-3"><ErrorNotice error={error} />{success && <p role="status" className="rounded-lg bg-brand-soft p-4 text-sm text-brand">{success}</p>}</div>
        {creating && canManage && <Panel className="mb-6 p-6"><h2 className="mb-5 text-base font-semibold">创建员工账号</h2>
            <form onSubmit={event => void create(event)}><fieldset disabled={pending} className="grid items-end gap-5 md:grid-cols-2 xl:grid-cols-4">
                <Field label="员工姓名" name="display_name" required maxLength={100} autoComplete="off" />
                <Field label="员工账号" name="username" required minLength={3} maxLength={64} pattern="[a-zA-Z0-9][a-zA-Z0-9_.\-]*" autoComplete="off" />
                <PasswordField label="初始密码" name="password" required minLength={12} maxLength={128} autoComplete="new-password" />
                <Button type="submit" busy={pending}>创建普通员工</Button>
            </fieldset><p className="mt-4 text-xs text-muted">初始密码12～128字符，请通过安全渠道交付。创建账号不会自动获得模型使用权。</p></form>
        </Panel>}
        <Panel>
            <form onSubmit={search} className="border-b border-line p-5"><fieldset disabled={pending || loading} className="flex w-full flex-wrap items-end gap-4">
                <Field label="账号前缀" name="prefix" defaultValue={prefix} maxLength={64} placeholder="输入账号开头" className="min-w-40 flex-1" />
                <div className="min-w-40 flex-1"><label htmlFor="department-filter" className="mb-2 block text-sm font-medium">部门</label><select id="department-filter" name="department" defaultValue={departmentFilter} className={selectClass}><option value="">授权范围内全部</option><option value="0">未分配</option>{departments.map(dept => <option key={dept.id} value={dept.id}>{dept.name}</option>)}</select></div>
                <Button variant="secondary" type="submit"><Search size={15} aria-hidden="true" />查询</Button>
            </fieldset></form>
            <div className="overflow-x-auto"><table className="w-full min-w-[660px] text-left text-sm"><caption className="sr-only">当前授权范围内的员工账号</caption><thead className="bg-surface text-xs text-muted"><tr>{['员工', '账号', '部门', '角色', '状态', ...(canManage ? ['操作'] : [])].map(label => <th key={label} scope="col" className="px-5 py-3 font-medium">{label}</th>)}</tr></thead>
                <tbody>{data?.items.map(item => <tr key={item.id} className="border-t border-line"><td className="px-5 py-4 font-medium">{item.display_name}</td><td className="px-5 py-4 font-mono text-xs">{item.username}</td><td className="px-5 py-4">{departmentName(item.department_id)}</td><td className="max-w-56 px-5 py-4 text-xs leading-6 text-muted">{item.role_ids.map(roleName).join('、') || '未分配'}</td><td className="px-5 py-4"><Badge tone={item.status === 1 ? 'success' : 'warning'}>{item.status === 1 ? '启用' : '停用'}</Badge></td>{canManage && <td className="px-5 py-4"><Button variant="ghost" disabled={pending || loading} onClick={() => { setSelectedId(item.id); setCreating(false); setSuccess(''); }}>管理</Button></td>}</tr>)}</tbody>
            </table></div>
            {!data?.items.length && <div role="status" className="px-6 py-12 text-center text-sm text-muted"><Users size={25} className="mx-auto mb-3" aria-hidden="true" />{loading ? '正在读取员工…' : data ? '当前范围没有匹配的员工' : '暂时无法读取员工，请刷新重试'}</div>}
            <div className="flex flex-wrap items-center justify-between gap-3 border-t border-line p-5 text-xs text-muted"><span>{data ? `共 ${data.total} 人 · 第 ${page} 页` : '等待读取'}</span><div className="flex gap-2"><Button variant="secondary" disabled={pending || loading || page === 1} onClick={() => { setPage(page - 1); setSelectedId(''); }}>上一页</Button><Button variant="secondary" disabled={pending || loading || !data || page * data.page_size >= data.total} onClick={() => { setPage(page + 1); setSelectedId(''); }}>下一页</Button></div></div>
        </Panel>
        {selected && canManage && <AccountEditor key={`${selected.id}-${selected.version}`} account={selected} departments={departments} roles={roles} pending={pending || loading}
            self={selected.id === user?.id} mutate={mutate} onClose={() => setSelectedId('')} />}
    </>;
}

function AccountEditor({ account, departments, roles, pending, self, mutate, onClose }: {
    account: ManagedUser; departments: Department[]; roles: Role[]; pending: boolean; self: boolean;
    mutate: (work: () => Promise<unknown>, message: string, selfChange?: boolean) => Promise<void>; onClose: () => void;
}) {
    const [roleIds, setRoleIds] = useState(account.role_ids);
    const [managedIds, setManagedIds] = useState(account.managed_department_ids);
    async function update(event: FormEvent<HTMLFormElement>) {
        event.preventDefault();
        const fields = new FormData(event.currentTarget);
        const department = String(fields.get('department'));
        await mutate(() => api.updateUser(account.id, { display_name: String(fields.get('display_name')),
            department_id: department, status: Number(fields.get('status')), version: account.version }),
        '员工资料已更新；状态或部门变化后，旧会话需要重新登录。', self);
    }
    async function assign(event: FormEvent<HTMLFormElement>) {
        event.preventDefault();
        await mutate(() => api.assignRoles(account.id, { role_ids: roleIds, managed_department_ids: roleIds.includes(2) ? managedIds : [], version: account.version }),
            '角色与管理范围已更新，该员工的旧会话已失效。', self);
    }
    async function reset(event: FormEvent<HTMLFormElement>) {
        event.preventDefault();
        const form = event.currentTarget;
        const fields = new FormData(form);
        await mutate(() => api.resetPassword(account.id, String(fields.get('new_password')), account.version), '密码已重置，全部旧会话已失效。请通过安全渠道交付新密码。');
        form.reset();
    }
    return <Panel className="mt-6 p-6"><div className="mb-6 flex items-center justify-between gap-3"><div><h2 className="text-lg font-semibold">管理 · {account.display_name}</h2><p className="mt-1 font-mono text-xs text-muted">{account.username}</p></div><Button variant="ghost" disabled={pending} onClick={onClose}>收起</Button></div>
        <div className="grid items-start gap-7 xl:grid-cols-3">
            <form onSubmit={event => void update(event)}><fieldset disabled={pending} className="space-y-4"><legend className="mb-4 text-sm font-semibold">基本资料</legend><Field name="display_name" label="员工姓名" defaultValue={account.display_name} required maxLength={100} />
                <div><label htmlFor="user-department" className="mb-2 block text-sm font-medium">部门归属</label><select id="user-department" name="department" defaultValue={account.department_id} className={selectClass}><option value="0">未分配</option>{departments.filter(dept => dept.status === 1 || dept.id === account.department_id).map(dept => <option key={dept.id} value={dept.id}>{dept.name}</option>)}</select></div>
                <div><label htmlFor="user-status" className="mb-2 block text-sm font-medium">账号状态</label><select id="user-status" name="status" defaultValue={account.status} className={selectClass}><option value="1">启用</option><option value="0" disabled={self}>停用</option></select></div><Button type="submit" busy={pending}>保存资料</Button></fieldset></form>
            <form onSubmit={event => void assign(event)}><fieldset disabled={pending} className="space-y-3"><legend className="mb-4 text-sm font-semibold">角色与数据范围</legend>
                {roles.map(role => <label key={role.id} className="flex items-start gap-3 rounded-lg border border-line p-3"><input type="checkbox" checked={roleIds.includes(role.id)} disabled={self && role.id === 4} onChange={event => setRoleIds(current => event.target.checked ? [...current, role.id] : current.filter(id => id !== role.id))} className="mt-1 accent-brand" /><span><span className="block text-sm font-medium">{role.name}</span><span className="mt-1 block text-xs leading-5 text-muted">{role.data_scope}</span></span></label>)}
                {roleIds.includes(2) && <fieldset className="space-y-2 rounded-lg bg-surface p-3"><legend className="text-xs font-medium">明确管理的部门（至少一个）</legend>{departments.filter(dept => dept.status === 1).map(dept => <label key={dept.id} className="flex gap-2 text-sm"><input type="checkbox" checked={managedIds.includes(dept.id)} onChange={event => setManagedIds(current => event.target.checked ? [...current, dept.id] : current.filter(id => id !== dept.id))} className="accent-brand" />{dept.name}</label>)}{!departments.some(dept => dept.status === 1) && <p className="text-xs text-muted">请先创建启用的部门</p>}</fieldset>}
                <Button type="submit" busy={pending} disabled={!roleIds.length || (roleIds.includes(2) && !managedIds.length)}>保存角色并撤销旧会话</Button>
            </fieldset></form>
            <form onSubmit={event => void reset(event)}><fieldset disabled={pending || self} className="space-y-4"><legend className="mb-4 text-sm font-semibold">重置本地密码</legend><PasswordField label="新密码" name="new_password" required minLength={12} maxLength={128} autoComplete="new-password" /><p className="text-xs leading-6 text-muted">{self ? '本人请在账号与安全页面验证当前密码后修改。' : '重置后立即使全部旧会话失效，不会显示或恢复原密码。'}</p><Button variant="secondary" type="submit" busy={pending}>确认重置密码</Button></fieldset></form>
        </div>
    </Panel>;
}

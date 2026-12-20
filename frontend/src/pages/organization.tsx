import { Building2, RefreshCw, ShieldCheck } from 'lucide-react';
import { useCallback, useEffect, useRef, useState } from 'react';
import type { FormEvent } from 'react';

import { useAuth } from '../auth';
import { Badge, Button, ErrorNotice, Field, PageHeader, Panel } from '../components/ui';
import { api } from '../lib/api';
import type { Department, Role } from '../lib/api';

const permissionNames: Record<string, string> = {
    'user:read': '查看范围内员工', 'user:manage': '维护员工账号', 'department:read': '查看范围内部门',
    'department:manage': '维护部门', 'role:assign': '分配角色', 'model:manage': '模型接入管理', 'audit:read': '查看身份管理审计',
};

export function OrganizationPage() {
    const { user } = useAuth();
    const canManage = user?.permissions?.includes('department:manage') ?? false;
    const [departments, setDepartments] = useState<Department[]>([]);
    const [roles, setRoles] = useState<Role[]>([]);
    const [loading, setLoading] = useState(false);
    const [pending, setPending] = useState(false);
    const [error, setError] = useState<unknown>(null);
    const [success, setSuccess] = useState('');
    const active = useRef<AbortController | null>(null);
    const load = useCallback(async () => {
        active.current?.abort();
        const controller = new AbortController(); active.current = controller;
        setLoading(true); setError(null);
        try {
            const [depts, catalog] = await Promise.all([api.departments(controller.signal), api.roles(controller.signal)]);
            if (!controller.signal.aborted) { setDepartments(depts); setRoles(catalog); }
        } catch (failure) {
            if (!controller.signal.aborted) { setError(failure); setDepartments([]); setRoles([]); }
        } finally { if (!controller.signal.aborted) setLoading(false); }
    }, []);
    useEffect(() => { void load(); return () => active.current?.abort(); }, [load]);
    async function mutate(work: () => Promise<unknown>, message: string) {
        setPending(true); setSuccess(''); setError(null);
        try { await work(); setSuccess(message); await load(); }
        catch (failure) { setError(failure); } finally { setPending(false); }
    }
    async function create(event: FormEvent<HTMLFormElement>) {
        event.preventDefault();
        const form = event.currentTarget;
        const name = String(new FormData(form).get('name'));
        await mutate(async () => { await api.createDepartment(name); form.reset(); }, '部门已创建。');
    }
    return <>
        <PageHeader eyebrow="ORGANIZATION & ROLES" title="部门与角色" description="维护团队归属，明确每种角色能够执行的操作与数据范围。"
            action={<Button variant="secondary" busy={loading} disabled={pending} onClick={() => void load()}><RefreshCw size={15} aria-hidden="true" />刷新</Button>} />
        <div className="mb-5 space-y-3"><ErrorNotice error={error} />{success && <p role="status" className="rounded-lg bg-brand-soft p-4 text-sm text-brand">{success}</p>}</div>
        <Panel className="mb-7 p-6"><h2 className="mb-5 flex items-center gap-2 text-base font-semibold"><Building2 size={19} className="text-brand" aria-hidden="true" />部门目录</h2>
            {canManage && <form onSubmit={event => void create(event)} className="mb-6"><fieldset disabled={pending || loading} className="flex flex-wrap items-end gap-4"><Field label="新部门名称" name="name" required maxLength={100} className="min-w-48 flex-1" placeholder="例如：运营部" /><Button type="submit" busy={pending}>创建部门</Button></fieldset></form>}
            <p className="mb-5 text-xs leading-6 text-muted">当前按平级部门管理。部门负责人只获得明确分配的部门范围；停用前须移出员工并解除负责人范围。</p>
            <div className="space-y-3">{departments.map(department => <DepartmentRow key={`${department.id}-${department.version}`} department={department} canManage={canManage} pending={pending || loading} mutate={mutate} />)}</div>
            {!departments.length && <p role="status" className="py-7 text-center text-sm text-muted">{loading ? '正在读取部门…' : error ? '部门读取失败，请刷新重试' : '当前范围暂无部门'}</p>}
        </Panel>
        <h2 className="mb-4 flex items-center gap-2 text-base font-semibold"><ShieldCheck size={19} className="text-brand" aria-hidden="true" />内置角色</h2>
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">{roles.map(role => <Panel key={role.id} className="p-5"><h3 className="text-sm font-semibold">{role.name}</h3><p className="mt-3 text-xs leading-6 text-muted">范围：{role.data_scope}</p><div className="mt-4 flex flex-wrap gap-2">{role.permissions.map(permission => <Badge key={permission}>{permissionNames[permission] ?? permission}</Badge>)}</div></Panel>)}</div>
        <p className="mt-5 text-xs leading-6 text-muted">角色在员工账号页分配，可兼任。资源管理员的资源ACL、模型使用审批与预算后续单独接入；任何管理角色都不自动获得聊天正文读取权。</p>
    </>;
}

function DepartmentRow({ department, canManage, pending, mutate }: {
    department: Department; canManage: boolean; pending: boolean;
    mutate: (work: () => Promise<unknown>, message: string) => Promise<void>;
}) {
    async function submit(event: FormEvent<HTMLFormElement>) {
        event.preventDefault();
        const values = new FormData(event.currentTarget);
        await mutate(() => api.updateDepartment(department.id, { name: String(values.get('name')),
            status: Number(values.get('status')), version: department.version }), '部门已更新。');
    }
    if (!canManage) return <div className="flex items-center justify-between rounded-lg border border-line p-4"><span className="text-sm">{department.name}</span><Badge tone={department.status === 1 ? 'success' : 'warning'}>{department.status === 1 ? '启用' : '停用'}</Badge></div>;
    return <form onSubmit={event => void submit(event)} className="rounded-lg border border-line p-4"><fieldset disabled={pending} className="flex flex-wrap items-end gap-4">
        <Field label="部门名称" name="name" defaultValue={department.name} required maxLength={100} className="min-w-40 flex-1" />
        <div><label htmlFor={`status-${department.id}`} className="mb-2 block text-sm font-medium">状态</label><select id={`status-${department.id}`} name="status" defaultValue={department.status} className="min-h-11 rounded-lg border border-line bg-white px-3 text-sm"><option value="1">启用</option><option value="0">停用</option></select></div>
        <Button type="submit" variant="secondary" busy={pending}>保存</Button>
    </fieldset></form>;
}

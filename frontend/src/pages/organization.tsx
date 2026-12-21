import { Building2, RefreshCw } from 'lucide-react';
import { useCallback, useEffect, useRef, useState } from 'react';
import type { FormEvent } from 'react';

import { useAuth } from '../auth';
import { Badge, Button, ErrorNotice, Field, PageHeader, Panel, Modal } from '../components/ui';
import { api } from '../lib/api';
import type { Department } from '../lib/api';

export function OrganizationPage() {
    const { user } = useAuth();
    const canManage = user?.permissions?.includes('department:manage') ?? false;
    const [departments, setDepartments] = useState<Department[]>([]);
    const [loading, setLoading] = useState(false);
    const [pending, setPending] = useState(false);
    const [error, setError] = useState<unknown>(null);
    const [success, setSuccess] = useState('');
    const [creating, setCreating] = useState(false);
    const active = useRef<AbortController | null>(null);
    const load = useCallback(async () => {
        active.current?.abort();
        const controller = new AbortController(); active.current = controller;
        setLoading(true); setError(null);
        try {
            const depts = await api.departments(controller.signal);
            if (!controller.signal.aborted) { setDepartments(depts); }
        } catch (failure) {
            if (!controller.signal.aborted) { setError(failure); setDepartments([]); }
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
        await mutate(async () => { await api.createDepartment(name); form.reset(); setCreating(false); }, '部门已创建。');
    }
    return <>
        <PageHeader eyebrow="DEPARTMENTS" title="部门管理" description="维护部门目录与团队归属，角色权限请在角色管理中配置。"
            action={<Button variant="secondary" busy={loading} disabled={pending} onClick={() => void load()}><RefreshCw size={15} aria-hidden="true" />刷新</Button>} />
        <div className="mb-5 space-y-3"><ErrorNotice error={error} />{success && <p role="status" className="rounded bg-brand-soft p-4 text-sm text-brand">{success}</p>}</div>
        <Panel className="mb-4 p-4"><h2 className="mb-5 flex items-center gap-2 text-base font-semibold"><Building2 size={19} className="text-brand" aria-hidden="true" />部门目录</h2>
            {canManage && <Button className="mb-4" disabled={pending || loading} onClick={() => setCreating(true)}>创建部门</Button>}
            {creating && canManage && <Modal title="创建部门" busy={pending} error={error} onClose={() => setCreating(false)}><form onSubmit={event => void create(event)} className="mb-4"><fieldset disabled={pending || loading} className="flex flex-wrap items-end gap-4"><Field label="新部门名称" name="name" required maxLength={100} className="min-w-48 flex-1" placeholder="例如：运营部" /><Button type="submit" busy={pending}>创建部门</Button></fieldset></form></Modal>}
            <p className="mb-5 text-xs leading-6 text-muted">当前按平级部门管理。部门负责人只获得明确分配的部门范围；停用前须移出员工并解除负责人范围。</p>
            <div className="space-y-3">{departments.map(department => <DepartmentRow key={`${department.id}-${department.version}`} department={department} canManage={canManage} pending={pending || loading} mutate={mutate} error={error} />)}</div>
            {!departments.length && <p role="status" className="py-7 text-center text-sm text-muted">{loading ? '正在读取部门…' : error ? '部门读取失败，请刷新重试' : '当前范围暂无部门'}</p>}
        </Panel>

    </>;
}

function DepartmentRow({ department, canManage, pending, mutate, error }: {
    department: Department; canManage: boolean; pending: boolean; error: unknown;
    mutate: (work: () => Promise<unknown>, message: string) => Promise<void>;
}) {
    const [editing, setEditing] = useState(false);
    async function submit(event: FormEvent<HTMLFormElement>) {
        event.preventDefault();
        const values = new FormData(event.currentTarget);
        await mutate(() => api.updateDepartment(department.id, { name: String(values.get('name')),
            status: Number(values.get('status')), version: department.version }), '部门已更新。');
    }
    if (!canManage) return <div className="flex items-center justify-between rounded border border-line p-4"><span className="text-sm">{department.name}</span><Badge tone={department.status === 1 ? 'success' : 'warning'}>{department.status === 1 ? '启用' : '停用'}</Badge></div>;
    return <><div className="flex items-center justify-between rounded border border-line p-4"><span>{department.name}</span><div className="flex items-center gap-3"><Badge tone={department.status === 1 ? 'success' : 'warning'}>{department.status === 1 ? '启用' : '停用'}</Badge><Button variant="ghost" disabled={pending} onClick={() => setEditing(true)}>编辑</Button></div></div>{editing && <Modal title={`编辑部门 · ${department.name}`} busy={pending} error={error} onClose={() => setEditing(false)}><form onSubmit={event => void submit(event)} className="rounded border border-line p-4"><fieldset disabled={pending} className="flex flex-wrap items-end gap-4">
        <Field label="部门名称" name="name" defaultValue={department.name} required maxLength={100} className="min-w-40 flex-1" />
        <div><label htmlFor={`status-${department.id}`} className="ui-field-label">状态</label><select id={`status-${department.id}`} name="status" defaultValue={department.status} className="ui-select"><option value="1">启用</option><option value="0">停用</option></select></div>
        <Button type="submit" variant="secondary" busy={pending}>保存</Button>
    </fieldset></form></Modal>}</>;
}

import { useCallback, useEffect, useState } from 'react';
import type { FormEvent, ReactNode } from 'react';
import { useAuth } from '../auth';
import { Badge, Button, ErrorNotice, Field, Modal, PageHeader, Panel } from '../components/ui';
import { systemRead, systemSave } from '../lib/api';
import type { DictionaryItem, DictionaryType, SystemCatalog, SystemMenu, SystemRole } from '../lib/api';

function useConfiguration<T>(path: string, allowed: boolean) {
    const [data, setData] = useState<T[]>([]);
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState<unknown>(null);
    const [revision, setRevision] = useState(0);
    const reload = useCallback(() => setRevision(value => value + 1), []);
    useEffect(() => {
        if (!allowed) return;
        const controller = new AbortController(); setLoading(true); setError(null);
        systemRead<T[]>(path, controller.signal).then(value => { if (!controller.signal.aborted) setData(value); })
            .catch(failure => { if (!controller.signal.aborted) setError(failure); })
            .finally(() => { if (!controller.signal.aborted) setLoading(false); });
        return () => controller.abort();
    }, [path, allowed, revision]);
    return { data, loading, error, reload };
}

function ConfigTable({ columns, children, empty, loading }: { columns: string[]; children: ReactNode; empty: boolean; loading: boolean }) {
    return <Panel><div className="table-scroll"><table className="ui-table min-w-[760px]"><thead><tr>{columns.map(name => <th key={name}>{name}</th>)}</tr></thead><tbody>{children}{empty && <tr><td colSpan={columns.length} className="text-center">{loading ? '正在加载…' : '暂无数据'}</td></tr>}</tbody></table></div></Panel>;
}

function Status({ value }: { value: number }) { return <Badge tone={value === 1 ? 'success' : 'neutral'}>{value === 1 ? '启用' : '停用'}</Badge>; }
function StatusField({ value = 1, disabled = false }: { value?: number; disabled?: boolean }) {
    return <label className="block"><span className="ui-field-label">状态</span><select name="status" defaultValue={value} disabled={disabled} className="ui-select"><option value="1">启用</option><option value="0">停用</option></select>{disabled && <input type="hidden" name="status" value={value} />}</label>;
}

export function RolesPage() {
    const { user, forgetSession } = useAuth();
    const allowed = user?.permissions.includes('system:role:manage') ?? false;
    const list = useConfiguration<SystemRole>('roles', allowed);
    const [menus, setMenus] = useState<SystemMenu[]>([]);
    const [catalog, setCatalog] = useState<SystemCatalog | null>(null);
    const [editing, setEditing] = useState<{ item?: SystemRole; detail?: boolean } | null>(null);
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState<unknown>(null);
    useEffect(() => {
        if (!allowed) return;
        const controller = new AbortController();
        Promise.all([systemRead<SystemMenu[]>('menus', controller.signal), systemRead<SystemCatalog>('catalog', controller.signal)])
            .then(([items, options]) => { if (!controller.signal.aborted) { setMenus(items); setCatalog(options); } })
            .catch(failure => { if (!controller.signal.aborted) setError(failure); });
        return () => controller.abort();
    }, [allowed]);
    async function save(event: FormEvent<HTMLFormElement>) {
        event.preventDefault(); if (!editing) return;
        const values = new FormData(event.currentTarget); setBusy(true); setError(null);
        const item = editing.item;
        try {
            await systemSave('roles', { name: String(values.get('name')), code: String(values.get('code')),
                status: Number(values.get('status')), remark: String(values.get('remark')), version: item?.version ?? 0,
                permissions: item?.id === 4 ? catalog!.permissions.map(permission => permission.code) : values.getAll('permissions').map(String),
                menu_ids: values.getAll('menu_ids').map(String) }, item?.id);
            setEditing(null); list.reload(); window.dispatchEvent(new Event('blm:navigation-changed'));
            if (item && user?.role_ids.includes(item.id)) forgetSession();
        } catch (failure) { setError(failure); } finally { setBusy(false); }
    }
    if (!allowed) return <Panel className="p-4">没有角色管理权限。</Panel>;
    return <>
        <PageHeader eyebrow="SYSTEM" title="角色管理" description="配置角色名称、启停、菜单和已实现的操作权限；自定义角色数据范围为本人，模型调用仍需审批。" action={<div className="flex gap-2"><Button variant="secondary" busy={list.loading} onClick={list.reload}>刷新</Button><Button disabled={!catalog || list.loading} onClick={() => { setError(null); setEditing({}); }}>新增角色</Button></div>} />
        <ErrorNotice error={list.error || (!editing && error)} />
        <ConfigTable columns={['序号', '角色名称', '角色编码', '类型', '权限数', '状态', '操作']} empty={!list.data.length} loading={list.loading}>{list.data.map((item, index) => <tr key={item.id}><td>{index + 1}</td><td>{item.name}</td><td>{item.code}</td><td>{item.builtin ? '内置角色' : '自定义角色'}</td><td>{item.permissions.length}</td><td><Status value={item.status} /></td><td><Button variant="ghost" disabled={!catalog} onClick={() => { setError(null); setEditing({ item, detail: true }); }}>详情</Button><Button variant="ghost" disabled={!catalog} onClick={() => { setError(null); setEditing({ item }); }}>编辑</Button></td></tr>)}</ConfigTable>
        {editing && catalog && <Modal title={editing.detail ? '角色详情' : editing.item ? '编辑角色' : '新增角色'} busy={busy} error={error} onClose={() => setEditing(null)}><form onSubmit={event => void save(event)}><fieldset disabled={busy || editing.detail} className="space-y-4">
            <div className="grid gap-4 md:grid-cols-2"><Field label="角色名称" name="name" required maxLength={100} defaultValue={editing.item?.name} /><Field label="角色编码" name="code" required pattern="[a-z][a-z0-9_]*" minLength={3} maxLength={64} readOnly={!!editing.item} defaultValue={editing.item?.code} /><StatusField value={editing.item?.status} disabled={editing.item?.builtin} /><Field label="说明" name="remark" maxLength={1000} defaultValue={editing.item?.remark} /></div>
            <fieldset className="rounded border border-line p-4"><legend className="text-sm font-medium">操作权限</legend><div className="grid gap-3 md:grid-cols-2">{catalog.permissions.map(permission => <label key={permission.code} className="flex gap-2 text-sm"><input type="checkbox" name="permissions" value={permission.code} defaultChecked={editing.item?.permissions.includes(permission.code)} disabled={editing.item?.id === 4 || permission.admin_only} />{permission.name}{permission.admin_only && <span className="text-muted">（平台管理员）</span>}</label>)}</div></fieldset>
            <fieldset className="rounded border border-line p-4"><legend className="text-sm font-medium">页面菜单</legend><p className="mb-3 text-xs text-muted">目录随子菜单自动显示；工作台必须保留。平台管理员始终可见全部启用菜单，页面显示不替代后端权限。</p><div className="grid gap-3 md:grid-cols-2">{menus.filter(menu => menu.kind === 2).map(menu => <label key={menu.id} className="flex gap-2 text-sm"><input type="checkbox" name="menu_ids" value={menu.id} defaultChecked={menu.path === '/' || editing.item?.menu_ids.includes(menu.id)} />{menus.find(parent => parent.id === menu.parent_id)?.name} / {menu.name}</label>)}</div></fieldset>
            <p className="text-xs text-muted">修改角色将撤销所有关联用户的旧会话；修改本人所属角色后需重新登录。内置角色不可停用，编码不能修改。</p>
            {!editing.detail && <Button type="submit" busy={busy}>保存角色</Button>}
        </fieldset></form></Modal>}
    </>;
}

export function MenusPage() {
    const { user } = useAuth();
    const allowed = user?.permissions.includes('system:menu:manage') ?? false;
    const list = useConfiguration<SystemMenu>('menus', allowed);
    const [catalog, setCatalog] = useState<SystemCatalog | null>(null);
    const [editing, setEditing] = useState<{ item?: SystemMenu; detail?: boolean } | null>(null);
    const [kind, setKind] = useState<1 | 2>(2);
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState<unknown>(null);
    useEffect(() => {
        if (!allowed) return;
        const controller = new AbortController();
        systemRead<SystemCatalog>('catalog', controller.signal).then(value => { if (!controller.signal.aborted) setCatalog(value); }).catch(failure => { if (!controller.signal.aborted) setError(failure); });
        return () => controller.abort();
    }, [allowed]);
    function open(item?: SystemMenu, detail = false) { setError(null); setKind(item?.kind ?? 2); setEditing({ item, detail }); }
    async function save(event: FormEvent<HTMLFormElement>) {
        event.preventDefault(); if (!editing) return;
        const values = new FormData(event.currentTarget); setBusy(true); setError(null);
        try {
            await systemSave('menus', { name: String(values.get('name')), parent_id: String(values.get('parent_id')), kind,
                path: kind === 1 ? '' : String(values.get('path')), icon: String(values.get('icon')),
                sort_order: Number(values.get('sort_order')), visible: Number(values.get('visible')),
                status: Number(values.get('status')), version: editing.item?.version ?? 0 }, editing.item?.id);
            setEditing(null); list.reload(); window.dispatchEvent(new Event('blm:navigation-changed'));
        } catch (failure) { setError(failure); } finally { setBusy(false); }
    }
    function rows(parent = '0', depth = 0): ReactNode {
        return list.data.filter(item => item.parent_id === parent).flatMap(item => [<tr key={item.id}><td style={{ paddingLeft: 16 + depth * 22 }}>{item.name}</td><td>{item.kind === 1 ? '目录' : '页面'}</td><td>{item.path || '—'}</td><td>{item.icon}</td><td>{item.sort_order}</td><td>{item.visible === 1 ? '显示' : '隐藏'}</td><td><Status value={item.status} /></td><td><Button variant="ghost" disabled={!catalog} onClick={() => open(item, true)}>详情</Button><Button variant="ghost" disabled={!catalog} onClick={() => open(item)}>编辑</Button></td></tr>, rows(item.id, depth + 1)]);
    }
    if (!allowed) return <Panel className="p-4">没有菜单管理权限。</Panel>;
    return <>
        <PageHeader eyebrow="SYSTEM" title="菜单管理" description="配置左侧目录树、名称、顺序、图标及可见性；仅能绑定已实现页面，不支持任意脚本或外部地址。" action={<div className="flex gap-2"><Button variant="secondary" busy={list.loading} onClick={list.reload}>刷新</Button><Button disabled={!catalog} onClick={() => open()}>新增菜单</Button></div>} />
        <ErrorNotice error={list.error || (!editing && error)} /><ConfigTable columns={['菜单名称', '类型', '路由', '图标', '顺序', '显示', '状态', '操作']} empty={!list.data.length} loading={list.loading}>{rows()}</ConfigTable>
        {editing && catalog && <Modal title={editing.detail ? '菜单详情' : editing.item ? '编辑菜单' : '新增菜单'} busy={busy} error={error} onClose={() => setEditing(null)}><form onSubmit={event => void save(event)}><fieldset disabled={busy || editing.detail} className="grid gap-4 md:grid-cols-2">
            <Field label="菜单名称" name="name" required maxLength={100} defaultValue={editing.item?.name} />
            <label><span className="ui-field-label">上级目录</span><select className="ui-select" name="parent_id" defaultValue={editing.item?.parent_id ?? '0'}><option value="0">根目录</option>{list.data.filter(item => item.kind === 1 && item.id !== editing.item?.id).map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label>
            <label><span className="ui-field-label">菜单类型</span><select className="ui-select" value={kind} onChange={event => setKind(Number(event.target.value) as 1 | 2)}><option value="1">目录</option><option value="2">页面</option></select></label>
            {kind === 2 && <label><span className="ui-field-label">页面路由</span><select className="ui-select" name="path" required defaultValue={editing.item?.path ?? ''}><option value="" disabled>请选择已实现页面</option>{Object.keys(catalog.routes).map(path => <option key={path} value={path}>{path}</option>)}</select></label>}
            <label><span className="ui-field-label">图标</span><select className="ui-select" name="icon" defaultValue={editing.item?.icon ?? 'menu'}>{catalog.icons.map(icon => <option key={icon} value={icon}>{icon}</option>)}</select></label><Field label="显示顺序" name="sort_order" type="number" min={0} max={100000} required defaultValue={editing.item?.sort_order ?? 0} />
            <label><span className="ui-field-label">可见性</span><select className="ui-select" name="visible" defaultValue={editing.item?.visible ?? 1}><option value="1">显示</option><option value="0">隐藏</option></select></label><StatusField value={editing.item?.status} />
            <p className="text-xs text-muted md:col-span-2">父目录隐藏或停用后，全部后代不显示。工作台和角色、菜单管理入口受保护。新增页面后需为普通角色配置菜单授权。</p>{!editing.detail && <div><Button type="submit" busy={busy}>保存菜单</Button></div>}
        </fieldset></form></Modal>}
    </>;
}

export function DictionariesPage() {
    const { user } = useAuth();
    const allowed = user?.permissions.includes('system:dict:manage') ?? false;
    const list = useConfiguration<DictionaryType>('dictionary-types', allowed);
    const [editing, setEditing] = useState<{ item?: DictionaryType; detail?: boolean } | null>(null);
    const [selected, setSelected] = useState<DictionaryType | null>(null);
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState<unknown>(null);
    async function save(event: FormEvent<HTMLFormElement>) {
        event.preventDefault(); if (!editing) return;
        const values = new FormData(event.currentTarget); setBusy(true); setError(null);
        try { await systemSave('dictionary-types', { name: String(values.get('name')), code: String(values.get('code')), status: Number(values.get('status')), remark: String(values.get('remark')), version: editing.item?.version ?? 0 }, editing.item?.id); setEditing(null); list.reload(); }
        catch (failure) { setError(failure); } finally { setBusy(false); }
    }
    if (!allowed) return <Panel className="p-4">没有字典管理权限。</Panel>;
    return <>
        <PageHeader eyebrow="SYSTEM" title="字典管理" description="管理字典类型和整数值选项；启停不改历史含义，业务模块须明确接入字典，不替换固定权限和状态机。" action={<div className="flex gap-2"><Button variant="secondary" busy={list.loading} onClick={list.reload}>刷新</Button><Button onClick={() => { setError(null); setEditing({}); }}>新增字典</Button></div>} />
        <ErrorNotice error={list.error || (!editing && error)} /><ConfigTable columns={['序号', '字典名称', '字典编码', '说明', '状态', '操作']} empty={!list.data.length} loading={list.loading}>{list.data.map((item, index) => <tr key={item.id}><td>{index + 1}</td><td>{item.name}</td><td>{item.code}</td><td>{item.remark || '—'}</td><td><Status value={item.status} /></td><td><Button variant="ghost" onClick={() => { setError(null); setEditing({ item, detail: true }); }}>详情</Button><Button variant="ghost" onClick={() => { setError(null); setEditing({ item }); }}>编辑</Button><Button variant="ghost" onClick={() => setSelected(item)}>字典项</Button></td></tr>)}</ConfigTable>
        {editing && <Modal title={editing.detail ? '字典详情' : editing.item ? '编辑字典' : '新增字典'} busy={busy} error={error} onClose={() => setEditing(null)}><form onSubmit={event => void save(event)}><fieldset disabled={busy || editing.detail} className="grid gap-4 md:grid-cols-2"><Field label="字典名称" name="name" required maxLength={100} defaultValue={editing.item?.name} /><Field label="字典编码" name="code" required minLength={3} maxLength={64} pattern="[a-z][a-z0-9_]*" readOnly={!!editing.item} defaultValue={editing.item?.code} /><StatusField value={editing.item?.status} /><Field label="说明" name="remark" maxLength={1000} defaultValue={editing.item?.remark} />{!editing.detail && <div><Button type="submit" busy={busy}>保存字典</Button></div>}</fieldset></form></Modal>}
        {selected && <DictionaryItems type={selected} onClose={() => setSelected(null)} />}
    </>;
}

function DictionaryItems({ type, onClose }: { type: DictionaryType; onClose: () => void }) {
    const list = useConfiguration<DictionaryItem>(`dictionary-types/${type.id}/items`, true);
    const [editing, setEditing] = useState<{ item?: DictionaryItem; detail?: boolean } | null>(null);
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState<unknown>(null);
    async function save(event: FormEvent<HTMLFormElement>) {
        event.preventDefault(); if (!editing) return;
        const values = new FormData(event.currentTarget); setBusy(true); setError(null);
        try { await systemSave(`dictionary-types/${type.id}/items`, { label: String(values.get('label')), value: Number(values.get('value')), sort_order: Number(values.get('sort_order')), status: Number(values.get('status')), remark: String(values.get('remark')), version: editing.item?.version ?? 0 }, editing.item?.id); setEditing(null); list.reload(); }
        catch (failure) { setError(failure); } finally { setBusy(false); }
    }
    return <><Modal title={`字典项 · ${type.name}`} busy={busy} error={list.error} onClose={onClose}><div className="mb-3 flex justify-between"><span className="text-sm text-muted">{type.code} · 数字值0保留为未设置</span><Button disabled={list.loading} onClick={() => { setError(null); setEditing({}); }}>新增字典项</Button></div><ConfigTable columns={['名称', '数字值', '顺序', '状态', '操作']} empty={!list.data.length} loading={list.loading}>{list.data.map(item => <tr key={item.id}><td>{item.label}</td><td>{item.value}</td><td>{item.sort_order}</td><td><Status value={item.status} /></td><td><Button variant="ghost" onClick={() => { setError(null); setEditing({ item, detail: true }); }}>详情</Button><Button variant="ghost" onClick={() => { setError(null); setEditing({ item }); }}>编辑</Button></td></tr>)}</ConfigTable></Modal>
        {editing && <Modal title={editing.detail ? '字典项详情' : editing.item ? '编辑字典项' : '新增字典项'} busy={busy} error={error} onClose={() => setEditing(null)}><form onSubmit={event => void save(event)}><fieldset disabled={busy || editing.detail} className="grid gap-4 md:grid-cols-2"><Field label="选项名称" name="label" required maxLength={100} defaultValue={editing.item?.label} /><Field label="数字值" name="value" type="number" required min={1} max={2147483647} readOnly={!!editing.item} defaultValue={editing.item?.value} /><Field label="显示顺序" name="sort_order" type="number" min={0} max={100000} required defaultValue={editing.item?.sort_order ?? 0} /><StatusField value={editing.item?.status} /><Field label="说明" name="remark" maxLength={1000} defaultValue={editing.item?.remark} />{!editing.detail && <div><Button type="submit" busy={busy}>保存字典项</Button></div>}</fieldset></form></Modal>}</>;
}

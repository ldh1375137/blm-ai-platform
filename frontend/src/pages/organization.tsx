import { computed, defineComponent, onBeforeUnmount, onMounted, ref, shallowRef, toRefs } from 'vue';
import { Building2, RefreshCw } from '@lucide/vue';

import { useAuth } from '../auth';
import { Badge, Button, ErrorNotice, Field, PageHeader, Panel, Modal } from '../components/ui';
import { api } from '../lib/api';
import type { Department } from '../lib/api';

export const OrganizationPage = defineComponent(() => {
    const { user } = toRefs(useAuth());
    const canManage = computed(() => user.value?.permissions?.includes('department:manage') ?? false);
    const departments = ref<Department[]>([]);
    const loading = ref(false);
    const pending = ref(false);
    const error = ref<unknown>(null);
    const success = ref('');
    const creating = ref(false);
    const active = shallowRef<AbortController | null>(null);
    const load = async () => {
        active.value?.abort();
        const controller = new AbortController(); active.value = controller;
        loading.value = true; error.value = null;
        try {
            const depts = await api.departments(controller.signal);
            if (!controller.signal.aborted) { departments.value = depts; }
        } catch (failure) {
            if (!controller.signal.aborted) { error.value = failure; departments.value = []; }
        } finally { if (!controller.signal.aborted) loading.value = false; }
    };
    onMounted(() => { void load(); });
    onBeforeUnmount(() => active.value?.abort());
    async function mutate(work: () => Promise<unknown>, message: string) {
        pending.value = true; success.value = ''; error.value = null;
        try { await work(); success.value = message; await load(); }
        catch (failure) { error.value = failure; } finally { pending.value = false; }
    }
    async function create(event: SubmitEvent) {
        event.preventDefault();
        const form = (event.currentTarget as HTMLFormElement);
        const name = String(new FormData(form).get('name'));
        await mutate(async () => { await api.createDepartment(name); form.reset(); creating.value = false; }, '部门已创建。');
    }
    return () => {
        return <>
        <PageHeader eyebrow="DEPARTMENTS" title="部门管理" description="维护部门目录与团队归属，角色权限请在角色管理中配置。"
            action={<Button variant="secondary" busy={loading.value} disabled={pending.value} onClick={() => void load()}><RefreshCw size={15} aria-hidden="true" />刷新</Button>} />
        <div class="mb-5 space-y-3"><ErrorNotice error={error.value} />{success.value && <p role="status" class="rounded bg-brand-soft p-4 text-sm text-brand">{success.value}</p>}</div>
        <Panel class="mb-4 p-4"><h2 class="mb-5 flex items-center gap-2 text-base font-semibold"><Building2 size={19} class="text-brand" aria-hidden="true" />部门目录</h2>
            {canManage.value && <Button class="mb-4" disabled={pending.value || loading.value} onClick={() => creating.value = true}>创建部门</Button>}
            {creating.value && canManage.value && <Modal title="创建部门" busy={pending.value} error={error.value} onClose={() => creating.value = false}><form onSubmit={event => void create(event)} class="mb-4"><fieldset disabled={pending.value || loading.value} class="flex flex-wrap items-end gap-4"><Field label="新部门名称" name="name" required maxlength={100} class="min-w-48 flex-1" placeholder="例如：运营部" /><Button type="submit" busy={pending.value}>创建部门</Button></fieldset></form></Modal>}
            <p class="mb-5 text-xs leading-6 text-muted">当前按平级部门管理。部门负责人只获得明确分配的部门范围；停用前须移出员工并解除负责人范围。</p>
            <div class="space-y-3">{departments.value.map(department => <DepartmentRow key={`${department.id}-${department.version}`} department={department} canManage={canManage.value} pending={pending.value || loading.value} mutate={mutate} error={error.value} />)}</div>
            {!departments.value.length && <p role="status" class="py-7 text-center text-sm text-muted">{loading.value ? '正在读取部门…' : error.value ? '部门读取失败，请刷新重试' : '当前范围暂无部门'}</p>}
        </Panel>

    </>;
    };
}, { name: 'OrganizationPage', inheritAttrs: false });

const DepartmentRow = defineComponent((props: {
    department: Department; canManage: boolean; pending: boolean; error: unknown;
    mutate: (work: () => Promise<unknown>, message: string) => Promise<void>;
}) => {
    const editing = ref(false);
    async function submit(event: SubmitEvent) {
        event.preventDefault();
        const values = new FormData((event.currentTarget as HTMLFormElement));
        await props.mutate(() => api.updateDepartment(props.department.id, { name: String(values.get('name')),
            status: Number(values.get('status')), version: props.department.version }), '部门已更新。');
    }
    return () => {
        if (!props.canManage) return <div class="flex items-center justify-between rounded border border-line p-4"><span class="text-sm">{props.department.name}</span><Badge tone={props.department.status === 1 ? 'success' : 'warning'}>{props.department.status === 1 ? '启用' : '停用'}</Badge></div>;
        return <><div class="flex items-center justify-between rounded border border-line p-4"><span>{props.department.name}</span><div class="flex items-center gap-3"><Badge tone={props.department.status === 1 ? 'success' : 'warning'}>{props.department.status === 1 ? '启用' : '停用'}</Badge><Button variant="ghost" disabled={props.pending} onClick={() => editing.value = true}>编辑</Button></div></div>{editing.value && <Modal title={`编辑部门 · ${props.department.name}`} busy={props.pending} error={props.error} onClose={() => editing.value = false}><form onSubmit={event => void submit(event)} class="rounded border border-line p-4"><fieldset disabled={props.pending} class="flex flex-wrap items-end gap-4">
        <Field label="部门名称" name="name" defaultValue={props.department.name} required maxlength={100} class="min-w-40 flex-1" />
        <div><label for={`status-${props.department.id}`} class="ui-field-label">状态</label><select id={`status-${props.department.id}`} name="status" v-initialValue={props.department.status} class="ui-select"><option value="1">启用</option><option value="0">停用</option></select></div>
        <Button type="submit" variant="secondary" busy={props.pending}>保存</Button>
    </fieldset></form></Modal>}</>;
    };
}, { name: 'DepartmentRow', inheritAttrs: false, props: ['department', 'canManage', 'pending', 'mutate', 'error'] });

import { computed, defineComponent, onBeforeUnmount, onMounted, ref, shallowRef } from 'vue';
import { Building2, RefreshCw } from '@lucide/vue';

import { Badge, Button, ErrorNotice, PageHeader, Panel } from '../components/ui';
import { FeishuDirectorySync } from '../components/feishu-directory-sync';
import { api } from '../lib/api';
import type { Department } from '../lib/api';

export const OrganizationPage = defineComponent(() => {
    const departments = ref<Department[]>([]);
    const loading = ref(false);
    const error = ref<unknown>(null);
    const active = shallowRef<AbortController | null>(null);
    const ordered = computed(() => {
        const ids = new Set(departments.value.map(department => department.id));
        const children = new Map<string, Department[]>();
        for (const department of departments.value) {
            const parent = ids.has(department.parent_id) ? department.parent_id : '0';
            children.set(parent, [...(children.get(parent) ?? []), department]);
        }
        const pending = (children.get('0') ?? []).map(department => ({ department, depth: 0 })).reverse();
        const rows: { department: Department; depth: number }[] = [];
        while (pending.length) {
            const row = pending.pop()!;
            rows.push(row);
            for (const department of [...(children.get(row.department.id) ?? [])].reverse()) {
                pending.push({ department, depth: row.depth + 1 });
            }
        }
        return rows;
    });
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
    return () => {
        return <>
        <PageHeader eyebrow="DEPARTMENTS" title="部门管理" description="查看飞书同步的部门目录，部门资料请在飞书维护。"
            action={<Button variant="secondary" busy={loading.value} onClick={() => void load()}><RefreshCw size={15} aria-hidden="true" />刷新</Button>} />
        <div class="mb-5 space-y-3"><ErrorNotice error={error.value} /></div>
        <FeishuDirectorySync onSynced={load} />
        <Panel class="mb-4 p-4"><h2 class="mb-5 flex items-center gap-2 text-base font-semibold"><Building2 size={19} class="text-brand" aria-hidden="true" />部门目录</h2>
            <p class="mb-5 text-xs leading-6 text-muted">展示飞书同步的可见部门层级；未返回的历史部门保留。部门负责人只获得中台明确分配的部门范围，不自动继承下级部门权限。</p>
            <div class="space-y-3">{ordered.value.map(({ department, depth }) => <div key={department.id} style={{ marginLeft: `${Math.min(depth, 8) * 16}px` }} class="flex items-center justify-between gap-3 rounded border border-line p-4"><div><span class="text-sm">{depth > 0 ? '└ ' : ''}{department.name}</span>{department.parent_outside_scope && <p class="mt-1 text-xs text-muted">上级部门不在当前可见范围内</p>}</div><Badge tone={department.status === 1 ? 'success' : 'warning'}>{department.status === 1 ? '启用' : '停用'}</Badge></div>)}</div>
            {!departments.value.length && <p role="status" class="py-7 text-center text-sm text-muted">{loading.value ? '正在读取部门…' : error.value ? '部门读取失败，请刷新重试' : '当前范围暂无部门'}</p>}
        </Panel>

    </>;
    };
}, { name: 'OrganizationPage', inheritAttrs: false });

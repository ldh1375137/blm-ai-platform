import { computed, defineComponent, onBeforeUnmount, onMounted, ref, shallowRef } from 'vue';
import { ArrowLeftRight, Building2, Minus, Plus, RefreshCw } from '@lucide/vue';

import { Badge, Button, ErrorNotice, PageHeader, Panel } from '../components/ui';
import { FeishuDirectorySync } from '../components/feishu-directory-sync';
import { api } from '../lib/api';
import type { Department } from '../lib/api';

export const OrganizationPage = defineComponent(() => {
    const departments = ref<Department[]>([]);
    const loading = ref(false);
    const error = ref<unknown>(null);
    const active = shallowRef<AbortController | null>(null);
    const expandedIds = ref<string[]>([]);
    const ordered = computed(() => {
        const ids = new Set(departments.value.map(department => department.id));
        const children = new Map<string, Department[]>();
        for (const department of departments.value) {
            const parent = ids.has(department.parent_id) ? department.parent_id : '0';
            children.set(parent, [...(children.get(parent) ?? []), department]);
        }
        const pending = (children.get('0') ?? []).map(department => ({ department, depth: 0 })).reverse();
        const rows: { department: Department; depth: number; hasChildren: boolean }[] = [];
        while (pending.length) {
            const row = pending.pop()!;
            rows.push({ ...row, hasChildren: children.has(row.department.id) });
            if (!expandedIds.value.includes(row.department.id)) continue;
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
        <Panel class="system-management mb-4">
            <div class="system-table-toolbar"><h2 class="flex items-center gap-2 text-sm font-semibold"><Building2 size={18} class="text-brand" aria-hidden="true" />部门目录</h2>
                <Button variant="secondary" class="system-expand-button ml-auto" disabled={loading.value || !departments.value.length} onClick={() => {
                    expandedIds.value = expandedIds.value.length ? [] : departments.value.map(department => department.id);
                }}><ArrowLeftRight size={14} aria-hidden="true" />展开/折叠</Button></div>
            <p class="mb-3 text-xs leading-6 text-muted">展示飞书同步的可见部门层级；未返回的历史部门保留。部门负责人只获得中台明确分配的部门范围，不自动继承下级部门权限。</p>
            <div class="table-scroll" style={{ padding: '0' }}><table class="ui-table min-w-[480px]" aria-label="部门目录"><thead><tr><th>部门名称</th><th>状态</th></tr></thead>
                <tbody>{ordered.value.map(({ department, depth, hasChildren }) => {
                    const expanded = expandedIds.value.includes(department.id);
                    return <tr key={department.id}><td><div class="system-tree-name" style={{ paddingLeft: `${depth * 22}px` }}>
                        {hasChildren ? <button class="system-tree-toggle" aria-label={`${expanded ? '折叠' : '展开'}${department.name}`} aria-expanded={expanded}
                            onClick={() => { expandedIds.value = expanded ? expandedIds.value.filter(id => id !== department.id) : [...expandedIds.value, department.id]; }}>
                            {expanded ? <Minus size={12} /> : <Plus size={12} />}</button> : <span class="system-tree-spacer" />}
                        <div>{department.name}{department.parent_outside_scope && <p class="mt-1 text-xs text-muted">上级部门不在当前可见范围内</p>}</div>
                    </div></td><td><Badge tone={department.status === 1 ? 'success' : 'warning'}>{department.status === 1 ? '启用' : '停用'}</Badge></td></tr>;
                })}
                {!departments.value.length && <tr><td colspan={2} role="status" class="text-center">{loading.value ? '正在读取部门…' : error.value ? '部门读取失败，请刷新重试' : '当前范围暂无部门'}</td></tr>}</tbody>
            </table></div>
            <div class="system-table-footer">共 {departments.value.length} 个部门</div>
        </Panel>

    </>;
    };
}, { name: 'OrganizationPage', inheritAttrs: false });

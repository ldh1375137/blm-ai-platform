import { computed, defineComponent, onBeforeUnmount, onMounted, reactive, ref, shallowRef } from 'vue';
import { ArrowLeftRight, Building2, Minus, Plus, RotateCcw, Search } from '@lucide/vue';

import { Badge, Button, ErrorNotice, PageHeader, Panel, SelectValue } from '../components/ui';
import { FeishuDirectorySync } from '../components/feishu-directory-sync';
import { api } from '../lib/api';
import type { Department } from '../lib/api';

export const OrganizationPage = defineComponent(() => {
    const departments = ref<Department[]>([]);
    const loading = ref(false);
    const error = ref<unknown>(null);
    const active = shallowRef<AbortController | null>(null);
    const expandedIds = ref<string[]>([]);
    const filters = reactive({ name: '', status: '' });
    const query = ref({ ...filters });
    const filtering = computed(() => !!(query.value.name.trim() || query.value.status));
    const matchingIds = computed(() => {
        const ids = new Set<string>();
        const byId = new Map(departments.value.map(department => [department.id, department]));
        for (const department of departments.value) {
            if (!department.name.toLowerCase().includes(query.value.name.trim().toLowerCase())
                || (query.value.status !== '' && department.status !== Number(query.value.status))) continue;
            ids.add(department.id);
            let parent = byId.get(department.parent_id);
            while (parent && !ids.has(parent.id)) {
                ids.add(parent.id);
                parent = byId.get(parent.parent_id);
            }
        }
        return ids;
    });
    const ordered = computed(() => {
        const ids = new Set(departments.value.map(department => department.id));
        const children = new Map<string, Department[]>();
        for (const department of departments.value) {
            if (!matchingIds.value.has(department.id)) continue;
            const parent = ids.has(department.parent_id) ? department.parent_id : '0';
            children.set(parent, [...(children.get(parent) ?? []), department]);
        }
        const pending = (children.get('0') ?? []).map(department => ({ department, depth: 0 })).reverse();
        const rows: { department: Department; depth: number; hasChildren: boolean }[] = [];
        while (pending.length) {
            const row = pending.pop()!;
            rows.push({ ...row, hasChildren: children.has(row.department.id) });
            if (!filtering.value && !expandedIds.value.includes(row.department.id)) continue;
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
        <PageHeader eyebrow="DEPARTMENTS" title="部门管理" description="部门资料在飞书维护。" />
        <div class="mb-5 space-y-3"><ErrorNotice error={error.value} /></div>
        <Panel class="system-management mb-4">
            <div class="flex flex-wrap items-center gap-4 border-b border-line">
                <form class="system-filter-bar flex-1" style={{ borderBottom: '0' }} onSubmit={event => { event.preventDefault(); query.value = { ...filters }; }}>
                    <label>部门名称<input class="ui-input" placeholder="请输入部门名称" value={filters.name} onInput={event => filters.name = (event.target as HTMLInputElement).value} /></label>
                    <label>状态<select class="ui-select" value={filters.status} onChange={event => filters.status = (event.target as HTMLSelectElement).value}><SelectValue /><option value="">全部</option><option value="1">启用</option><option value="0">停用</option></select></label>
                    <div class="system-filter-actions"><Button type="submit" disabled={loading.value}><Search size={14} />查询</Button>
                        <Button type="button" variant="secondary" onClick={() => { Object.assign(filters, { name: '', status: '' }); query.value = { ...filters }; }}><RotateCcw size={14} />重置</Button></div>
                </form>
                <FeishuDirectorySync onSynced={load} />
            </div>
            <div class="system-table-toolbar"><h2 class="flex items-center gap-2 text-sm font-semibold"><Building2 size={18} class="text-brand" aria-hidden="true" />部门目录</h2>
                <Button variant="secondary" class="system-expand-button ml-auto" disabled={loading.value || filtering.value || !departments.value.length} onClick={() => {
                    expandedIds.value = expandedIds.value.length ? [] : departments.value.map(department => department.id);
                }}><ArrowLeftRight size={14} aria-hidden="true" />展开/折叠</Button></div>

            <div class="table-scroll" style={{ padding: '16px 0' }}><table class="ui-table min-w-[480px]" aria-label="部门目录"><thead><tr><th>部门名称</th><th>状态</th></tr></thead>
                <tbody>{ordered.value.map(({ department, depth, hasChildren }) => {
                    const expanded = filtering.value || expandedIds.value.includes(department.id);
                    return <tr key={department.id}><td><div class="system-tree-name" style={{ paddingLeft: `${depth * 22}px` }}>
                        {hasChildren ? <button class="system-tree-toggle" aria-label={`${expanded ? '折叠' : '展开'}${department.name}`} aria-expanded={expanded} disabled={filtering.value}
                            onClick={() => { expandedIds.value = expanded ? expandedIds.value.filter(id => id !== department.id) : [...expandedIds.value, department.id]; }}>
                            {expanded ? <Minus size={12} /> : <Plus size={12} />}</button> : <span class="system-tree-spacer" />}
                        <div>{department.name}{department.parent_outside_scope && <p class="mt-1 text-xs text-muted">上级部门不在当前可见范围内</p>}</div>
                    </div></td><td><Badge tone={department.status === 1 ? 'success' : 'warning'}>{department.status === 1 ? '启用' : '停用'}</Badge></td></tr>;
                })}
                {!ordered.value.length && <tr><td colspan={2} role="status" class="text-center">{loading.value ? '正在读取部门…' : error.value ? '部门读取失败，请重新打开页面' : '暂无匹配部门'}</td></tr>}</tbody>
            </table></div>
            <div class="system-table-footer">共 {departments.value.length} 个部门{filtering.value && ` · 筛选后含上级部门 ${matchingIds.value.size} 个`}</div>
        </Panel>

    </>;
    };
}, { name: 'OrganizationPage', inheritAttrs: false });

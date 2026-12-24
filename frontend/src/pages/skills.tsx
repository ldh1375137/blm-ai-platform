import { computed, defineComponent, onBeforeUnmount, ref, shallowRef, watch } from 'vue';
import { RouterLink } from 'vue-router';
import { Plus, RotateCcw, Search } from '@lucide/vue';

import { useAuth } from '../auth';
import { AccessPagination, shanghaiTime } from '../components/model-access';
import { Badge, Button, ErrorNotice, Field, Modal, PageHeader, Panel } from '../components/ui';
import { api } from '../lib/api';
import type { SkillAudit, SkillContent, SkillDetail, SkillOptions, SkillSummary, SkillVersion } from '../lib/api';

const emptyDraft = (): SkillContent => ({ code: '', name: '', description: '', instructions: '', tools: [], example: '' });
const labels: Record<number, string> = { 0: '草稿', 1: '已发布', 2: '已停用' };
const auditLabels: Record<string, string> = { 'skill:create': '创建', 'skill:edit': '编辑草稿',
    'skill:publish': '发布', 'skill:disable': '停用', 'skill:roles': '角色授权' };
const fieldLabels: Record<string, string> = { code: 'Skill编码', name: 'Skill名称', description: '用途说明',
    instructions: '任务说明', tools: '允许工具', example: '使用示例', role_ids: '允许使用的角色ID',
    status: '状态', published_version: '发布版本' };
const logValue = (field: string, value: unknown): string => {
    if (value === null || value === undefined) return '未设置';
    if (field === 'status') return labels[Number(value)] ?? String(value);
    if (field === 'published_version') return value ? `v${value}` : '未发布';
    if (Array.isArray(value)) return value.length ? value.join('、') : field === 'tools' ? '继承用户可用工具' : '无';
    return String(value) || '空';
};

const SkillSection = defineComponent((props: { manage: boolean }) => {
    const auth = useAuth();
    const page = ref(1), total = ref(0), name = ref(''), query = ref('');
    const items = ref<SkillSummary[]>([]), available = ref<SkillVersion[]>([]);
    const loading = ref(false), busy = ref(false), dialogLoading = ref(false);
    const error = shallowRef<unknown>(null), modalError = shallowRef<unknown>(null), notice = ref('');
    const dialog = ref<'edit' | 'roles' | 'detail' | 'versions' | 'audits' | 'publish' | 'disable' | null>(null);
    const selected = ref<SkillDetail | null>(null), draft = ref<SkillContent>(emptyDraft());
    const options = ref<SkillOptions>({ tools: [], roles: [] }), roleIds = ref<string[]>([]);
    const limitTools = ref(false), toolLoading = ref(false), toolsReady = ref(false), formReady = ref(false);
    const toolError = shallowRef<unknown>(null);
    const toolQuery = ref(''), toolPage = ref(1);
    const filteredTools = computed(() => {
        const keyword = toolQuery.value.trim().toLowerCase();
        return options.value.tools.filter(tool => `${tool.title} ${tool.name}`.toLowerCase().includes(keyword));
    });
    const pageTools = computed(() => filteredTools.value.slice((toolPage.value - 1) * 20, toolPage.value * 20));
    const published = ref<SkillVersion | null>(null), versions = ref<SkillVersion[]>([]), audits = ref<SkillAudit[]>([]);
    const detailPage = ref(1), detailTotal = ref(0);
    let controller: AbortController | null = null, dialogController: AbortController | null = null;
    let toolController: AbortController | null = null, alive = true;

    async function load() {
        controller?.abort(); const current = new AbortController(); controller = current;
        if (props.manage && !auth.user?.admin) return;
        loading.value = true; error.value = null; items.value = []; available.value = [];
        try {
            if (props.manage) {
                const result = await api.skillList(page.value, current.signal, query.value);
                if (!current.signal.aborted) { items.value = result.items; total.value = result.total; }
            } else {
                const result = await api.availableSkills(page.value, current.signal, query.value);
                if (!current.signal.aborted) { available.value = result.items; total.value = result.total; }
            }
        } catch (failure) { if (!current.signal.aborted) error.value = failure; }
        finally { if (!current.signal.aborted) loading.value = false; }
    }
    watch([page, query], () => void load(), { immediate: true });
    onBeforeUnmount(() => { alive = false; controller?.abort(); dialogController?.abort(); toolController?.abort(); });

    function search(event?: SubmitEvent) {
        event?.preventDefault();
        const next = name.value.trim();
        if (page.value === 1 && query.value === next) void load();
        else { page.value = 1; query.value = next; }
    }
    function close() { dialogController?.abort(); toolController?.abort(); dialog.value = null; }
    async function loadTools() {
        toolController?.abort(); const current = new AbortController(); toolController = current;
        toolLoading.value = true; toolError.value = null; toolsReady.value = false;
        try {
            const choices = await api.skillOptions(current.signal);
            if (!current.signal.aborted) { options.value.tools = choices.tools; toolsReady.value = true; toolPage.value = 1; }
        } catch (failure) { if (!current.signal.aborted) toolError.value = failure; }
        finally { if (!current.signal.aborted) toolLoading.value = false; }
    }
    async function history() {
        if (!selected.value) return;
        dialogController?.abort(); const current = new AbortController(); dialogController = current;
        toolController?.abort(); limitTools.value = false; toolLoading.value = false; toolsReady.value = false;
        toolError.value = null; formReady.value = false;
        dialogLoading.value = true; modalError.value = null; versions.value = []; audits.value = [];
        try {
            if (dialog.value === 'versions') {
                const result = await api.skillVersions(selected.value.id, detailPage.value, current.signal);
                if (!current.signal.aborted) { versions.value = result.items; detailTotal.value = result.total; }
            } else {
                const result = await api.skillAudits(selected.value.id, detailPage.value, current.signal);
                if (!current.signal.aborted) { audits.value = result.items; detailTotal.value = result.total; }
            }
        } catch (failure) { if (!current.signal.aborted) modalError.value = failure; }
        finally { if (!current.signal.aborted) dialogLoading.value = false; }
    }
    async function open(mode: typeof dialog.value, id?: string) {
        dialogController?.abort(); const current = new AbortController(); dialogController = current;
        dialog.value = mode; selected.value = null; published.value = null; modalError.value = null;
        draft.value = emptyDraft(); options.value = { tools: [], roles: [] };
        toolQuery.value = ''; toolPage.value = 1;
        detailPage.value = 1; detailTotal.value = 0; versions.value = []; audits.value = [];
        dialogLoading.value = true;
        try {
            if (!props.manage && id) {
                const result = await api.availableSkill(id, current.signal);
                if (!current.signal.aborted) published.value = result;
            } else {
                const [record, choices] = await Promise.all([
                    id ? api.skillDetail(id, current.signal) : Promise.resolve(null),
                    mode === 'roles' ? api.skillOptions(current.signal, false) : Promise.resolve(null),
                ]);
                if (current.signal.aborted) return;
                selected.value = record;
                if (record) {
                    draft.value = { code: record.code, name: record.name, description: record.description,
                        instructions: record.instructions, tools: [...record.tools], example: record.example };
                    roleIds.value = [...record.role_ids];
                    limitTools.value = record.tools.length > 0;
                } else roleIds.value = [];
                if (choices) options.value = choices;
                formReady.value = true;
                if (mode === 'edit' && limitTools.value) void loadTools();
                if (mode === 'versions' || mode === 'audits') await history();
            }
        } catch (failure) { if (!current.signal.aborted) modalError.value = failure; }
        finally { if (alive && dialog.value === mode && dialogController === current) dialogLoading.value = false; }
    }
    async function submit(event?: SubmitEvent) {
        event?.preventDefault(); if (busy.value || dialogLoading.value) return;
        busy.value = true; modalError.value = null;
        try {
            const item = selected.value, mode = dialog.value;
            if (mode === 'edit') {
                if (!formReady.value || limitTools.value && (!toolsReady.value || !draft.value.tools.length)) return;
                const body = { ...draft.value, tools: limitTools.value ? draft.value.tools : [] };
                if (item) await api.editSkill(item.id, { ...body, version: item.version });
                else await api.createSkill(body);
            } else if (item && mode === 'roles') await api.skillRoles(item.id, item.version, roleIds.value);
            else if (item && (mode === 'publish' || mode === 'disable')) await api.skillAction(item.id, mode, item.version);
            else return;
            if (alive) { close(); notice.value = '操作已完成。'; await load(); }
        } catch (failure) { if (alive) modalError.value = failure; }
        finally { if (alive) busy.value = false; }
    }
    const contentView = (item: SkillContent) => <div class="grid gap-3 text-sm">
        <p>{item.description}</p><p>使用示例：{item.example || '未设置'}</p>
        <p>工具范围：{item.tools.length ? item.tools.join('、') : '继承用户可用工具'}</p><pre class="whitespace-pre-wrap break-words">{item.instructions}</pre>
    </div>;

    return () => {
        if (props.manage && !auth.user?.admin) return <ErrorNotice error="仅平台管理员可使用Skill管理。" />;
        return <>
            <PageHeader eyebrow="SKILLS" title="Skill管理" action={props.manage
                ? <Button onClick={() => void open('edit')}><Plus size={14} />创建Skill</Button> : undefined} />
            <ErrorNotice error={error.value} />{notice.value && <p role="status" class="mb-3 text-sm text-brand">{notice.value}</p>}
            <Panel><form class="system-filter-bar" onSubmit={search}>
                <label>Skill名称<input class="ui-input" value={name.value} maxlength={100} placeholder="请输入名称前缀"
                    onInput={event => name.value = (event.target as HTMLInputElement).value} /></label>
                <div class="system-filter-actions"><Button type="submit" disabled={loading.value}><Search size={14} />查询</Button>
                    <Button type="button" variant="secondary" disabled={loading.value} onClick={() => { name.value = ''; search(); }}><RotateCcw size={14} />重置</Button></div>
            </form><div class="table-scroll"><table class="ui-table min-w-[900px]">
                <caption class="sr-only">{props.manage ? 'Skill管理列表' : '可用技能'}</caption>
                <thead><tr>{['序号', 'Skill名称', '编码', '用途', '发布版本', ...(props.manage ? ['状态'] : []), '操作'].map(title =>
                    <th key={title} class={title === '操作' || title === '状态' ? 'table-action' : undefined}>{title}</th>)}</tr></thead>
                <tbody>{props.manage ? items.value.map((item, index) => <tr key={item.id}>
                    <td class="table-index">{(page.value - 1) * 20 + index + 1}</td><td>{item.name}</td><td>{item.code}</td><td>{item.description}</td>
                    <td>{item.published_version ? `v${item.published_version}` : '未发布'}</td>
                    <td class="table-action"><Badge tone={item.status === 1 ? 'success' : 'neutral'}>{labels[item.status]}</Badge></td>
                    <td class="table-action"><div class="skill-row-actions"><Button variant="ghost" onClick={() => void open('edit', item.id)}>编辑</Button>
                        <Button variant="ghost" onClick={() => void open('roles', item.id)}>授权</Button>
                        <Button variant="ghost" onClick={() => void open('publish', item.id)}>发布</Button>
                        <Button variant="ghost" disabled={item.status !== 1} onClick={() => void open('disable', item.id)}>停用</Button>
                        <Button variant="ghost" onClick={() => void open('versions', item.id)}>版本</Button>
                        <Button variant="ghost" onClick={() => void open('audits', item.id)}>日志</Button></div></td>
                </tr>) : available.value.map((item, index) => <tr key={item.id}>
                    <td class="table-index">{(page.value - 1) * 20 + index + 1}</td><td>{item.name}</td><td>{item.code}</td><td>{item.description}</td><td>v{item.version}</td>
                    <td class="table-action"><Button variant="ghost" onClick={() => void open('detail', item.id)}>详情</Button>
                        <RouterLink class="ui-button ui-button--ghost" to={{ path: '/chat', query: { skill: item.id } }}>开始对话</RouterLink></td>
                </tr>)}</tbody>
            </table></div>{!(props.manage ? items.value.length : available.value.length) && <p role="status" class="p-10 text-center text-sm text-muted">
                {loading.value ? '正在读取Skill…' : error.value ? '读取失败，请重试' : props.manage ? '暂无匹配Skill，可创建或调整查询条件' : '暂无可用Skill，请联系管理员发布并授权'}</p>}
                <AccessPagination page={page.value} total={total.value} loading={loading.value} onPage={value => page.value = value} />
            </Panel>
            {dialog.value && <Modal title={{ edit: selected.value ? '编辑Skill' : '创建Skill', roles: '使用授权', detail: 'Skill详情',
                publish: '发布确认', disable: '停用确认', versions: '发布版本', audits: '修改日志' }[dialog.value]}
                class={['skill-modal', (dialog.value === 'publish' || dialog.value === 'disable' || dialog.value === 'roles') && 'skill-modal--compact']}
                busy={busy.value} error={modalError.value} onClose={close} v-slots={{ footer: () => <>
                    <Button type="button" variant="secondary" disabled={busy.value} onClick={close}>
                        {['edit', 'roles', 'publish', 'disable'].includes(dialog.value || '') ? '取消' : '关闭'}</Button>
                    {(dialog.value === 'edit' || dialog.value === 'roles') && <Button type="submit" form="skill-form" busy={busy.value}
                        disabled={!formReady.value || dialog.value === 'edit' && limitTools.value && (!toolsReady.value || !draft.value.tools.length)}>
                        {dialog.value === 'edit' ? '保存草稿' : '保存授权'}</Button>}
                    {(dialog.value === 'publish' || dialog.value === 'disable') && <Button type="button" busy={busy.value}
                        disabled={!formReady.value || !selected.value} onClick={() => void submit()}>确认{dialog.value === 'publish' ? '发布' : '停用'}</Button>}
                </> }}>
                {dialogLoading.value ? <p role="status">正在读取…</p> : modalError.value && !selected.value && !published.value && dialog.value !== 'edit' ? null
                : dialog.value === 'edit' ? <form id="skill-form" onSubmit={event => void submit(event)}><fieldset disabled={busy.value || !formReady.value} class="skill-form-grid">
                    <Field label="Skill名称" defaultValue={draft.value.name} required maxlength={100} onInput={event => draft.value.name = (event.target as HTMLInputElement).value} />
                    <Field label="编码" defaultValue={draft.value.code} required maxlength={64} pattern="[a-z][a-z0-9-]*" disabled={!!selected.value}
                        onInput={event => draft.value.code = (event.target as HTMLInputElement).value} />
                    <Field class="skill-full-row" label="用途说明" defaultValue={draft.value.description} required maxlength={1000} onInput={event => draft.value.description = (event.target as HTMLInputElement).value} />
                    <div class="skill-full-row"><label for="skill-instructions" class="ui-field-label">任务说明（Markdown）</label><textarea id="skill-instructions" class="ui-textarea" rows={7}
                        required maxlength={8000} value={draft.value.instructions} onInput={event => draft.value.instructions = (event.target as HTMLTextAreaElement).value} /></div>
                    <details class="skill-full-row skill-advanced" open={!!selected.value?.tools.length}>
                        <summary>更多设置</summary><div class="skill-advanced-content">
                        <Field label="使用示例" defaultValue={draft.value.example} maxlength={1000} onInput={event => draft.value.example = (event.target as HTMLInputElement).value} />
                        <div><label for="skill-tool-mode" class="ui-field-label">工具范围</label>
                            <select id="skill-tool-mode" class="ui-select" value={limitTools.value ? 'restricted' : 'inherit'} onChange={event => {
                                limitTools.value = (event.target as HTMLSelectElement).value === 'restricted';
                                if (limitTools.value && !toolsReady.value && !toolLoading.value) void loadTools();
                            }}><option value="inherit">继承用户可用工具（默认）</option><option value="restricted">限定工具范围</option></select></div>
                        <p class="text-sm text-muted">模型自动调用工具，业务权限仍按当前用户校验。</p>
                        {limitTools.value && <div class="skill-tool-picker"><ErrorNotice error={toolError.value} />
                        <div class="skill-tool-search"><label for="skill-tool-query" class="sr-only">搜索工具</label>
                            <input id="skill-tool-query" class="ui-input" value={toolQuery.value} maxlength={100} placeholder="搜索工具名称或编码"
                                onKeydown={event => { if (event.key === 'Enter') event.preventDefault(); }}
                                onInput={event => { toolQuery.value = (event.target as HTMLInputElement).value; toolPage.value = 1; }} />
                            <Button type="button" variant="secondary" disabled={toolLoading.value} onClick={() => void loadTools()}>刷新</Button>
                            <span>已选 {draft.value.tools.length} 个</span></div>
                        <div class="skill-choice-list">{pageTools.value.map(tool =>
                        <label key={tool.name} class="skill-choice"><input type="checkbox" checked={draft.value.tools.includes(tool.name)}
                            onChange={event => draft.value.tools = (event.target as HTMLInputElement).checked ? [...draft.value.tools, tool.name] : draft.value.tools.filter(name => name !== tool.name)} />
                            <span>{tool.title}<small>{tool.name}</small></span></label>)}
                        {toolsReady.value && draft.value.tools.filter(name => !options.value.tools.some(tool => tool.name === name)).map(name => <label key={name} class="skill-choice">
                            <input type="checkbox" checked onChange={() => draft.value.tools = draft.value.tools.filter(value => value !== name)} /><span>已不可用<small>{name}，请取消选择</small></span>
                        </label>)}</div>{!filteredTools.value.length && <p role="status">{toolLoading.value ? '正在读取工具…' : toolError.value ? '读取失败，请刷新重试' : '暂无匹配工具'}</p>}
                        <AccessPagination page={toolPage.value} total={filteredTools.value.length} loading={toolLoading.value} onPage={value => toolPage.value = value} />
                    </div>}</div></details>
                    <p class="skill-full-row text-sm text-muted">保存草稿后，发布生效。</p>
                </fieldset></form> : dialog.value === 'roles' ? <form id="skill-form" onSubmit={event => void submit(event)} class="skill-dialog-content">
                    <p class="skill-dialog-name">{selected.value?.name}</p>
                    <fieldset disabled={busy.value || !formReady.value}><legend class="ui-field-label">允许使用的角色</legend><div class="skill-choice-list">{options.value.roles.map(role =>
                        <label key={role.id} class="skill-choice"><input type="checkbox" checked={roleIds.value.includes(role.id)}
                            onChange={event => roleIds.value = (event.target as HTMLInputElement).checked ? [...roleIds.value, role.id] : roleIds.value.filter(id => id !== role.id)} /><span>{role.name}</span></label>)}
                        {roleIds.value.filter(id => !options.value.roles.some(role => role.id === id)).map(id => <label key={id} class="skill-choice">
                            <input type="checkbox" checked onChange={() => roleIds.value = roleIds.value.filter(value => value !== id)} /><span>已停用角色<small>{id}，可取消授权</small></span>
                        </label>)}</div></fieldset>
                    <p class="text-sm text-muted">未选角色时仅管理员可用；保存后立即生效。</p>
                </form> : dialog.value === 'detail' ? published.value && <>{contentView(published.value)}<p class="mt-3 text-sm">当前发布：v{published.value.version}</p>
                    <RouterLink class="ui-button ui-button--primary mt-4" to={{ path: '/chat', query: { skill: published.value.id } }}>使用此Skill</RouterLink></>
                : dialog.value === 'publish' || dialog.value === 'disable' ? <div class="skill-dialog-content">
                    <p class="skill-dialog-name">{selected.value?.name}</p>
                    <p>{dialog.value === 'publish' ? `发布为 v${(selected.value?.published_version ?? 0) + 1}，供已授权角色使用。` : '停用后不再接受新运行。'}</p>
                    {dialog.value === 'publish' && <p class="text-sm text-muted">工具范围：{selected.value?.tools.length ? `限定 ${selected.value.tools.length} 个工具` : '继承用户可用工具'}</p>}
                    <p class="text-sm text-muted">{dialog.value === 'publish' ? '历史发布版本保留。' : '历史记录及已提交运行保留。'}</p>
                </div> : <div class="grid gap-3 text-sm">
                    {dialog.value === 'versions' ? versions.value.map(item => <details key={item.version_id} class="border-b border-line pb-3">
                        <summary>v{item.version} · {item.name} · {shanghaiTime(item.created_at!)}</summary><div class="mt-3">{contentView(item)}</div>
                    </details>) : audits.value.map(item => <details key={item.id} class="skill-log-entry">
                        <summary>{auditLabels[item.action] || item.action} · {item.actor} · {shanghaiTime(item.created_at)}</summary>
                        <div class="skill-log-content">
                        <p class="text-muted break-all">请求ID：{item.request_id || '迁移初始化'}</p>
                        {item.details?.changes ? Object.keys(item.details.changes).length ? <div class="table-scroll skill-log-changes"><table class="ui-table">
                            <caption class="sr-only">字段修改前后对比</caption><thead><tr><th>修改字段</th><th>修改前</th><th>修改后</th></tr></thead>
                            <tbody>{Object.entries(item.details.changes).map(([field, change]) => <tr key={field}>
                                <td>{fieldLabels[field] || field}</td><td><pre class="whitespace-pre-wrap break-words">{logValue(field, change.before)}</pre></td>
                                <td><pre class="whitespace-pre-wrap break-words">{logValue(field, change.after)}</pre></td>
                            </tr>)}</tbody></table></div> : <p class="mt-2 text-muted">本次提交未修改字段内容。</p>
                            : <div class="mt-2 text-muted">历史日志未记录字段修改前后值。{item.details?.draft_version ? `草稿版本：${item.details.draft_version}` : ''}
                                {item.details?.version ? `发布版本：v${item.details.version}` : ''}
                                <pre class="whitespace-pre-wrap break-words">{JSON.stringify(item.details, null, 2)}</pre></div>}
                    </div></details>)}
                    {!(dialog.value === 'versions' ? versions.value.length : audits.value.length) && <p>暂无记录</p>}
                    <AccessPagination page={detailPage.value} total={detailTotal.value} loading={dialogLoading.value} onPage={value => { detailPage.value = value; void history(); }} />
                </div>}
            </Modal>}
        </>;
    };
}, { name: 'SkillSection', props: ['manage'] });

export const SkillsPage = defineComponent(() => {
    const auth = useAuth();
    return () => <SkillSection key={String(!!auth.user?.admin)} manage={!!auth.user?.admin} />;
});

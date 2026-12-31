import { useEditorRoute } from '../components/editor-page';
import { notifySuccess, notifyError } from '../components/tips';
import { dictionaryLabel, dictionaryOptions } from '../lib/dictionaries';
import { computed, defineComponent, onBeforeUnmount, ref, shallowRef, toRefs, watch } from 'vue';

import { Plus, Search, RotateCcw } from '@lucide/vue';

import { useAuth } from '../auth';
import { PAGE_SIZE, AccessPagination, shanghaiTime, useLocalPagination } from '../components/model-access';
import { Badge, Button, DetailLink, ErrorNotice, Field, FilterActions, Modal, PageHeader, Panel } from '../components/ui';
import { api,can,canResource } from '../lib/api';
import type { McpAudit, McpCall, McpServer, McpServerInput, McpTool } from '../lib/api';
import { requestKey } from '../lib/request-key';

const McpSection = defineComponent((props: { section: 'tools' | 'servers' | 'audits' | 'calls' }) => {
    const { user } = toRefs(useAuth());
    const tab = ref(props.section);
    const name = ref(''), query = ref('');
    const logFilters = ref<Record<string, string>>({});
    const servers = ref<McpServer[]>([]), tools = ref<McpTool[]>([]);
    const serverList = useLocalPagination(computed(() => servers.value));
    const toolList = useLocalPagination(computed(() => tools.value));
    const calls = ref<McpCall[]>([]), audits = ref<McpAudit[]>([]);
    const page = ref(1), total = ref(0), loading = ref(false), pending = ref(false);
    const error = shallowRef<unknown>(null), modalError = shallowRef<unknown>(null);
    const dialog = ref<'callDetail' | 'serverDetail' | 'serverEdit' | 'register' | 'publish' | 'call' | 'detail' | 'action' | null>(null);
    const selected = shallowRef<McpTool | null>(null);
    const action = shallowRef<{ title: string; description: string; execute: () => Promise<unknown>;
        affectedTools?: {id: string; name: string}[] } | null>(null);
    const currentServer = shallowRef<McpServer | null>(null);
    const draft = ref<McpServerInput>({ name: '', endpoint: '', owner: '', environment: 1, credential_ref: '' });
    const review=ref(''),confirmed=ref(false);
    const argumentsText = ref('{}'), commandKey = ref(''), sentArguments = ref(''), result = shallowRef<unknown>(null);
    const submitted = ref(false), detail = shallowRef<unknown>(null);
    let controller: AbortController | undefined;
    let alive = true;
    const currentCall = shallowRef<McpCall | null>(null);
    const duration = (item: McpCall) => item.elapsed_ms == null ? '—' : item.elapsed_ms + ' ms';
    const failureReasons: Record<string, string> = {
        business_authorization_required: '业务授权缺失或已过期，请在个人资料中重新授权',
        business_binding_required: '请核对业务账号绑定',
        business_resource_denied: '当前账号无权访问指定仓库或货主',
        permission_denied: '缺少调用权限',
        resource_access_denied: '缺少连接或凭据使用权限',
        business_api_timeout: '业务系统响应超时',
        business_api_rejected: '业务系统拒绝请求，请核对账号权限及查询条件',
        business_api_unavailable: '业务系统暂时不可用',
        business_api_response_invalid: '业务系统返回格式异常',
        mcp_tool_denied: '工具未发布、已停用或未授权',
        mcp_tool_changed: '工具契约已变更，请重新发现并审核',
    };
    function callDetail(item: McpCall) {
        const fields = [
            ['请求 ID', item.request_id], ['调用时间', shanghaiTime(item.created_at)],
            ['调用人', item.user_name || item.user_id], ['员工 ID', item.user_id],
            ['调用来源', dictionaryLabel('mcp_call_source', item.source)], ['业务系统', item.business_system],
            ['工具名称', item.tool_name], [item.source === 'manual' ? '工具版本' : '工具编码', item.tool_id],
            ['状态', callStatus(item.status)], ['耗时', duration(item)],
            ['返回条数', item.returned], ['结果字节数', item.result_bytes],
            ['会话 ID', item.conversation_id], ['运行 ID', item.run_id],
            ['业务账号 ID', item.business_user_id || '—'], ['货主 ID', item.owner_id || '—'],
            ['请求参数（值已隐藏）', item.argument_names?.join('、') || '—'], ['参数摘要（SHA-256）', item.arguments_digest],
            ['错误码', item.error_code || '—'], ['失败原因', failureReasons[item.error_code] || (item.status >= 4 ? dictionaryLabel('mcp_call_status', item.status) : '—')],
        ] as const;
        return <dl class="grid gap-4 text-sm sm:grid-cols-2">
            {fields.map(([label, value]) => <div key={label} class="min-w-0">
                <dt class="text-muted">{label}</dt><dd class="break-all">{value ?? '—'}</dd>
            </div>)}
        </dl>;
    }
    function callStatus(status: number) {
        const tone = status === 1 ? 'info' : status === 2 ? 'success'
            : [4, 5].includes(status) ? 'warning' : [6, 7].includes(status) ? 'danger' : 'neutral';
        return <Badge tone={tone}>{dictionaryLabel('mcp_call_status', status)}</Badge>;
    }

    async function load() {
        controller?.abort();
        const current = new AbortController(); controller = current;
        loading.value = true; error.value = null;
        if (tab.value === 'servers') servers.value = [];
        if (tab.value === 'tools') tools.value = [];
        try {
            if (tab.value === 'servers') servers.value = (await api.mcpServers(current.signal, query.value)).items;
            else if (tab.value === 'tools') tools.value = (await api.mcpTools(current.signal, query.value)).items;
            else if (tab.value === 'calls') { const data = await api.mcpCalls(page.value, current.signal, logFilters.value); calls.value = data.items; total.value = data.total; }
            else { const data = await api.mcpAudits(page.value, current.signal, logFilters.value); audits.value = data.items; total.value = data.total; }
        } catch (failure) { if (!current.signal.aborted && alive) error.value = failure; }
        finally { if (controller === current && alive) loading.value = false; }
    }
    watch([tab, page, query, logFilters], () => void load(), { immediate: true });
    onBeforeUnmount(() => { alive = false; controller?.abort(); });

    function search(event?: SubmitEvent) {
        event?.preventDefault();
        serverList.page.value = toolList.page.value = 1;
        const next = name.value.trim();
        if (query.value === next) void load();
        else query.value = next;
    }
    function open(kind: typeof dialog.value, item?: McpTool) {
        selected.value = item || null; modalError.value = null; dialog.value = kind;
        if (kind === 'register') draft.value = { name: '', endpoint: '', owner: '', environment: 1, credential_ref: '' };
        if (kind === 'publish') {
            review.value = item?.review_note || ''; confirmed.value = false;
        }
        if (kind === 'call') {
            argumentsText.value = '{}'; commandKey.value = requestKey(); sentArguments.value = ''; result.value = null; submitted.value = false;
        }
        if (kind === 'detail') detail.value = item?.snapshot;
    }
    function openServer(item: McpServer, edit = false) {
        currentServer.value = item;
        draft.value = { ...item };
        open(edit ? 'serverEdit' : 'serverDetail');
    }
    function serverStatus(item: McpServer) {
        if (item.builtin) return item.tool_count ? '内置 / 个人业务授权' : '暂未接入工具';
        return item.status ? '启用' : '停用';
    }
    function serverForm(item: McpServer, edit: boolean) {
        const fields: [string, string | number][] = [
            ['业务系统', item.business_system || '外部服务'], ['工具数', item.tool_count ?? '—'],
            ['环境', item.environment === 1 ? '测试' : '生产'], ['状态', serverStatus(item)],
            ['固定 MCP 地址', item.endpoint], ['凭据引用', item.credential_ref || '—'],
        ];
        return <form class="grid gap-4" onSubmit={event => edit ? void submit(event) : event.preventDefault()}>
            <div class="grid gap-4 sm:grid-cols-2">
                <Field label="服务名称" required={edit} readonly={!edit} maxlength={100} defaultValue={item.name}
                    onInput={event => draft.value.name = (event.target as HTMLInputElement).value} />
                <Field label="负责人" required={edit} readonly={!edit} maxlength={100} defaultValue={item.owner}
                    onInput={event => draft.value.owner = (event.target as HTMLInputElement).value} />
                {fields.map(([label, value]) => <div key={label} class={label === '固定 MCP 地址' ? 'sm:col-span-2' : ''}>
                    <div class="ui-field-label">{label}</div><div class="break-all text-sm">{value}</div>
                </div>)}
            </div>
            {edit && <Button type="submit" busy={pending.value} disabled={!draft.value.name.trim() || !draft.value.owner.trim()}>保存</Button>}
        </form>;
    }
    function confirm(title: string, description: string, execute: () => Promise<unknown>) {
        action.value = { title, description, execute }; open('action');
    }
    async function confirmServerDelete(item: McpServer) {
        if (pending.value) return;
        pending.value = true; error.value = null;
        try {
            const system = item.builtin ? item.business_system : undefined;
            const preview = await (system ? api.mcpBuiltinDeletePreview(system) : api.mcpServerDeletePreview(item.id));
            if (!alive) return;
            action.value = { title: '删除 MCP 服务', description: `确认删除“${item.name}”？历史调用记录保留。`,
                affectedTools: preview.tools, execute: () => system
                    ? api.mcpDeleteBuiltinServer(system, preview.version, preview.tools_digest)
                    : api.mcpDeleteServer(item.id, preview.version, preview.tools_digest) };
            open('action');
        } catch (failure) { if (alive) error.value = failure; }
        finally { if (alive) pending.value = false; }
    }
    async function mutate(work: () => Promise<unknown>) {
        pending.value = true; modalError.value = null;
        try { await work(); if (alive) { dialog.value = null; notifySuccess('操作已完成。'); await load(); } }
        catch (failure) { if (alive) modalError.value = failure; }
        finally { if (alive) pending.value = false; }
    }
    async function submit(event: Event) {
        event.preventDefault();
        if (dialog.value === 'serverEdit' && currentServer.value) {
            const server = currentServer.value;
            return mutate(() => api.mcpEditServer(server, draft.value.name.trim(), draft.value.owner.trim()));
        }
        if (dialog.value === 'register') return mutate(() => api.mcpRegister(draft.value));
        const item = selected.value;
        if (!item) return;
        if (dialog.value === 'publish') return mutate(() => api.mcpPublish(item.id, { version: item.version,
            acl: { users: [], roles: [], departments: [] },
            readonly_public_confirmed: confirmed.value, review_note: review.value }));
        pending.value = true; modalError.value = null;
        try {
            const args = JSON.parse(argumentsText.value);
            if (!args || typeof args !== 'object' || Array.isArray(args)) throw new Error('工具参数须为JSON对象。');
            if (sentArguments.value && sentArguments.value !== argumentsText.value) throw new Error('本次调用已提交；请关闭弹窗后重新发起新调用，避免复用调用键。');
            const alreadySent = !!sentArguments.value;
            sentArguments.value = argumentsText.value;
            const data = alreadySent ? await api.mcpCallState(item.id, commandKey.value) : await api.mcpCall(item.id, commandKey.value, args);
            if (alive) { submitted.value = data.status !== 1; result.value = data;
                const status = dictionaryLabel('mcp_call_status', data.status);
                if (data.status === 2) notifySuccess('工具调用成功');
                else if (data.status === 1) notifySuccess('调用已提交');
                else notifyError('工具调用未成功，' + status); }
        } catch (failure) { if (alive) modalError.value = failure instanceof SyntaxError ? new Error('JSON格式无效。') : failure; }
        finally { if (alive) pending.value = false; }
    }
    const json = (value: unknown) => JSON.stringify(value, null, 2);

    const registerPage = useEditorRoute({
        ready: () => !loading.value,
        active: () => ['register','detail','serverDetail','callDetail'].includes(dialog.value ?? ''),
        detail(id) {
            if (tab.value === 'servers') {
                const row = servers.value.find(item => item.id === id);
                if (!row) return false;
                openServer(row);
            } else if (tab.value === 'tools') {
                const row = tools.value.find(item => item.id === id);
                if (!row) return false;
                open('detail', row);
            } else if (tab.value === 'calls') {
                const row = calls.value.find(item => item.source + ':' + item.id === id);
                if (!row) return false;
                currentCall.value = row;
                open('callDetail');
            } else {
                const row = audits.value.find(item => item.id === id);
                if (!row) return false;
                open('detail');
                detail.value = row;
            }
            return true;
        },
        busy: () => pending.value,
        close() { dialog.value = null; },
        open(id) {
            if (id || tab.value !== 'servers' || !can(user.value,'mcp:edit')) return false;
            open('register');
            return true;
        },
    });

    return () => <>
        <PageHeader eyebrow="MCP 管理" title={{ tools: 'MCP 工具', servers: 'MCP 服务', audits: '管理审计', calls: '调用记录' }[tab.value]}
            action={tab.value === 'servers' && can(user.value,'mcp:edit')
                ? <Button onClick={() => registerPage()}><Plus size={14} />新增</Button> : undefined} />
        <Panel>
            {['tools', 'servers'].includes(tab.value) && <form class="system-filter-bar" onSubmit={search}>
                <label>{tab.value === 'tools' ? '工具名称' : '服务名称'}<input class="ui-input" placeholder="请输入（支持模糊查询）" maxlength={100} value={name.value} onInput={event => name.value = (event.target as HTMLInputElement).value} /></label>
                <div class="system-filter-actions"><Button type="submit" disabled={loading.value || pending.value}><Search size={14} />查询</Button><Button type="button" variant="secondary" disabled={loading.value || pending.value} onClick={() => { name.value = ''; search(); }}><RotateCcw size={14} />重置</Button></div>
            </form>}
            {(tab.value === 'calls' || tab.value === 'audits') && <form key={tab.value} class="system-filter-bar" onSubmit={event => {
                event.preventDefault();
                const form = new FormData(event.currentTarget as HTMLFormElement);
                const requestId = String(form.get('request_id')).trim();
                const status = String(form.get('status') || '');
                const action = String(form.get('action') || '').trim();
                page.value = 1;
                logFilters.value = { request_id: requestId, ...(status ? { status } : {}), ...(action ? { action } : {}) };
            }} onReset={() => { page.value = 1; logFilters.value = {}; }}>
                <label>请求 ID<input class="ui-input" name="request_id" maxlength={100} /></label>
                {tab.value === 'calls' ? <label>状态<select class="ui-select" name="status"><option value="">全部</option>{dictionaryOptions('mcp_call_status').map(({value, label}) => <option key={value} value={value}>{label}</option>)}</select></label>
                    : <label>动作前缀<input class="ui-input" name="action" maxlength={128} /></label>}
                <FilterActions disabled={loading.value || pending.value} />
            </form>}
            {error.value && <ErrorNotice error={error.value} />}

            <div class="table-scroll"><table class="ui-table">
                {tab.value === 'servers' ? <><thead><tr><th>序号</th><th>服务名称</th><th>业务系统</th><th>工具数</th><th>负责人</th><th>环境</th><th>固定地址</th><th class="text-center">状态</th><th class="text-center">操作</th></tr></thead>
                    <tbody>{serverList.visible.value.map((item, index) => <tr key={item.id}><td>{serverList.offset.value + index + 1}</td><td><DetailLink to={registerPage.detailTo(item.id)}>{item.name}</DetailLink></td><td>{item.business_system || '—'}</td><td>{item.tool_count ?? '—'}</td><td>{item.owner}</td><td>{item.environment === 1 ? '测试' : '生产'}</td><td class="break-all">{item.endpoint}</td><td class="text-center">{serverStatus(item)}</td><td class="text-center">
                        {can(user.value, 'mcp:edit') && (item.builtin ? user.value?.admin : canResource(user.value, 'mcp_server', item.id, 'edit')) &&
                            <Button variant="ghost" disabled={pending.value || (item.builtin && !item.editable)}
                                title={item.builtin && !item.editable ? '编辑内置服务需先完成 0038 迁移' : undefined}
                                onClick={() => openServer(item, true)}>编辑</Button>}
                        {!item.builtin && <>
                        <Button variant="ghost" onClick={() => confirm(item.status ? '停用服务' : '启用服务', `确认${item.status ? '停用' : '启用'}“${item.name}”？已发出的请求不撤销。`, () => api.mcpServerAction(item.id, item.status ? 'disable' : 'enable', item.version))}>{item.status ? '停用' : '启用'}</Button>
                        <Button variant="ghost" disabled={!item.status} onClick={() => confirm('发现工具', `连接“${item.name}”执行initialize和tools/list。发现变化只创建待审核快照，不自动扩大授权。`, () => api.mcpServerAction(item.id, 'discover', item.version))}>发现工具</Button>
                        {can(user.value,'mcp:edit') && canResource(user.value,'mcp_server',item.id,'edit') &&
                            <Button variant="ghost" disabled={pending.value} onClick={() => void confirmServerDelete(item)}>删除</Button>}
                        </>}
                        {item.builtin && user.value?.admin && can(user.value,'mcp:edit') &&
                            <Button variant="ghost" disabled={pending.value || !item.deletable} title={!item.deletable ? '需先完成本地 0034 迁移' : undefined}
                                onClick={() => void confirmServerDelete(item)}>删除</Button>}
                    </td></tr>)}</tbody></> : tab.value === 'tools' ? <><thead><tr><th>序号</th><th>工具</th><th>服务</th><th>版本ID</th><th class="text-center">状态</th><th class="text-center">操作</th></tr></thead>
                    <tbody>{toolList.visible.value.map((item, index) => <tr key={item.id}><td>{toolList.offset.value + index + 1}</td><td><DetailLink to={registerPage.detailTo(item.id)}>{item.name}</DetailLink></td><td>{item.server_name}</td><td title={item.digest}>{item.builtin ? '内置配置' : item.id}</td><td class="text-center">{item.builtin ? '按个人业务权限查询' : <>{['待审核', '已发布', '停用'][item.status]}{!item.server_status ? ' / 服务停用' : ''}</>}</td><td class="text-center">
                        {can(user.value,'mcp:publish') && canResource(user.value,'mcp_server',item.server_id,'publish') && !item.builtin && <><Button variant="ghost" onClick={() => open('publish', item)}>发布版本</Button><Button variant="ghost" disabled={item.status !== 1} onClick={() => confirm('停用工具', `确认停用“${item.name}”的当前版本？历史快照和调用记录保留。`, () => api.mcpDisable(item.id, item.version))}>停用</Button></>}
                        {!item.builtin && <Button variant="ghost" disabled={!item.available} onClick={() => open('call', item)}>调用</Button>}
                        {!item.builtin && can(user.value,'mcp:publish') && canResource(user.value,'mcp_server',item.server_id,'publish') &&
                            <Button variant="ghost" onClick={() => confirm('删除 MCP 工具', `确认删除“${item.name}”（版本 ${item.id}）？历史调用记录保留。`, () => api.mcpDeleteTool(item.id, item.version))}>删除</Button>}
                        {item.builtin && item.business_system && user.value?.admin && can(user.value,'mcp:publish') &&
                            <Button variant="ghost" disabled={pending.value || !item.deletable} title={!item.deletable ? '需先完成本地 0034 迁移' : undefined}
                                onClick={() => confirm('删除 MCP 工具', `确认删除“${item.name}”？`,
                                    () => api.mcpDeleteBuiltinTool(item.business_system!, item.id.slice('builtin:'.length), item.version))}>删除</Button>}
                    </td></tr>)}</tbody></> : tab.value === 'calls' ? <>
                    <thead><tr><th>请求 ID</th><th>调用人</th><th>调用来源</th><th>业务系统</th><th>工具名称</th><th>耗时</th><th class="text-center">状态</th><th>调用时间</th></tr></thead>
                    <tbody>{calls.value.map(item => <tr key={item.source + ':' + item.id}>
                        <td><DetailLink to={registerPage.detailTo(item.source + ':' + item.id)}>{item.request_id || item.id}</DetailLink></td>
                        <td>{item.user_name || item.user_id}</td><td>{dictionaryLabel('mcp_call_source', item.source)}</td><td>{item.business_system || '—'}</td>
                        <td>{item.tool_name || item.tool_id}</td><td>{duration(item)}</td>
                        <td class="text-center whitespace-nowrap">{callStatus(item.status)}</td><td>{shanghaiTime(item.created_at)}</td>
                    </tr>)}</tbody></> : <><thead><tr><th>请求 ID</th><th>序号</th><th>动作</th><th>目标</th><th>时间</th></tr></thead>
                    <tbody>{audits.value.map((item, index) => <tr key={item.id}><td><DetailLink to={registerPage.detailTo(item.id)}>{item.request_id || item.id}</DetailLink></td><td>{(page.value - 1) * PAGE_SIZE + index + 1}</td><td>{item.action}</td><td>{item.target_id}</td><td>{shanghaiTime(item.created_at)}</td></tr>)}</tbody></>}
            </table></div>
            {!loading.value && !(tab.value === 'tools' ? tools.value.length : tab.value === 'servers' ? servers.value.length : tab.value === 'calls' ? calls.value.length : audits.value.length) && <p class="p-6 text-center text-sm text-muted">暂无可查看的记录。</p>}
            {tab.value === 'servers' && <AccessPagination page={serverList.page.value} total={servers.value.length}
                loading={loading.value || pending.value} onPage={value => serverList.page.value = value}/>}
            {tab.value === 'tools' && <AccessPagination page={toolList.page.value} total={tools.value.length}
                loading={loading.value || pending.value} onPage={value => toolList.page.value = value}/>}
            {['calls', 'audits'].includes(tab.value) && <AccessPagination page={page.value} total={total.value} loading={loading.value} onPage={value => page.value = value} />}
        </Panel>
        {dialog.value && <Modal page={['register','detail','serverDetail','callDetail'].includes(dialog.value)} title={dialog.value === 'action' ? action.value?.title || '确认操作' : { callDetail: '调用详情', serverEdit: '编辑 MCP 服务', serverDetail: 'MCP 服务详情', register: '新增 MCP 服务', publish: '审核发布与授权', call: '手动调用只读工具', detail: '详情' }[dialog.value]} busy={pending.value} error={modalError.value} onClose={() => { dialog.value = null; result.value = null; }}
            v-slots={dialog.value === 'register' ? { footer: () =>
                <Button type="submit" form="mcp-register" busy={pending.value}>保存</Button> } : {}}>
            {dialog.value === 'callDetail' && currentCall.value ? callDetail(currentCall.value)
                : (dialog.value === 'serverDetail' || dialog.value === 'serverEdit') && currentServer.value
                ? serverForm(currentServer.value, dialog.value === 'serverEdit') : dialog.value === 'detail' ? <pre class="whitespace-pre-wrap break-all text-sm">{json(detail.value)}</pre> : dialog.value === 'action' ? <><p class="mb-4 text-sm">{action.value?.description}</p>
                {action.value?.affectedTools && <div class="mb-4 text-sm">
                    <p>{action.value.affectedTools.length ? `将一并删除以下 ${action.value.affectedTools.length} 个工具版本：` : '该服务下没有关联工具。'}</p>
                    <ul class="mt-2 max-h-60 list-disc overflow-auto pl-5">{action.value.affectedTools.map(item => <li key={item.id}>{item.name}（版本 {item.id}）</li>)}</ul>
                </div>}
                <Button busy={pending.value} onClick={() => { const work = action.value?.execute; if (work) void mutate(work); }}>确认</Button></> : <form id={dialog.value === 'register' ? 'mcp-register' : undefined} class="grid gap-4" onSubmit={event => void submit(event)}>
                {dialog.value === 'register' ? <>
                    <Field label="名称" required maxlength={100} onInput={event => draft.value.name = (event.target as HTMLInputElement).value} />
                    <Field label="负责人" required maxlength={100} onInput={event => draft.value.owner = (event.target as HTMLInputElement).value} />
                    <Field label="固定 MCP 地址" type="url" required hint="使用白名单内的 Streamable HTTP 地址，不含凭据或查询参数" onInput={event => draft.value.endpoint = (event.target as HTMLInputElement).value} />
                    <label class="grid gap-1 text-sm">环境<select class="ui-select" value={draft.value.environment} onChange={event => draft.value.environment = Number((event.target as HTMLSelectElement).value) as 1 | 2}><option value="1">测试</option><option value="2">生产</option></select></label>
                    <Field label="凭据引用（可选）" hint="填写服务端凭据引用名称，不填令牌" maxlength={100} onInput={event => draft.value.credential_ref = (event.target as HTMLInputElement).value} />
                </> : dialog.value === 'publish' ? <>
                    <p class="text-sm">{selected.value?.name} · 版本 {selected.value?.id}。发布仅更新版本；使用授权统一在系统管理的角色管理中配置。</p>
                    <Field label="核查依据" defaultValue={review.value} required minlength={5} maxlength={1000} onInput={event => review.value = (event.target as HTMLInputElement).value} />
                    <label class="flex items-start gap-2 text-sm"><input type="checkbox" required checked={confirmed.value} onChange={event => confirmed.value = (event.target as HTMLInputElement).checked} />已核查工具只访问公司公共资源且无写入副作用；不能只依据远端只读注解。</label>
                </> : <>
                    <p class="text-sm">{selected.value?.name} · 版本 {selected.value?.id}。参数将发送至该服务，结果仅在本弹窗显示。</p>
                    <details class="text-sm"><summary>查看输入契约</summary><pre class="whitespace-pre-wrap break-all">{json(selected.value?.snapshot.inputSchema)}</pre></details>
                    <label class="grid gap-1 text-sm">参数（JSON对象）<textarea class="ui-textarea" rows={6} value={argumentsText.value} readonly={!!sentArguments.value} onInput={event => argumentsText.value = (event.target as HTMLTextAreaElement).value} /></label>
                    <p class="text-sm text-muted">调用键：{commandKey.value}。结果未确认时请到调用记录核对，勿重复执行。</p>
                    {result.value && <pre class="whitespace-pre-wrap break-all text-sm">{json(result.value)}</pre>}
                </>}
                {dialog.value !== 'register' && <Button type="submit" busy={pending.value} disabled={dialog.value === 'call' && submitted.value}>{dialog.value === 'publish' ? '确认发布版本' : sentArguments.value ? '查询本次提交状态' : '确认调用'}</Button>}
            </form>}
        </Modal>}
    </>;
}, { name: 'McpSection', props: ['section'] });

export const McpPage = defineComponent((props: { section: 'tools' | 'servers' | 'audits' | 'calls' }) =>
    () => <McpSection key={props.section} section={props.section} />,
{ name: 'McpPage', props: ['section'] });

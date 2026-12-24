import { defineComponent, onBeforeUnmount, ref, shallowRef, toRefs, watch } from 'vue';
import { RouterLink } from 'vue-router';

import { Search, RotateCcw } from '@lucide/vue';

import { useAuth } from '../auth';
import { AccessPagination } from '../components/model-access';
import { Button, ErrorNotice, Field, Modal, PageHeader, Panel } from '../components/ui';
import { api } from '../lib/api';
import type { McpAudit, McpCall, McpServer, McpServerInput, McpTool } from '../lib/api';
import { requestKey } from '../lib/request-key';

const McpSection = defineComponent((props: { section: 'tools' | 'servers' | 'audits' | 'calls' }) => {
    const { user } = toRefs(useAuth());
    const tab = ref(props.section);
    const name = ref(''), query = ref('');
    const servers = ref<McpServer[]>([]), tools = ref<McpTool[]>([]);
    const calls = ref<McpCall[]>([]), audits = ref<McpAudit[]>([]);
    const page = ref(1), total = ref(0), loading = ref(false), pending = ref(false);
    const error = shallowRef<unknown>(null), modalError = shallowRef<unknown>(null), notice = ref('');
    const dialog = ref<'register' | 'publish' | 'call' | 'detail' | 'action' | null>(null);
    const selected = shallowRef<McpTool | null>(null);
    const action = shallowRef<{ title: string; description: string; execute: () => Promise<unknown> } | null>(null);
    const draft = ref<McpServerInput>({ name: '', endpoint: '', owner: '', environment: 1, credential_ref: '' });
    const users = ref(''), roles = ref(''), departments = ref(''), review = ref(''), confirmed = ref(false);
    const argumentsText = ref('{}'), commandKey = ref(''), sentArguments = ref(''), result = shallowRef<unknown>(null);
    const submitted = ref(false), detail = shallowRef<unknown>(null);
    let controller: AbortController | undefined;
    let alive = true;
    const states: Record<number, string> = { 1: '执行中', 2: '成功', 3: '空结果', 4: '拒绝', 5: '超时', 6: '上游失败', 7: '契约异常', 8: '中断，状态未知' };

    async function load() {
        controller?.abort();
        const current = new AbortController(); controller = current;
        loading.value = true; error.value = null;
        if (tab.value === 'servers') servers.value = [];
        if (tab.value === 'tools') tools.value = [];
        try {
            if (tab.value === 'servers') servers.value = (await api.mcpServers(current.signal, query.value)).items;
            else if (tab.value === 'tools') tools.value = (await api.mcpTools(current.signal, query.value)).items;
            else if (tab.value === 'calls') { const data = await api.mcpCalls(page.value, current.signal); calls.value = data.items; total.value = data.total; }
            else { const data = await api.mcpAudits(page.value, current.signal); audits.value = data.items; total.value = data.total; }
        } catch (failure) { if (!current.signal.aborted && alive) error.value = failure; }
        finally { if (controller === current && alive) loading.value = false; }
    }
    watch([tab, page, query], () => void load(), { immediate: true });
    onBeforeUnmount(() => { alive = false; controller?.abort(); });

    function search(event?: SubmitEvent) {
        event?.preventDefault();
        const next = name.value.trim();
        if (query.value === next) void load();
        else query.value = next;
    }
    function open(kind: typeof dialog.value, item?: McpTool) {
        selected.value = item || null; modalError.value = null; dialog.value = kind;
        if (kind === 'register') draft.value = { name: '', endpoint: '', owner: '', environment: 1, credential_ref: '' };
        if (kind === 'publish') {
            users.value = item?.acl?.users.join(',') || ''; roles.value = item?.acl?.roles.join(',') || '';
            departments.value = item?.acl?.departments.join(',') || ''; review.value = item?.review_note || ''; confirmed.value = false;
        }
        if (kind === 'call') {
            argumentsText.value = '{}'; commandKey.value = requestKey(); sentArguments.value = ''; result.value = null; submitted.value = false;
        }
        if (kind === 'detail') detail.value = item?.snapshot;
    }
    function confirm(title: string, description: string, execute: () => Promise<unknown>) {
        action.value = { title, description, execute }; open('action');
    }
    async function mutate(work: () => Promise<unknown>) {
        pending.value = true; modalError.value = null;
        try { await work(); if (alive) { dialog.value = null; notice.value = '操作已完成。'; await load(); } }
        catch (failure) { if (alive) modalError.value = failure; }
        finally { if (alive) pending.value = false; }
    }
    const ids = (value: string) => [...new Set(value.split(/[,，\s]+/).filter(Boolean))];
    async function submit(event: Event) {
        event.preventDefault();
        if (dialog.value === 'register') return mutate(() => api.mcpRegister(draft.value));
        const item = selected.value;
        if (!item) return;
        if (dialog.value === 'publish') return mutate(() => api.mcpPublish(item.id, { version: item.version,
            acl: { users: ids(users.value), roles: ids(roles.value), departments: ids(departments.value) },
            readonly_public_confirmed: confirmed.value, review_note: review.value }));
        pending.value = true; modalError.value = null;
        try {
            const args = JSON.parse(argumentsText.value);
            if (!args || typeof args !== 'object' || Array.isArray(args)) throw new Error('工具参数须为JSON对象。');
            if (sentArguments.value && sentArguments.value !== argumentsText.value) throw new Error('本次调用已提交；请关闭弹窗后重新发起新调用，避免复用调用键。');
            const alreadySent = !!sentArguments.value;
            sentArguments.value = argumentsText.value;
            const data = alreadySent ? await api.mcpCallState(item.id, commandKey.value) : await api.mcpCall(item.id, commandKey.value, args);
            if (alive) { submitted.value = data.status !== 1; result.value = data; }
        } catch (failure) { if (alive) modalError.value = failure instanceof SyntaxError ? new Error('JSON格式无效。') : failure; }
        finally { if (alive) pending.value = false; }
    }
    const json = (value: unknown) => JSON.stringify(value, null, 2);

    return () => <>
        <PageHeader eyebrow="MCP 管理" title={{ tools: 'MCP 工具', servers: 'MCP 服务', audits: '管理审计', calls: '调用记录' }[tab.value]} />
        <Panel>
            {['tools', 'servers'].includes(tab.value) && <form class="system-filter-bar" onSubmit={search}>
                <label>{tab.value === 'tools' ? '工具名称' : '服务名称'}<input class="ui-input" placeholder="请输入（支持模糊查询）" maxlength={100} value={name.value} onInput={event => name.value = (event.target as HTMLInputElement).value} /></label>
                <div class="system-filter-actions"><Button type="submit" disabled={loading.value || pending.value}><Search size={14} />查询</Button><Button type="button" variant="secondary" disabled={loading.value || pending.value} onClick={() => { name.value = ''; search(); }}><RotateCcw size={14} />重置</Button></div>
                {tab.value === 'servers' && user.value?.admin && <Button type="button" onClick={() => open('register')}>登记服务</Button>}
            </form>}
            {error.value && <ErrorNotice error={error.value} />}
            {notice.value && <p role="status" class="p-3 text-sm">{notice.value}</p>}
            <div class="table-scroll"><table class="ui-table">
                {tab.value === 'servers' ? <><thead><tr><th>序号</th><th>服务名称</th><th>业务系统</th><th>工具数</th><th>负责人</th><th>环境</th><th>固定地址</th><th class="text-center">状态</th><th class="text-center">操作</th></tr></thead>
                    <tbody>{servers.value.map((item, index) => <tr key={item.id}><td>{index + 1}</td><td>{item.name}</td><td>{item.business_system || '—'}</td><td>{item.tool_count ?? '—'}</td><td>{item.owner}</td><td>{item.environment === 1 ? '测试' : '生产'}</td><td class="break-all">{item.endpoint}</td><td class="text-center">{item.builtin ? (item.tool_count ? '内置 / 个人业务授权' : '暂未接入工具') : item.status ? '启用' : '停用'}</td><td class="text-center">
                        {item.builtin ? (item.tool_count ? <RouterLink to="/security" class="ui-button ui-button--ghost">前往授权</RouterLink> : <span class="text-muted">待接入</span>) : <>
                        <Button variant="ghost" onClick={() => confirm(item.status ? '停用服务' : '启用服务', `确认${item.status ? '停用' : '启用'}“${item.name}”？已发出的请求不撤销。`, () => api.mcpServerAction(item.id, item.status ? 'disable' : 'enable', item.version))}>{item.status ? '停用' : '启用'}</Button>
                        <Button variant="ghost" disabled={!item.status} onClick={() => confirm('发现工具', `连接“${item.name}”执行initialize和tools/list。发现变化只创建待审核快照，不自动扩大授权。`, () => api.mcpServerAction(item.id, 'discover', item.version))}>发现工具</Button>
                        </>}
                    </td></tr>)}</tbody></> : tab.value === 'tools' ? <><thead><tr><th>序号</th><th>工具</th><th>服务</th><th>版本ID</th><th class="text-center">状态</th><th class="text-center">操作</th></tr></thead>
                    <tbody>{tools.value.map((item, index) => <tr key={item.id}><td>{index + 1}</td><td>{item.name}</td><td>{item.server_name}</td><td title={item.digest}>{item.builtin ? '内置配置' : item.id}</td><td class="text-center">{item.builtin ? '按个人业务权限查询' : <>{['待审核', '已发布', '停用'][item.status]}{!item.server_status ? ' / 服务停用' : ''}</>}</td><td class="text-center">
                        <Button variant="ghost" onClick={() => open('detail', item)}>契约详情</Button>
                        {user.value?.admin && !item.builtin && <><Button variant="ghost" onClick={() => open('publish', item)}>发布授权</Button><Button variant="ghost" disabled={item.status !== 1} onClick={() => confirm('停用工具', `确认停用“${item.name}”的当前版本？历史快照和调用记录保留。`, () => api.mcpDisable(item.id, item.version))}>停用</Button></>}
                        {item.builtin ? <><RouterLink to="/security" class="ui-button ui-button--ghost">业务授权</RouterLink><RouterLink to="/chat" class="ui-button ui-button--ghost">前往 Chat</RouterLink></> : <Button variant="ghost" disabled={!item.available} onClick={() => open('call', item)}>调用</Button>}
                    </td></tr>)}</tbody></> : tab.value === 'calls' ? <><thead><tr><th>序号</th><th>工具版本</th><th>员工</th><th>请求ID</th><th>耗时</th><th class="text-center">状态</th><th class="text-center">操作</th></tr></thead>
                    <tbody>{calls.value.map((item, index) => <tr key={item.id}><td>{(page.value - 1) * 20 + index + 1}</td><td>{item.tool_id}</td><td>{item.user_id}</td><td>{item.request_id}</td><td>{item.elapsed_ms} ms</td><td class="text-center">{states[item.status]}</td><td class="text-center"><Button variant="ghost" onClick={() => { open('detail'); detail.value = item; }}>详情</Button></td></tr>)}</tbody></> : <><thead><tr><th>序号</th><th>动作</th><th>目标</th><th>时间</th><th>请求ID</th><th class="text-center">操作</th></tr></thead>
                    <tbody>{audits.value.map((item, index) => <tr key={item.id}><td>{(page.value - 1) * 20 + index + 1}</td><td>{item.action}</td><td>{item.target_id}</td><td>{item.created_at}</td><td>{item.request_id}</td><td class="text-center"><Button variant="ghost" onClick={() => { open('detail'); detail.value = item; }}>详情</Button></td></tr>)}</tbody></>}
            </table></div>
            {!loading.value && !(tab.value === 'tools' ? tools.value.length : tab.value === 'servers' ? servers.value.length : tab.value === 'calls' ? calls.value.length : audits.value.length) && <p class="p-6 text-center text-sm text-muted">暂无可查看的记录。</p>}
            {['calls', 'audits'].includes(tab.value) && <AccessPagination page={page.value} total={total.value} loading={loading.value} onPage={value => page.value = value} />}
        </Panel>
        {dialog.value && <Modal title={dialog.value === 'action' ? action.value?.title || '确认操作' : { register: '登记 MCP 服务', publish: '审核发布与授权', call: '手动调用只读工具', detail: '详情' }[dialog.value]} busy={pending.value} error={modalError.value} onClose={() => { dialog.value = null; result.value = null; }}>
            {dialog.value === 'detail' ? <pre class="whitespace-pre-wrap break-all text-sm">{json(detail.value)}</pre> : dialog.value === 'action' ? <><p class="mb-4 text-sm">{action.value?.description}</p><Button busy={pending.value} onClick={() => { const work = action.value?.execute; if (work) void mutate(work); }}>确认</Button></> : <form class="grid gap-4" onSubmit={event => void submit(event)}>
                {dialog.value === 'register' ? <>
                    <Field label="名称" required maxlength={100} onInput={event => draft.value.name = (event.target as HTMLInputElement).value} />
                    <Field label="负责人" required maxlength={100} onInput={event => draft.value.owner = (event.target as HTMLInputElement).value} />
                    <Field label="固定 MCP 地址" type="url" required hint="使用白名单内的 Streamable HTTP 地址，不含凭据或查询参数" onInput={event => draft.value.endpoint = (event.target as HTMLInputElement).value} />
                    <label class="grid gap-1 text-sm">环境<select class="ui-select" value={draft.value.environment} onChange={event => draft.value.environment = Number((event.target as HTMLSelectElement).value) as 1 | 2}><option value="1">测试</option><option value="2">生产</option></select></label>
                    <Field label="凭据引用（可选）" hint="填写服务端凭据引用名称，不填令牌" maxlength={100} onInput={event => draft.value.credential_ref = (event.target as HTMLInputElement).value} />
                </> : dialog.value === 'publish' ? <>
                    <p class="text-sm">{selected.value?.name} · 版本 {selected.value?.id}。用户、角色、直属部门任意一项命中即可使用；不自动包含下级部门。</p>
                    <Field label="用户 ID" defaultValue={users.value} hint="多个ID使用逗号分隔。" onInput={event => users.value = (event.target as HTMLInputElement).value} />
                    <Field label="角色 ID" defaultValue={roles.value} onInput={event => roles.value = (event.target as HTMLInputElement).value} />
                    <Field label="直属部门 ID" defaultValue={departments.value} onInput={event => departments.value = (event.target as HTMLInputElement).value} />
                    <Field label="核查依据" defaultValue={review.value} required minlength={5} maxlength={1000} onInput={event => review.value = (event.target as HTMLInputElement).value} />
                    <label class="flex items-start gap-2 text-sm"><input type="checkbox" required checked={confirmed.value} onChange={event => confirmed.value = (event.target as HTMLInputElement).checked} />已核查工具只访问公司公共资源且无写入副作用；不能只依据远端只读注解。</label>
                </> : <>
                    <p class="text-sm">{selected.value?.name} · 版本 {selected.value?.id}。参数将发送至该服务，结果仅在本弹窗显示。</p>
                    <details class="text-sm"><summary>查看输入契约</summary><pre class="whitespace-pre-wrap break-all">{json(selected.value?.snapshot.inputSchema)}</pre></details>
                    <label class="grid gap-1 text-sm">参数（JSON对象）<textarea class="ui-textarea" rows={6} value={argumentsText.value} readonly={!!sentArguments.value} onInput={event => argumentsText.value = (event.target as HTMLTextAreaElement).value} /></label>
                    <p class="text-sm text-muted">调用键：{commandKey.value}。结果未确认时请到调用记录核对，勿重复执行。</p>
                    {result.value && <pre class="whitespace-pre-wrap break-all text-sm">{json(result.value)}</pre>}
                </>}
                <Button type="submit" busy={pending.value} disabled={dialog.value === 'call' && submitted.value}>{dialog.value === 'register' ? '保存登记' : dialog.value === 'publish' ? '确认发布授权' : sentArguments.value ? '查询本次提交状态' : '确认调用'}</Button>
            </form>}
        </Modal>}
    </>;
}, { name: 'McpSection', props: ['section'] });

export const McpPage = defineComponent((props: { section: 'tools' | 'servers' | 'audits' | 'calls' }) =>
    () => <McpSection key={props.section} section={props.section} />,
{ name: 'McpPage', props: ['section'] });

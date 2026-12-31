export interface User {
    id: string;
    username: string;
    display_name: string;
    admin: boolean;
    environment: number;
    department_id: string;
    role_ids: number[];
    permissions: string[];
    managed_department_ids: string[];
    resource_access: ResourceScope[];
    permission_sources: { permission: string; source: string; id?: string; valid_until?: string }[];
    log_access: { data_kind:string; users:string[]; departments:string[] }[];
}

export interface PersonalProfile {
    id: string; username: string; display_name: string; status: number;
    departments: { id: string; name: string; status: number; primary: boolean }[];
    roles: { id: number; name: string }[];
    login_methods: string[];
}

export interface ManagedUser {
    id: string;
    username: string;
    display_name: string;
    department_id: string;
    status: number;
    role_ids: (number | string)[];
    managed_department_ids: string[];
    version: number;
    department_ids?: string[];
}

export interface UserPage { items: ManagedUser[]; total: number; page: number; page_size: number }
export interface BusinessResourceId { tenant_id: string; id: string }
export interface BusinessResource extends BusinessResourceId { code: string; name: string; status: string }
export interface BusinessBinding { id: string }
export interface BusinessAccount extends BusinessBinding { username: string; display_name: string; status: number }
export interface BusinessAccountSummary { user_id: string; account: BusinessAccount | null; unavailable: boolean }
export interface BusinessAccountPage { items: BusinessAccount[]; total: number; page: number; page_size: number }
export interface BusinessResolvedScope {
    binding: BusinessBinding | null; business_user: (BusinessBinding & { username: string; display_name: string }) | null;
    business_admin: boolean; all_resources: boolean; owners_all: boolean; warehouses_all: boolean;
    source_digest: string; owners: BusinessResourceId[]; warehouses: BusinessResourceId[];
}
export interface BusinessScope extends BusinessResolvedScope {
    user_id: string; source_changed: boolean; binding_error: string | null; version: number;
}
export interface BusinessResourcePage { items: BusinessResource[]; total: number; page: number; page_size: number }
export interface BusinessAuthorization {
    renewal?: { available: boolean; enabled: boolean; status: 'active' | 'paused' | 'retry' | 'off'; reason: string; last: number | null };
    resources?: { owners: number | null; warehouses: number | null; oms_access: boolean; proxy_permission: boolean;
        admin: boolean; owner_ids: string[]; owner_options: { id: string; name: string; uid: string }[]; selected: string | null } | null;
    status: 'unbound' | 'unauthorized' | 'authorized' | 'expired';
    account: { id: string; username: string; display_name: string } | null;
    expires_at: number | null; ready: boolean;
}
export interface Department { id: string; name: string; status: number; version: number; parent_id: string; parent_outside_scope: boolean }
export interface DirectorySyncResult {
    departments: number; users: number; created_users: number; updated_users: number; disabled_users: number;
    skipped_users: number; missing_users: number; missing_departments: number; outside_parent_departments: number;
}
export interface Role { id: number | string; name: string; permissions: string[]; data_scope: string }
export interface IdentityAudit {
    id: string; action: string; target_id: string; actor_id: string; actor_name: string; target_name: string;
    created_at: string; request_id: string; details: Record<string, unknown> | null;
}

export interface Health {
    service: string;
    status: 'ok' | 'ready' | 'not_ready';
    checks?: Record<string, 'ok' | 'not_configured' | 'unavailable' | 'version_mismatch'>;
}

export interface ProviderModel {
    id: string;
    name: string | null;
    context_window: number | null;
    max_output_tokens: number | null;
    status: number;
    version: number;
    catalog_source: number;
}

export interface ProviderOverview {
    provider: 'deepseek' | 'qwen';
    name: string;
    base_url: string;
    configured: boolean;
    status: 'not_configured' | 'connected' | 'unverified' | 'auth_failed' | 'unavailable' | 'disabled';
    enabled: boolean;
    timeout_seconds: number;
    version: number;
    access_mode: 'administrator_only';
    models: ProviderModel[];
}

export interface DebugChatResult {
    model: string;
    content: string;
    finish_reason: string;
    usage: { prompt_tokens: number; completion_tokens: number; total_tokens: number };
}

export type ModelCurrency = 'CNY' | 'USD';
export type ApplicationStatus = '' | 'pending' | 'approved' | 'rejected' | 'cancelled';
export interface Paged<T> { items: T[]; total: number; page: number; page_size: number }
export interface ModelRoute {
    id: string; version: number; resource_id: string; provider: string; model: string;
    destination: string; data_policy: string; fallback: string;
    system_prompt?: string;
    fallback_snapshot?: { resource_id: string; provider_code: string; model_code: string; base_url: string;
        price: ModelPriceInput } | null;
}
export interface ModelPriceInput {
    currency: ModelCurrency; input_per_million: string; output_per_million: string;
    max_output_tokens: number; source: string;
}
export interface ModelProduct {
    id: string; code: string; name: string; status: number; version: number; available: boolean;
    route: ModelRoute | null;
    access?: CatalogAccess;
    price?: { currency: ModelCurrency; input_per_million: string; output_per_million: string; max_output_tokens: number; source: string; status: number; version: number } | null;
}
export interface CatalogAccess {
    application_status: Exclude<ApplicationStatus, ''> | null;
    grant_status: 'active' | 'expired' | 'revoked' | null;
    monthly_budget: string | null; currency: ModelCurrency | null; valid_until: string | null; current_version: boolean;
}
export interface ModelDeployment { id: string; name: string; model: string; provider: string }
export interface CompanyModelBudget { currency: ModelCurrency; monthly_limit: string; status: number; version: number }
export interface ModelApplication {
    id: string; applicant_id: string; applicant_name: string; department_id: string;
    product_id: string; product_code: string; product_name: string; route: ModelRoute;
    requested_monthly_budget: string; currency: ModelCurrency; reason: string; estimated_usage: string;
    valid_until: string; status: Exclude<ApplicationStatus, ''>; version: number; created_at: string;
    decision: { reason: string; actor: string; created_at: string; approved_monthly_budget: string | null; valid_until: string | null } | null;
    grant?: ModelGrant | null;
}
export interface ModelGrant {
    id: string; application_id: string; user_id: string; applicant_name: string; product_code: string; product_name: string;
    route: ModelRoute; status: 'active' | 'revoked' | 'expired' | 'suspended'; version: number;
    monthly_budget: string; currency: ModelCurrency; effective_monthly_cap: string;
    valid_from: string; valid_until: string; revoke_reason: string | null; invocation_available: boolean;
}
export interface ApplyModelInput {
    product_id: string; route_id: string; requested_monthly_budget: string; currency: ModelCurrency;
    valid_until: string; reason: string; estimated_usage: string; request_key: string;
}
export interface ModelDecisionInput {
    decision: 'approve' | 'reject'; approved_monthly_budget?: string; valid_until?: string;
    reason: string; request_key: string; version: number;
}

export interface VirtualKeyInfo {
    version: number;
    key: { id: string; public_id: string; status: 'active' | 'revoked' | 'expired'; valid_until: string; scope: string; retrievable: boolean; app_id:string; access_group_id:string; allowed_models:string[] } | null;
}
export interface EmployeeKey {
    user_id: string; version: number; key: NonNullable<VirtualKeyInfo['key']>;
    employee: { username: string; display_name: string; status: number; department_name: string } | null;
    created_at: string; last_used_at: string | null;
}
export interface ApplicationUsage {
    app_id: string; attempts: number; settled: string; reserved: string; pending_attempts: number;
}
export interface UsageAttempt {
    usage_kind?: 'routing'|'chat'|'agent'|'skill'|'knowledge';
    user_name: string; product_name: string;
    id: string; user_id: string; department_id: string; product_id: string; route_id: string; request_key: string;
    status: 'pending_reconciliation' | 'settled' | 'reconciled'; currency: ModelCurrency;
    reserved_amount: string; cost_amount: string; prompt_tokens: number; completion_tokens: number;
    error_code: string; version: number; created_at: string;
    source_currency: ModelCurrency; source_reserved_amount: string; source_cost_amount: string;
    exchange: { multiplier: string; usd_cny: string; version: number; source: string } | null;
    routing?: { requested_model: string; route_version: number; root_attempt_id: string;
        actual_deployment: { resource_id: string; provider: string; model: string };
        provider_request_id: string; fallback_reason: string } | null;
}
export interface BudgetCurrency {
    currency: ModelCurrency; usd_cny: string; source: string; version: number; currency_locked: boolean;
    rate_date: string | null; fetched_at: string | null; rate_available: boolean;
}
export interface UsageTrend {
    days: 7 | 30; currency: ModelCurrency; timezone: string;
    points: { date: string; calls: number; input_tokens: number; output_tokens: number; cost: string; cumulative_cost: string; pending: string; pending_calls: number }[];
}
export interface InvocationBudget {
    id: string; scope: 2 | 3 | 5; subject_id: string; subject_name: string; currency: ModelCurrency; monthly_limit: string; status: number; version: number;
}
export interface InvocationPrice {
    id: string; route_id: string; currency: ModelCurrency; input_per_million: string; output_per_million: string;
    reserve_per_call?: string; max_output_tokens: number; status: number; source: string; version: number;
}

export interface KeyTestContext {
    remaining_amount: string; reserve_per_call: string; currency: ModelCurrency; max_tokens: number;
}
export interface KeyTestResult {
    id: string; model: string; choices: { message: { content: string }; finish_reason: string }[];
    usage: { prompt_tokens: number; completion_tokens: number; total_tokens: number };
    estimated_cost: string | null; currency: string | null;
}

export interface ChatModel {
    code: string; name: string; actual_model: string; max_tokens: number; currency: string;
}
export type ChatMode = 'auto' | 'chat' | 'skill' | 'agent' | 'knowledge';
export interface ChatConfig {
    request_mode: ChatMode; execution_mode: ChatMode; model?:string; skill_id?:string;
    knowledge_base_id?:string; agent_id?:string; agent_name?:string; version_no?:number;
    run_id?:string; parent_run_id?:string; sources?:string[];
}
export interface ChatConversation {
    chat_config?:ChatConfig;
    id: string; title: string; version: number; active_run_id: string | null; updated_at: string;
}
export interface ChatMessage {
    chat_config?:ChatConfig;
    id: string; sequence: number; role: 'user' | 'assistant'; content: string; run_id: string;
    in_context: boolean; model: string; actual_model: string; status: string;
    fallback?: boolean;
    feedback_rating?: 0 | 1 | 2;
    created_at: string;
    skill?: ChatSkill | null;
}
export interface ChatDetail extends ChatConversation { has_more: boolean; messages: ChatMessage[]; feedback_enabled?: boolean }
export interface ChatRun {
    id: string; conversation_id: string; message_id: string; status: string; content: string;
    model: string; actual_model: string; cancel_requested: boolean; attempt_id: string | null;
    error_code: string; error_message: string;
    usage: { prompt_tokens: number; completion_tokens: number; cost_amount: string | null; currency: string; pending: boolean } | null;
    fallback?: boolean; fallback_reason?: string; root_attempt_id?: string | null;
    attempts?: { id: string; routing: UsageAttempt['routing']; pending: boolean; error_code: string;
        prompt_tokens: number; completion_tokens: number; reserved_amount: string; currency: string; cost_amount: string | null }[];
    execution_trace: ChatExecutionStep[] | null;
    skill?: ChatSkill | null;
}
export interface ChatExecutionStep {
    id: string; parent_id?: string; kind: 'discovery' | 'model' | 'mcp'; name: string; title: string;
    status: string; started_at: string; ended_at?: string; duration_ms?: number; error_code?: string;
    server?: string; business_system?: string; provider?: string; round?: number; fallback?: boolean;
    tool_count?: number; tool_calls?: number; result_bytes?: number;
    attempt_id?: string; total?: number; current?: number; returned?: number; has_more?: boolean; next_page?: number;
}
export interface ChatSkill { id: string; version_id: string; code: string; name: string; version: number }
export interface SkillContent {
    code: string; name: string; description: string; instructions: string; tools: string[]; example: string;
}
export interface SkillSummary {
    id: string; code: string; name: string; description: string; status: number;
    version: number; published_version: number; pending: boolean; updated_at: string;
}
export interface SkillDetail extends SkillContent {
    id: string; status: number; version: number; published_version: number; role_ids: string[];
}
export interface SkillVersion extends SkillContent, ChatSkill { created_at?: string }
export interface SkillAudit {
    skill_name: string;
    id: string; action: string; actor: string; created_at: string; request_id: string;
    details: Record<string, unknown> & { changes?: Record<string, { before: unknown; after: unknown }> };
}
export interface SkillOptions { tools: { name: string; title: string }[]; roles: { id: string; name: string }[] }
export interface ChatRunInput { request_mode?: ChatMode; parent_run_id?:string; knowledge_base_id?:string; routing_attempt?:string; request_key: string; model: string; content: string; max_tokens: number; regenerate: boolean; skill_id?: string }

export class ApiError extends Error {
    status: number;
    code: string;
    requestId?: string;

    constructor(status: number, code: string, message: string, requestId?: string) {
        super(message);
        this.name = 'ApiError';
        this.status = status;
        this.code = code;
        this.requestId = requestId;
    }
}

async function request<T>(path: string, options: RequestInit & { timeoutMs?: number } = {}): Promise<T> {
    const { timeoutMs = 15000, ...fetchOptions } = options;
    let response: Response;
    try {
        response = await fetch(path, {
            ...fetchOptions,
            credentials: 'same-origin',
            cache: 'no-store',
            signal: options.signal ? AbortSignal.any([options.signal, AbortSignal.timeout(timeoutMs)]) : AbortSignal.timeout(timeoutMs),
            headers: {
                ...(options.body ? { 'Content-Type': 'application/json' } : {}),
                'X-Requested-With': 'XMLHttpRequest',
                ...options.headers,
            },
        });
    } catch (error) {
        if (error instanceof DOMException && error.name === 'AbortError') throw error;
        throw new ApiError(0, 'network_unavailable', '暂时无法连接服务，请稍后重试');
    }
    if (!response.ok) {
        const body = await response.json().catch(() => null);
        if (body?.error?.code === 'login_required') window.dispatchEvent(new Event('blm:session-expired'));
        throw new ApiError(
            response.status,
            body?.error?.code ?? 'request_failed',
            body?.error?.message ?? '服务暂不可用，请稍后重试',
            body?.request_id ?? response.headers.get('X-Request-ID') ?? undefined,
        );
    }
    if (response.status === 204) return undefined as T;
    return response.json() as Promise<T>;
}

export const api = {
    businessAuthorization: (signal?: AbortSignal) => request<BusinessAuthorization>('/api/v1/mcp/business/authorization', { signal, timeoutMs: 30000 }),
    authorizeBusiness: (password: string, auto_renew: boolean) => request<{ status: string; expires_at: number }>('/api/v1/mcp/business/authorization/login', { method: 'POST', body: JSON.stringify({ password, auto_renew }), timeoutMs: 30000 }),
    selectOms: (owner_id: string | null) => request('/api/v1/mcp/business/authorization/select', { method: 'POST', body: JSON.stringify({ owner_id }) }),
    disableBusinessRenewal: () => request('/api/v1/mcp/business/authorization/disable-renewal', { method: 'POST' }),
    revokeBusinessAuthorization: () => request<{ status: string }>('/api/v1/mcp/business/authorization/revoke', { method: 'POST' }),
    businessScope: (id: string, signal?: AbortSignal) => request<BusinessScope>(`/api/v1/mcp/business/users/${encodeURIComponent(id)}/scope`, { signal, timeoutMs: 30000 }),
    businessResources: (kind: 'owner' | 'warehouse', page: number, query: string, signal?: AbortSignal) => request<BusinessResourcePage>(`/api/v1/mcp/business/resources?${new URLSearchParams({ kind, page: String(page), query })}`, { signal, timeoutMs: 30000 }),
    businessAccounts: (page: number, query: string, signal?: AbortSignal) => request<BusinessAccountPage>(`/api/v1/mcp/business/accounts?${new URLSearchParams({ page: String(page), query })}`, { signal, timeoutMs: 30000 }),
    businessBindings: (ids: string[], signal?: AbortSignal) => request<{ items: BusinessAccountSummary[] }>(`/api/v1/mcp/business/bindings?${new URLSearchParams(ids.map(id => ['user_ids', id]))}`, { signal, timeoutMs: 30000 }),
    businessAccountScope: (id: string, signal?: AbortSignal) => request<BusinessResolvedScope>(`/api/v1/mcp/business/accounts/${encodeURIComponent(id)}/scope`, { signal, timeoutMs: 30000 }),
    saveBusinessScope: (id: string, body: { version: number; source_digest: string; binding: BusinessBinding | null; confirmed: true }) => request<{ version: number }>(`/api/v1/mcp/business/users/${encodeURIComponent(id)}/scope`, { method: 'POST', body: JSON.stringify(body), timeoutMs: 30000 }),
    mcpServers: (signal?: AbortSignal, name = '') => request<{ items: McpServer[] }>(`/api/v1/mcp/servers?name=${encodeURIComponent(name)}`, { signal }),
    mcpTools: (signal?: AbortSignal, name = '') => request<{ items: McpTool[] }>(`/api/v1/mcp/tools?name=${encodeURIComponent(name)}`, { signal }),
    mcpCalls: (page: number, signal?: AbortSignal, filters: Record<string, string> = {}) => request<Paged<McpCall>>(`/api/v1/mcp/calls?${new URLSearchParams({ page: String(page), ...filters })}`, { signal }),
    mcpAudits: (page: number, signal?: AbortSignal, filters: Record<string, string> = {}) => request<Paged<McpAudit>>(`/api/v1/mcp/audits?${new URLSearchParams({ page: String(page), ...filters })}`, { signal }),
    mcpEditServer: (item: McpServer, name: string, owner: string) => {
        const path = item.builtin ? `builtin/servers/${item.business_system?.toLowerCase()}` : `servers/${item.id}`;
        return request<{ version: number }>(`/api/v1/mcp/${path}/edit`, {
            method: 'POST', body: JSON.stringify({ version: item.version, name, owner }),
        });
    },
    mcpRegister: (body: McpServerInput) => request<{ id: string }>('/api/v1/mcp/servers', { method: 'POST', body: JSON.stringify(body) }),
    mcpServerAction: (id: string, action: 'enable' | 'disable' | 'discover', version: number) => request<{ added?: number; discovered?: number }>(`/api/v1/mcp/servers/${encodeURIComponent(id)}/${action}`, { method: 'POST', body: JSON.stringify({ version }), timeoutMs: 35000 }),
    mcpServerDeletePreview: (id: string) => request<{ version: number; tools_digest: string; tools: { id: string; name: string; version: number }[] }>(`/api/v1/mcp/servers/${encodeURIComponent(id)}/delete-preview`),
    mcpDeleteServer: (id: string, version: number, tools_digest: string) => request<{ deleted_tool_count: number }>(`/api/v1/mcp/servers/${encodeURIComponent(id)}/delete`, { method: 'POST', body: JSON.stringify({ version, tools_digest }) }),
    mcpBuiltinDeletePreview: (system: string) => request<{ version: number; tools_digest: string; tools: { id: string; name: string }[] }>(`/api/v1/mcp/builtin/servers/${encodeURIComponent(system.toLowerCase())}/delete-preview`),
    mcpDeleteBuiltinServer: (system: string, version: number, tools_digest: string) => request<{ deleted_tool_count: number }>(`/api/v1/mcp/builtin/servers/${encodeURIComponent(system.toLowerCase())}/delete`, { method: 'POST', body: JSON.stringify({ version, tools_digest }) }),
    mcpDeleteBuiltinTool: (system: string, name: string, version: number) => request<void>(`/api/v1/mcp/builtin/servers/${encodeURIComponent(system.toLowerCase())}/tools/${encodeURIComponent(name)}/delete`, { method: 'POST', body: JSON.stringify({ version }) }),
    mcpPublish: (id: string, body: { version: number; acl: McpAcl; readonly_public_confirmed: boolean; review_note: string }) => request<void>(`/api/v1/mcp/tools/${encodeURIComponent(id)}/publish`, { method: 'POST', body: JSON.stringify(body) }),
    mcpDisable: (id: string, version: number) => request<void>(`/api/v1/mcp/tools/${encodeURIComponent(id)}/disable`, { method: 'POST', body: JSON.stringify({ version }) }),
    mcpDeleteTool: (id: string, version: number) => request<void>(`/api/v1/mcp/tools/${encodeURIComponent(id)}/delete`, { method: 'POST', body: JSON.stringify({ version }) }),
    mcpCall: (id: string, request_key: string, args: Record<string, unknown>) => request<{ id: string; status: number; replayed: boolean; result: unknown }>(`/api/v1/mcp/tools/${encodeURIComponent(id)}/call`, { method: 'POST', body: JSON.stringify({ request_key, arguments: args }), timeoutMs: 35000 }),
    mcpCallState: (id: string, key: string) => request<{ id: string; status: number; replayed: boolean; result: unknown }>(`/api/v1/mcp/tools/${encodeURIComponent(id)}/calls/${encodeURIComponent(key)}`),
    chatModels: (signal?: AbortSignal) => request<{ items: ChatModel[] }>('/api/v1/chat/models', { signal }),
    skillList: (page: number, signal?: AbortSignal, query = '') => request<Paged<SkillSummary>>(`/api/v1/skills?page=${page}&query=${encodeURIComponent(query)}`, { signal }),
    availableSkills: (page: number, signal?: AbortSignal, query = '') => request<Paged<SkillVersion>>(`/api/v1/skills/available?page=${page}&query=${encodeURIComponent(query)}`, { signal }),
    availableSkill: (id: string, signal?: AbortSignal, references = false) => request<SkillVersion & { linked_tools?: SkillOptions['tools'] }>(`/api/v1/skills/available/${encodeURIComponent(id)}${references ? '?references=true' : ''}`, { signal }),
    skillOptions: (signal?: AbortSignal, includeTools = true) => request<SkillOptions>(`/api/v1/skills/options?include_tools=${includeTools}`, { signal }),
    skillDetail: (id: string, signal?: AbortSignal, references = false) => request<SkillDetail & { linked_tools?: SkillOptions['tools'] }>(`/api/v1/skills/${encodeURIComponent(id)}${references ? '?references=true' : ''}`, { signal }),
    createSkill: (body: SkillContent, publish = false) => request<{ id: string }>(publish ? '/api/v1/skills?publish_now=true' : '/api/v1/skills', { method: 'POST', body: JSON.stringify(body) }),
    editSkill: (id: string, body: SkillContent & { version: number }, publish = false) => request<void>(`/api/v1/skills/${encodeURIComponent(id)}${publish ? "?publish_now=true" : ""}`, { method: 'PUT', body: JSON.stringify(body) }),
    skillAction: (id: string, action: 'publish' | 'disable' | 'delete', version: number) => request<void>(`/api/v1/skills/${encodeURIComponent(id)}/${action}`, { method: 'POST', body: JSON.stringify({ version }) }),

    skillVersions: (id: string, page: number, signal?: AbortSignal) => request<Paged<SkillVersion>>(`/api/v1/skills/${encodeURIComponent(id)}/versions?page=${page}`, { signal }),
    skillAudits: (page: number, filters: Record<string, string>, signal?: AbortSignal) => request<Paged<SkillAudit>>(`/api/v1/skills/audits?${new URLSearchParams({ page: String(page), ...filters })}`, { signal }),
    chatRoute: (content:string, model:string, key:string, signal?:AbortSignal) =>
        request<{mode:ChatMode|'clarify'; id?:string; name?:string; version_no?:number; routing_attempt?:string; cost?:string; currency?:string}>(
            '/api/v1/chat/route',{method:'POST',headers:{'Idempotency-Key':key},body:JSON.stringify({content,model}),signal,timeoutMs:60000}),
    knowledgeBases: (signal?:AbortSignal) => request<{configured:boolean;items:{id:string;name:string}[]}>('/api/v1/chat/knowledge-bases',{signal}),
    chatConversations: (page: number, signal?: AbortSignal, query='', mode='') => request<Paged<ChatConversation>>(`/api/v1/chat/conversations?${new URLSearchParams({page:String(page),query,mode})}`, { signal }),
    createChat: (title: string) => request<{ id: string }>('/api/v1/chat/conversations', { method: 'POST', body: JSON.stringify({ title }) }),
    chatDetail: (id: string, signal?: AbortSignal, before = 0) => request<ChatDetail>(`/api/v1/chat/conversations/${encodeURIComponent(id)}?before=${before}`, { signal }),
    renameChat: (id: string, title: string, version: number) => request<void>(`/api/v1/chat/conversations/${encodeURIComponent(id)}`, { method: 'PATCH', body: JSON.stringify({ title, version }) }),
    deleteChat: (id: string, version: number) => request<void>(`/api/v1/chat/conversations/${encodeURIComponent(id)}?version=${version}`, { method: 'DELETE' }),
    createChatRun: (id: string, body: ChatRunInput) => request<{ id: string; replayed: boolean }>(`/api/v1/chat/conversations/${encodeURIComponent(id)}/runs`, { method: 'POST', body: JSON.stringify(body) }),
    chatRun: (id: string, signal?: AbortSignal) => request<ChatRun>(`/api/v1/chat/runs/${encodeURIComponent(id)}`, { signal }),
    rateChatMessage: (conversationId: string, messageId: string, rating: 0 | 1 | 2, signal?: AbortSignal) =>
        request<{rating: 0 | 1 | 2}>(`/api/v1/chat/conversations/${encodeURIComponent(conversationId)}/messages/${encodeURIComponent(messageId)}/feedback`,
            { method: 'PUT', body: JSON.stringify({ rating }), signal }),
    stopChatRun: (id: string) => request<void>(`/api/v1/chat/runs/${encodeURIComponent(id)}/stop`, { method: 'POST' }),
    keyTestContext: (model: string, signal?: AbortSignal) => request<KeyTestContext>(`/api/v1/virtual-key/test-context?model=${encodeURIComponent(model)}`, { signal }),
    async testVirtualKey(secret: string, model: string, maxTokens: number, idempotencyKey: string, signal: AbortSignal): Promise<KeyTestResult> {
        let response: Response;
        try {
            response = await fetch('/v1/chat/completions', {
                method: 'POST', credentials: 'omit', cache: 'no-store',
                signal: AbortSignal.any([signal, AbortSignal.timeout(120000)]),
                headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${secret}`, 'Idempotency-Key': idempotencyKey },
                body: JSON.stringify({ model, messages: [{ role: 'user', content: '请回复 OK' }], max_tokens: maxTokens, stream: false }),
            });
        } catch {
            throw new ApiError(0, 'invocation_uncertain', '请求中断或超时，可能已产生费用。请先核对用量记录，不要直接重复测试。');
        }
        const body = await response.json().catch(() => null);
        if (!response.ok) throw new ApiError(response.status, body?.error?.code ?? 'request_failed', body?.error?.message ?? '调用失败，请查看用量记录', response.headers.get('X-Request-ID') ?? undefined);
        if (!body?.choices?.[0]?.message || !body?.usage) throw new ApiError(502, 'invalid_test_response', '调用结果格式异常，可能已产生费用，请查看用量记录。');
        return { ...body, estimated_cost: response.headers.get('X-BLM-Estimated-Cost'), currency: response.headers.get('X-BLM-Currency') };
    },
    virtualKey: (signal?: AbortSignal) => request<VirtualKeyInfo>('/api/v1/virtual-key', { signal }),
    issueVirtualKey: (body: { action: 'issue' | 'rotate'; version: number; valid_until: string; request_key: string }) =>
        request<{ secret: string | null; replayed: boolean; key_id: string }>('/api/v1/virtual-key', { method: 'POST', body: JSON.stringify(body) }),
    revealVirtualKey: (proof: string, signal?: AbortSignal) => request<{ secret: string }>('/api/v1/virtual-key/reveal', {
        method: 'POST', body: JSON.stringify({ proof }), signal,
    }),
    revokeVirtualKey: (version: number) => request<void>('/api/v1/virtual-key/revoke', { method: 'POST', body: JSON.stringify({ version }) }),
    companyVirtualKeys: (page: number, filters: { user_id: string; public_id: string; status: string }, signal?: AbortSignal) => {
        const params = new URLSearchParams({ page: String(page), status: filters.status, public_id: filters.public_id });
        if (filters.user_id) params.set('user_id', filters.user_id);
        return request<Paged<EmployeeKey>>(`/api/v1/admin/virtual-keys?${params}`, { signal });
    },
    adminRevokeVirtualKey: (id: string, body: { version: number; reason: string }) => request<void>(`/api/v1/admin/virtual-keys/${encodeURIComponent(id)}/revoke`, { method: 'POST', body: JSON.stringify(body) }),
    applicationUsage: (page: number, days: 7 | 30, currency: ModelCurrency, signal?: AbortSignal) =>
        request<Paged<ApplicationUsage>>(`/api/v1/admin/model-usage/by-application?page=${page}&days=${days}&currency=${currency}`, { signal }),
    usageTrend: (scope: 'company' | 'department', days: 7 | 30, currency: ModelCurrency, signal?: AbortSignal) => request<UsageTrend>(`/api/v1/${scope === 'company' ? 'admin' : 'department'}/model-usage/trend?days=${days}&currency=${currency}`, { signal }),
    modelUsage: (scope: 'self' | 'company' | 'department', page: number, signal?: AbortSignal, days?: 7 | 30, currency?: ModelCurrency) => request<Paged<UsageAttempt>>(`/api/v1/${scope === 'company' ? 'admin/' : scope === 'department' ? 'department/' : ''}model-usage?page=${page}${days ? `&days=${days}&currency=${currency}` : ''}`, { signal }),
    reconcileUsage: (id: string, body: { version: number; cost_amount: string; reason: string }) => request<void>(`/api/v1/admin/model-usage/${encodeURIComponent(id)}/reconcile`, { method: 'POST', body: JSON.stringify(body) }),
    invocationBudgets: (page: number, signal?: AbortSignal) => request<{ items: InvocationBudget[]; total:number }>('/api/v1/admin/invocation-budgets?page=' + page, { signal }),
    saveInvocationBudget: (body: Omit<InvocationBudget, 'id' | 'subject_name'> & { reason: string }) => request<void>('/api/v1/admin/invocation-budgets', { method: 'PUT', body: JSON.stringify(body) }),
    invocationPrices: (page: number, signal?: AbortSignal) => request<{ items: InvocationPrice[] }>('/api/v1/admin/invocation-prices?page=' + page, { signal }),
    saveInvocationPrice: (routeId: string, body: Omit<InvocationPrice, 'id' | 'route_id'>) => request<void>(`/api/v1/admin/invocation-prices/${encodeURIComponent(routeId)}`, { method: 'PUT', body: JSON.stringify(body) }),
    me: (signal?: AbortSignal) => request<User>('/api/v1/me', { signal }),
    profile: (signal?: AbortSignal) => request<PersonalProfile>('/api/v1/me/profile', { signal }),
    login: (username: string, password: string) => request<User>('/api/v1/auth/local/login', {
        method: 'POST', body: JSON.stringify({ username, password }),
    }),
    feishuAuthorize: (return_to: string, signal?: AbortSignal) => request<{ url: string }>('/api/v1/auth/feishu/authorize', {
        method: 'POST', body: JSON.stringify({ return_to }), signal,
    }),
    feishuQrStart: (return_to: string, signal?: AbortSignal, purpose: 'login' | 'key_reveal' = 'login') => request<{
        challenge_id: string; verification_url: string; user_code: string; expires_in: number; interval: number;
    }>('/api/v1/auth/feishu/qr/start', { method: 'POST', body: JSON.stringify({ return_to, purpose }), signal }),
    feishuQrPoll: (challenge_id: string, signal?: AbortSignal) => request<{
        status: 'pending' | 'complete' | 'verified'; interval?: number; return_to?: string; proof?: string;
    }>('/api/v1/auth/feishu/qr/poll', { method: 'POST', body: JSON.stringify({ challenge_id }), signal }),
    feishuQrCancel: (challenge_id: string) => request('/api/v1/auth/feishu/qr/cancel', {
        method: 'POST', body: JSON.stringify({ challenge_id }), keepalive: true,
    }),
    changePassword: (current_password: string, new_password: string) => request<void>('/api/v1/auth/local/password', {
        method: 'POST', body: JSON.stringify({ current_password, new_password }),
    }),
    logout: () => request<void>('/api/v1/auth/logout', { method: 'POST' }),
    users: (page: number, usernamePrefix: string, departmentId: string, signal?: AbortSignal) => {
        const params = new URLSearchParams({ page: String(page), username_prefix: usernamePrefix });
        if (departmentId) params.set('department_id', departmentId);
        return request<UserPage>(`/api/v1/users?${params}`, { signal });
    },
    assignRoles: (id: string, body: { role_ids: (number | string)[]; managed_department_ids: string[]; version: number }) =>
        request<void>(`/api/v1/users/${encodeURIComponent(id)}/roles`, { method: 'PUT', body: JSON.stringify(body) }),
    departments: (signal?: AbortSignal) => request<Department[]>('/api/v1/departments', { signal }),
    syncDirectory: () => request<DirectorySyncResult>('/api/v1/auth/feishu/directory/sync', {
        method: 'POST', timeoutMs: 150000,
    }),
    roles: (signal?: AbortSignal) => request<Role[]>('/api/v1/roles', { signal }),
    identityAudits: (page: number, signal?: AbortSignal, filters: Record<string, string> = {}) =>
        request<Paged<IdentityAudit>>(`/api/v1/identity-audits?with_total=true&${new URLSearchParams({ page: String(page), ...filters })}`, { signal }),
    deepseek: (signal?: AbortSignal) => request<ProviderOverview>('/api/v1/admin/deepseek', { signal }),
    debugDeepseek: (model: string, prompt: string, max_tokens: number) => request<DebugChatResult>('/api/v1/admin/deepseek/chat', {
        method: 'POST', body: JSON.stringify({ model, prompt, max_tokens }), timeoutMs: 150000,
    }),
    qwen: (signal?: AbortSignal) => request<ProviderOverview>('/api/v1/admin/qwen', { signal }),
    debugQwen: (model: string, prompt: string, max_tokens: number) => request<DebugChatResult>('/api/v1/admin/qwen/chat', {
        method: 'POST', body: JSON.stringify({ model, prompt, max_tokens }), timeoutMs: 150000,
    }),
    saveProvider: (provider: 'deepseek' | 'qwen', body: {
        name: string; base_url: string; status: number; timeout_seconds: number; version: number; api_key?: string;
    }) => request<ProviderOverview>(`/api/v1/admin/${provider}/config`, { method: 'PUT', body: JSON.stringify(body) }),
    saveModel: (provider: 'deepseek' | 'qwen', model: string, body: {
        status: number; debug_max_tokens: number; version: number; context_window?: number;
    }) => request<ProviderOverview>(`/api/v1/admin/${provider}/models/${encodeURIComponent(model)}`, {
        method: 'PUT', body: JSON.stringify(body),
    }),
    createProviderModel: (provider: ProviderOverview['provider'], body: {
        model_code: string; name: string; status: number; debug_max_tokens: number; context_window?: number;
    }) => request<ProviderOverview>(`/api/v1/admin/${provider}/models`, { method: 'POST', body: JSON.stringify(body) }),
    modelCatalog: (page: number, signal?: AbortSignal, name = '') => request<Paged<ModelProduct>>(`/api/v1/model-catalog?page=${page}&name=${encodeURIComponent(name)}`, { signal }),
    modelProducts: (page: number, signal?: AbortSignal, name = '') => request<Paged<ModelProduct>>(`/api/v1/admin/model-products?page=${page}&name=${encodeURIComponent(name)}`, { signal }),
    modelDeployments: (signal?: AbortSignal) => request<ModelDeployment[]>('/api/v1/admin/model-deployments', { signal }),
    publishModel: (body: { code: string; name: string; resource_id: string; data_policy: string; system_prompt?: string; version: number; price?: ModelPriceInput; fallback?: { resource_id: string; price: ModelPriceInput } }) =>
        request<{ id: string; route_id: string; route_version: number }>('/api/v1/admin/model-products/publish', { method: 'POST', body: JSON.stringify(body) }),
    deleteModelProduct: (id: string, version: number) =>
        request<{ id: string; status: string }>(`/api/v1/admin/model-products/${encodeURIComponent(id)}?version=${version}`, { method: 'DELETE' }),
    modelProductStatus: (id: string, status: number, version: number) =>
        request<void>(`/api/v1/admin/model-products/${encodeURIComponent(id)}/status`, { method: 'PUT', body: JSON.stringify({ status, version }) }),
    companyModelBudgets: (signal?: AbortSignal) => request<CompanyModelBudget[]>('/api/v1/admin/company-model-budgets', { signal }),
    budgetCurrency: (signal?: AbortSignal) => request<BudgetCurrency>('/api/v1/budget-currency', { signal }),
    saveCompanyModelBudget: (currency: ModelCurrency, body: { monthly_limit: string; status: number; version: number; reason: string }) =>
        request<CompanyModelBudget>(`/api/v1/admin/company-model-budgets/${currency}`, { method: 'PUT', body: JSON.stringify(body) }),

};

export interface McpAcl { users: string[]; roles: string[]; departments: string[] }
export interface McpServerInput { name: string; endpoint: string; owner: string; environment: 1 | 2; credential_ref: string }
export interface McpServer extends McpServerInput { editable?: boolean; id: string; status: number; version: number; builtin?: boolean; deletable?: boolean; business_system?: 'AMS' | 'WMS' | 'OMS'; tool_count?: number }
export interface McpTool { id: string; server_id: string; server_name: string; name: string; snapshot: Record<string, unknown>;
    digest: string; status: number; server_status: number; version: number; available: boolean; acl: McpAcl | null; review_note: string; builtin?: boolean; deletable?: boolean; business_system?: 'AMS' | 'WMS' | 'OMS' }
export interface McpCall {
    id: string; tool_id: string; tool_name: string | null; business_system: string | null;
    user_id: string; user_name: string; source: 'manual' | 'chat' | 'agent' | 'direct' | 'history';
    status: number; error_code: string; request_key: string | null; request_id: string;
    elapsed_ms: number | null; result_bytes: number | null; returned: number | null; created_at: string;
    business_user_id?: string; owner_id?: string;
    argument_names: string[] | null; arguments_digest: string | null; conversation_id: string | null; run_id: string | null;
}
export interface McpAudit { id: string; action: string; target_id: string; request_id: string; details: unknown; created_at: string }

export function errorMessage(error: unknown): string {
    return error instanceof Error ? error.message : '操作未完成，请稍后重试';
}


export interface SystemMenu {
    id: string; parent_id: string; name: string; path: string; icon: string;
    kind: 1 | 2; sort_order: number; visible: number; status: number; version: number; welcome_entry?: boolean;
}
export interface SystemRole {
    id: number | string; name: string; code: string; remark: string; status: number; version: number;
    builtin: boolean; ai_resources: string[]; permissions: string[]; menu_ids: string[];
}
export interface DictionaryType { id: string; code: string; name: string; status: number; remark: string; version: number }
export interface DictionaryItem { id: string; type_id: string; label: string; value: number; status: number; sort_order: number; remark: string; version: number }
export interface SystemCatalog {
    ai_resources: { key:string; name:string; parent?:string }[];
    routes: Record<string, string>; icons: string[];
    permissions: { code: string; name: string; admin_only: boolean; menu_id:string; menu_name:string|null; status:number }[];
}
export function systemRead<T>(path: string, signal?: AbortSignal) {
    return request<T>(`/api/v1/system/${path}`, { signal });
}
export function deleteOperation(id:string, version:number) {
    return request<void>(`/api/v1/system/resources/${id}?version=${version}`, {method:'DELETE'});
}
export function deleteRole(role: SystemRole) {
    return request<void>(`/api/v1/system/roles/${role.id}?version=${role.version}`, { method:'DELETE' });
}
export function systemSave(path: string, body: object, id?: string | number) {
    return request<{ id: string | number }>(`/api/v1/system/${path}${id === undefined ? '' : `/${encodeURIComponent(id)}`}`, {
        method: id === undefined ? 'POST' : 'PUT', body: JSON.stringify(body),
    });
}


export interface ResourceScope { resource_type:string;resource_id:string;environment:number;action:string;source_id?:string }
export function can(user: User | null | undefined,code:string) {
    const grants=user?.permissions ?? [];
    return grants.includes('*') || grants.includes(code) || grants.includes(code.split(':')[0]+':*');
}
export function canResource(user:User | null | undefined,type:string,id:string,action:string) {
    if (user?.admin && ['model','skill','agent','mcp_server','tool'].includes(type)) return true;
    if (['agent','mcp_server'].includes(type) && ['edit','publish','approve'].includes(action))
        return can(user,(type === 'agent' ? 'agent:' : 'mcp:')+action);
    return user?.resource_access?.some(v=>v.resource_type===type && v.resource_id===id && v.action===action && v.environment===user?.environment) ?? false;
}
export function permissionRead<T>(path:string,signal?:AbortSignal) { return request<T>('/api/v1/permissions/'+path,{signal}); }
export function permissionSave<T=unknown>(path:string,body:object) { return request<T>('/api/v1/permissions/'+path,{method:'POST',body:JSON.stringify(body)}); }

export const applicationKeyRead = <T>(path:string,signal?:AbortSignal) => request<T>('/api/v1/application-keys'+path,{signal});
export const applicationKeySave = <T=unknown>(path:string,body:object) => request<T>('/api/v1/application-keys'+path,{method:'POST',body:JSON.stringify(body)});

export const agentRead = <T>(path:string,signal?:AbortSignal) => request<T>('/api/v1/agents'+path,{signal});
export const agentConversationRead = <T>(id:string,page:number,signal?:AbortSignal) =>
    request<T>(`/api/v1/chat/conversations/${id}/agent-runs?page=${page}`,{signal});
export const agentSave = <T>(path:string,body:object,method:'POST'|'PUT'='POST',signal?:AbortSignal) =>
    request<T>('/api/v1/agents'+path,{method,body:JSON.stringify(body),signal});

export interface User {
    id: string;
    username: string;
    display_name: string;
    admin: boolean;
    department_id: string;
    role_ids: number[];
    permissions: string[];
    managed_department_ids: string[];
}

export interface ManagedUser {
    id: string;
    username: string;
    display_name: string;
    department_id: string;
    status: number;
    role_ids: number[];
    managed_department_ids: string[];
    version: number;
}

export interface UserPage { items: ManagedUser[]; total: number; page: number; page_size: number }
export interface Department { id: string; name: string; status: number; version: number }
export interface Role { id: number; name: string; permissions: string[]; data_scope: string }
export interface IdentityAudit {
    id: string; action: string; target_id: string; actor_id: string; actor_name: string;
    created_at: string; request_id: string; details: Record<string, unknown> | null;
}

export interface CreateAccount {
    username: string;
    display_name: string;
    password: string;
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
    me: (signal?: AbortSignal) => request<User>('/api/v1/me', { signal }),
    login: (username: string, password: string) => request<User>('/api/v1/auth/local/login', {
        method: 'POST', body: JSON.stringify({ username, password }),
    }),
    logout: () => request<void>('/api/v1/auth/logout', { method: 'POST' }),
    changePassword: (current_password: string, new_password: string) => request<void>('/api/v1/auth/local/password', {
        method: 'POST', body: JSON.stringify({ current_password, new_password }),
    }),
    createAccount: (body: CreateAccount) => request<User>('/api/v1/users', {
        method: 'POST', body: JSON.stringify(body),
    }),
    users: (page: number, usernamePrefix: string, departmentId: string, signal?: AbortSignal) => {
        const params = new URLSearchParams({ page: String(page), username_prefix: usernamePrefix });
        if (departmentId) params.set('department_id', departmentId);
        return request<UserPage>(`/api/v1/users?${params}`, { signal });
    },
    updateUser: (id: string, body: { display_name: string; department_id: string; status: number; version: number }) =>
        request<void>(`/api/v1/users/${encodeURIComponent(id)}`, { method: 'PUT', body: JSON.stringify(body) }),
    assignRoles: (id: string, body: { role_ids: number[]; managed_department_ids: string[]; version: number }) =>
        request<void>(`/api/v1/users/${encodeURIComponent(id)}/roles`, { method: 'PUT', body: JSON.stringify(body) }),
    resetPassword: (id: string, new_password: string, version: number) =>
        request<void>(`/api/v1/users/${encodeURIComponent(id)}/password`, {
            method: 'POST', body: JSON.stringify({ new_password, version }),
        }),
    departments: (signal?: AbortSignal) => request<Department[]>('/api/v1/departments', { signal }),
    createDepartment: (name: string) => request<Department>('/api/v1/departments', {
        method: 'POST', body: JSON.stringify({ name }),
    }),
    updateDepartment: (id: string, body: { name: string; status: number; version: number }) =>
        request<void>(`/api/v1/departments/${encodeURIComponent(id)}`, { method: 'PUT', body: JSON.stringify(body) }),
    roles: (signal?: AbortSignal) => request<Role[]>('/api/v1/roles', { signal }),
    identityAudits: (page: number, signal?: AbortSignal) =>
        request<IdentityAudit[]>(`/api/v1/identity-audits?page=${page}`, { signal }),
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
        status: number; debug_max_tokens: number; version: number;
    }) => request<ProviderOverview>(`/api/v1/admin/${provider}/models/${encodeURIComponent(model)}`, {
        method: 'PUT', body: JSON.stringify(body),
    }),
};

export function errorMessage(error: unknown): string {
    return error instanceof Error ? error.message : '操作未完成，请稍后重试';
}

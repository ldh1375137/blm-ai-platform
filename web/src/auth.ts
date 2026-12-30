import { defineComponent, inject, onMounted, onUnmounted, provide, reactive } from 'vue';
import type { InjectionKey } from 'vue';
import { ApiError, api, errorMessage } from './lib/api';
import type { User } from './lib/api';

interface AuthState {
    user: User | null;
    loading: boolean;
    error: string;
    refresh: () => Promise<void>;
    signIn: (username: string, password: string) => Promise<void>;
    signOut: () => Promise<void>;
    forgetSession: () => void;
}

const authKey: InjectionKey<AuthState> = Symbol('auth');

export const AuthProvider = defineComponent((_props, { slots }) => {
    let sessionRequest: AbortController | null = null;
    const auth = reactive<AuthState>({
        user: null,
        loading: true,
        error: '',
        async refresh() {
            sessionRequest?.abort();
            const controller = new AbortController();
            sessionRequest = controller;
            auth.loading = true;
            auth.error = '';
            try {
                const account = await api.me(controller.signal);
                if (!controller.signal.aborted) auth.user = account;
            } catch (failure) {
                if (controller.signal.aborted) return;
                auth.user = null;
                if (!(failure instanceof ApiError && failure.status === 401)) auth.error = errorMessage(failure);
            } finally {
                if (!controller.signal.aborted) auth.loading = false;
            }
        },
        async signIn(username, password) {
            auth.user = await api.login(username, password);
            auth.error = '';
        },
        async signOut() {
            await api.logout();
            auth.user = null;
        },
        forgetSession() { auth.user = null; },
    });
    const expire = () => { auth.user = null; };
    provide(authKey, auth);
    onMounted(() => {
        void auth.refresh();
        window.addEventListener('blm:session-expired', expire);
    });
    onUnmounted(() => {
        sessionRequest?.abort();
        window.removeEventListener('blm:session-expired', expire);
    });
    return () => slots.default?.();
}, { name: 'AuthProvider' });

export function useAuth(): AuthState {
    const auth = inject(authKey);
    if (!auth) throw new Error('登录上下文未初始化');
    return auth;
}

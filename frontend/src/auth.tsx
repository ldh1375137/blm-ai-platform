import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react';
import type { ReactNode } from 'react';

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

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
    const [user, setUser] = useState<User | null>(null);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState('');
    const sessionRequest = useRef<AbortController | null>(null);

    const refresh = useCallback(async () => {
        sessionRequest.current?.abort();
        const controller = new AbortController();
        sessionRequest.current = controller;
        setLoading(true);
        setError('');
        try {
            const account = await api.me(controller.signal);
            if (!controller.signal.aborted) setUser(account);
        } catch (failure) {
            if (controller.signal.aborted) return;
            setUser(null);
            if (!(failure instanceof ApiError && failure.status === 401)) setError(errorMessage(failure));
        } finally {
            if (!controller.signal.aborted) setLoading(false);
        }
    }, []);

    useEffect(() => {
        void refresh();
        return () => sessionRequest.current?.abort();
    }, [refresh]);
    useEffect(() => {
        const expire = () => setUser(null);
        window.addEventListener('blm:session-expired', expire);
        return () => window.removeEventListener('blm:session-expired', expire);
    }, []);

    async function signIn(username: string, password: string) {
        setUser(await api.login(username, password));
        setError('');
    }

    async function signOut() {
        await api.logout();
        setUser(null);
    }

    return (
        <AuthContext.Provider value={{ user, loading, error, refresh, signIn, signOut, forgetSession: () => setUser(null) }}>
            {children}
        </AuthContext.Provider>
    );
}

export function useAuth(): AuthState {
    const auth = useContext(AuthContext);
    if (!auth) throw new Error('登录上下文未初始化');
    return auth;
}

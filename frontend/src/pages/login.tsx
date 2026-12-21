import { LockKeyhole } from 'lucide-react';
import { useState } from 'react';
import type { FormEvent } from 'react';
import { Navigate, useLocation } from 'react-router-dom';

import { useAuth } from '../auth';
import { Brand } from '../components/brand';
import { Button, ErrorNotice, Field, PasswordField } from '../components/ui';

export function LoginPage() {
    const { user, loading, signIn } = useAuth();
    const location = useLocation();
    const [pending, setPending] = useState(false);
    const [error, setError] = useState<unknown>(null);
    const [username, setUsername] = useState('');
    const [password, setPassword] = useState('');
    const destinations = ['/', '/accounts', '/security', '/services', '/models', '/tools', '/organization', '/identity-audits',
        '/model-catalog', '/applications', '/approvals', '/model-publishing'];
    const from = location.state?.from;
    const destination = destinations.includes(from) ? from : '/';

    if (user) return <Navigate to={destination} replace />;

    async function submit(event: FormEvent<HTMLFormElement>) {
        event.preventDefault();
        setPending(true);
        setError(null);
        try { await signIn(username, password); } catch (failure) { setError(failure); } finally {
            setPassword('');
            setPending(false);
        }
    }

    return <div className="login-page">
        <header className="login-header"><Brand /></header>
        <main className="login-card">
            <h1>登录 AI 中台</h1><p>请使用员工账号登录</p>
            <form onSubmit={event => void submit(event)} className="space-y-4" aria-label="本地账号登录">
                {location.state?.passwordChanged && <p role="status" className="rounded bg-brand-soft p-3 text-sm text-brand">密码已更新，请使用新密码重新登录。</p>}
                <Field label="员工账号" name="username" value={username} onChange={event => setUsername(event.target.value)}
                    autoComplete="username" autoCapitalize="none" spellCheck={false} required minLength={3} maxLength={64}
                    pattern="[a-zA-Z0-9][a-zA-Z0-9_.\-]*" placeholder="请输入员工账号" disabled={pending || loading} />
                <PasswordField label="登录密码" name="password" value={password} onChange={event => setPassword(event.target.value)}
                    autoComplete="current-password" required maxLength={128} placeholder="请输入登录密码" disabled={pending || loading} />
                <ErrorNotice error={error} />
                <Button type="submit" busy={pending || loading} className="login-submit">{loading ? '正在连接' : '登录'}</Button>
            </form>
            <div className="login-alternatives"><Button variant="secondary" disabled>飞书 · 后续接入</Button><Button variant="secondary" disabled>钉钉 · 后续接入</Button></div>
            <p className="mt-5 text-center text-xs leading-6 text-muted">没有账号或忘记密码？请联系账号管理员。</p>
            <div className="mt-4 flex items-center justify-center gap-1.5 text-xs text-muted"><LockKeyhole size={12} aria-hidden="true" />请妥善保管登录信息</div>
        </main>
        <footer className="login-footer">BLM AI Platform · 企业 AI 中台</footer>
    </div>;
}

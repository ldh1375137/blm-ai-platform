import { ArrowRight, Fingerprint, LockKeyhole, ShieldCheck } from 'lucide-react';
import { useState } from 'react';
import type { FormEvent } from 'react';
import { Navigate, useLocation } from 'react-router-dom';

import { useAuth } from '../auth';
import { Brand, Orbit } from '../components/brand';
import { Button, ErrorNotice, Field, PasswordField } from '../components/ui';

export function LoginPage() {
    const { user, loading, signIn } = useAuth();
    const location = useLocation();
    const [pending, setPending] = useState(false);
    const [error, setError] = useState<unknown>(null);
    const [username, setUsername] = useState('');
    const [password, setPassword] = useState('');
    const destinations = ['/', '/accounts', '/security', '/services', '/models', '/tools'];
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

    return <div className="grid min-h-screen bg-white lg:grid-cols-[1.05fr_1fr]">
        <section className="relative hidden min-h-screen overflow-hidden bg-[#142d27] p-12 text-white lg:flex lg:flex-col xl:p-16">
            <Brand inverted />
            <div className="relative z-10 mt-22 max-w-lg">
                <span className="inline-flex items-center gap-2 text-xs tracking-[.16em] text-[#b6e3b0]"><span className="h-1.5 w-1.5 rounded-full bg-lime" />YOUR TEAM. CONNECTED.</span>
                <h1 className="mt-6 text-5xl leading-[1.3] font-medium tracking-tight xl:text-[56px]">让 AI，成为<br />日常生产力<span className="text-lime">。</span></h1>
                <p className="mt-6 max-w-xs text-sm leading-7 text-white/55">一个工作空间，连接团队、模型与工具。<br />让智能能力，有序融入每一天的工作。</p>
            </div>
            <div className="relative my-4 min-h-72 flex-1"><Orbit className="absolute -top-12 right-[-32px] w-[min(110%,460px)] text-[#d3e8d4]" /></div>
            <div className="relative z-10 flex items-end justify-between gap-4 border-t border-white/12 pt-6">
                <div><p className="text-[11px] tracking-[.2em] text-white/60">BUILT FOR YOUR WORKFLOW</p><p className="mt-2 text-xs text-white/65">统一入口 · 受控连接 · 团队协作</p></div>
                <span className="text-[11px] text-white/60">BLM AI / 01</span>
            </div>
        </section>
        <section className="flex min-h-screen flex-col px-6 sm:px-12">
            <div className="flex items-center justify-between py-8 lg:justify-end"><div className="lg:hidden"><Brand /></div>
                <span className="flex items-center gap-1.5 text-xs text-muted"><ShieldCheck size={14} aria-hidden="true" />企业工作空间</span>
            </div>
            <div className="mx-auto flex w-full max-w-[372px] flex-1 flex-col justify-center py-12">
                <div className="mb-8"><div className="mb-6 flex h-11 w-11 items-center justify-center rounded-xl border border-line bg-surface"><Fingerprint size={23} className="text-brand" aria-hidden="true" /></div>
                    <p className="mb-2 text-xs tracking-[.14em] text-muted">WELCOME TO BLM AI</p>
                    <h2 className="text-[30px] font-semibold tracking-tight">登录工作空间</h2>
                    <p className="mt-3 text-sm leading-6 text-muted">使用你的员工账号，继续今天的工作。</p>
                </div>
                <form onSubmit={event => void submit(event)} className="space-y-5" aria-label="本地账号登录">
                    {location.state?.passwordChanged && <p role="status" className="rounded-lg bg-brand-soft p-3 text-sm text-brand">密码已更新，请使用新密码重新登录。</p>}
                    <Field label="员工账号" name="username" value={username} onChange={event => setUsername(event.target.value)}
                        autoComplete="username" autoCapitalize="none" spellCheck={false} required minLength={3} maxLength={64}
                        pattern="[a-zA-Z0-9][a-zA-Z0-9_.\-]*" placeholder="请输入员工账号" disabled={pending || loading} />
                    <PasswordField label="登录密码" name="password" value={password} onChange={event => setPassword(event.target.value)}
                        autoComplete="current-password" required maxLength={128} placeholder="请输入登录密码" disabled={pending || loading} />
                    <ErrorNotice error={error} />
                    <Button type="submit" busy={pending || loading} className="mt-1 w-full !py-3">{loading ? '正在连接工作空间' : '登录工作空间'}<ArrowRight size={16} aria-hidden="true" /></Button>
                </form>
                <p className="mt-5 text-center text-xs leading-6 text-muted">没有账号或忘记密码？请联系账号管理员。</p>
                <div className="my-7 flex items-center gap-4 text-[11px] text-muted"><span className="h-px flex-1 bg-line" />其他登录方式<span className="h-px flex-1 bg-line" /></div>
                <div className="grid grid-cols-2 gap-3"><Button variant="secondary" disabled className="text-xs">飞书<span className="text-[10px]">后续接入</span></Button>
                    <Button variant="secondary" disabled className="text-xs">钉钉<span className="text-[10px]">后续接入</span></Button></div>
                <p className="mt-7 flex items-center justify-center gap-1.5 text-[11px] text-muted"><LockKeyhole size={12} aria-hidden="true" />请使用本人账号，妥善保管登录信息</p>
            </div>
            <footer className="py-7 text-center text-[11px] text-muted">BLM AI Platform · 让连接产生价值</footer>
        </section>
    </div>;
}

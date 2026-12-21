import { Check, Fingerprint, KeyRound, ShieldCheck } from 'lucide-react';
import { useState } from 'react';
import type { FormEvent } from 'react';
import { useNavigate } from 'react-router-dom';

import { useAuth } from '../auth';
import { Badge, Button, ErrorNotice, PageHeader, Panel, Modal, PasswordField } from '../components/ui';
import { api } from '../lib/api';

export function SecurityPage() {
    const { user, forgetSession } = useAuth();
    const navigate = useNavigate();
    const [pending, setPending] = useState(false);
    const [editing, setEditing] = useState(false);
    const [error, setError] = useState<unknown>(null);

    async function submit(event: FormEvent<HTMLFormElement>) {
        event.preventDefault();
        const form = event.currentTarget;
        const data = new FormData(form);
        const password = String(data.get('new_password'));
        setError(null);
        if (password !== data.get('confirm_password')) {
            setError('两次输入的新密码不一致，请重新确认');
            return;
        }
        setPending(true);
        try {
            await api.changePassword(String(data.get('current_password')), password);
            form.reset();
            forgetSession();
            navigate('/login', { replace: true, state: { passwordChanged: true } });
        } catch (failure) { setError(failure); } finally {
            form.reset();
            setPending(false);
        }
    }

    return <>
        <PageHeader eyebrow="MY ACCOUNT" title="账号安全" description="查看你的工作身份，管理个人登录信息。" />
        <div className="grid items-start gap-4 xl:grid-cols-[1fr_1.4fr]">
            <div className="space-y-4"><Panel className="p-4"><div className="mb-4 flex items-center justify-between"><h2 className="text-sm font-semibold">我的资料</h2><Fingerprint size={19} className="text-brand" aria-hidden="true" /></div>
                <div className="mb-4 flex items-center gap-4"><span className="flex h-14 w-14 items-center justify-center rounded-full bg-brand-soft text-2xl font-medium text-brand">{user?.display_name.slice(0, 1)}</span><div><p className="text-lg font-semibold">{user?.display_name}</p><div className="mt-2"><Badge tone="success">{user?.admin ? '账号管理员' : '团队成员'}</Badge></div></div></div>
                <dl className="space-y-4 border-t border-line pt-5 text-xs"><div className="flex justify-between gap-4"><dt className="text-muted">员工账号</dt><dd className="font-mono">{user?.username}</dd></div><div className="flex justify-between gap-4"><dt className="shrink-0 text-muted">员工标识</dt><dd className="break-all text-right font-mono">{user?.id}</dd></div><div className="flex justify-between"><dt className="text-muted">登录方式</dt><dd>本地账号</dd></div></dl>
            </Panel><Panel className="p-4"><h2 className="mb-5 text-sm font-semibold">登录方式</h2><div className="flex items-center gap-3"><KeyRound size={18} className="text-brand" aria-hidden="true" /><span className="flex-1 text-sm">账号与密码</span><Badge tone="success"><Check size={11} aria-hidden="true" />已启用</Badge></div>
                <div className="mt-5 flex justify-between border-t border-line pt-4 text-xs text-muted"><span>飞书 / 钉钉</span><span>后续接入</span></div></Panel></div>
            <Panel><div className="flex items-center gap-3 border-b border-line px-4 py-3"><ShieldCheck size={18} className="text-brand" aria-hidden="true" /><h2 className="text-sm font-semibold">修改登录密码</h2></div>
                <div className="p-4"><Button onClick={() => { setError(null); setEditing(true); }}>修改登录密码</Button></div>{editing && <Modal title="修改登录密码" busy={pending} error={error} onClose={() => setEditing(false)}><form onSubmit={event => void submit(event)} className="space-y-4 p-4" aria-label="修改个人密码">
                    <input type="text" name="username" value={user?.username ?? ''} readOnly hidden autoComplete="username" />
                    <PasswordField label="当前密码" name="current_password" autoComplete="current-password" required maxLength={128} disabled={pending} placeholder="请输入当前登录密码" />
                    <PasswordField label="新密码" name="new_password" autoComplete="new-password" required maxLength={128} disabled={pending} placeholder="设置新的登录密码" hint="密码不能为空，最多128个字符，建议避免使用已在其他平台使用的密码。" />
                    <PasswordField label="确认新密码" name="confirm_password" autoComplete="new-password" required maxLength={128} disabled={pending} placeholder="再次输入新密码" />
                    <div className="rounded bg-surface px-4 py-3 text-xs leading-6 text-muted">密码修改成功后，所有设备的旧登录会话都会失效，你需要使用新密码重新登录。</div>
                    <ErrorNotice error={error} />
                    <div className="flex justify-end border-t border-line pt-5"><Button type="submit" busy={pending}>更新密码</Button></div>
                </form></Modal>}
            </Panel>
        </div>
    </>;
}

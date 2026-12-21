import { defineComponent, ref, toRefs } from 'vue';
import { Check, Fingerprint, KeyRound, ShieldCheck } from '@lucide/vue';

import { useRouter } from 'vue-router';
import { useAuth } from '../auth';
import { Badge, Button, ErrorNotice, PageHeader, Panel, Modal, PasswordField } from '../components/ui';
import { api } from '../lib/api';

export const SecurityPage = defineComponent(() => {
    const { user, forgetSession } = toRefs(useAuth());
    const router = useRouter();
    const pending = ref(false);
    const editing = ref(false);
    const error = ref<unknown>(null);
    async function submit(event: SubmitEvent) {
        event.preventDefault();
        const form = (event.currentTarget as HTMLFormElement);
        const data = new FormData(form);
        const password = String(data.get('new_password'));
        error.value = null;
        if (password !== data.get('confirm_password')) {
            error.value = '两次输入的新密码不一致，请重新确认';
            return;
        }
        pending.value = true;
        try {
            await api.changePassword(String(data.get('current_password')), password);
            form.reset();
            forgetSession.value();
            void router.replace({ path: '/login', state: { passwordChanged: true } });
        } catch (failure) { error.value = failure; } finally {
            form.reset();
            pending.value = false;
        }
    }
    return () => {
        return <>
        <PageHeader eyebrow="MY ACCOUNT" title="账号安全" description="查看你的工作身份，管理个人登录信息。" />
        <div class="grid items-start gap-4 xl:grid-cols-[1fr_1.4fr]">
            <div class="space-y-4"><Panel class="p-4"><div class="mb-4 flex items-center justify-between"><h2 class="text-sm font-semibold">我的资料</h2><Fingerprint size={19} class="text-brand" aria-hidden="true" /></div>
                <div class="mb-4 flex items-center gap-4"><span class="flex h-14 w-14 items-center justify-center rounded-full bg-brand-soft text-2xl font-medium text-brand">{user.value?.display_name.slice(0, 1)}</span><div><p class="text-lg font-semibold">{user.value?.display_name}</p><div class="mt-2"><Badge tone="success">{user.value?.admin ? '账号管理员' : '团队成员'}</Badge></div></div></div>
                <dl class="space-y-4 border-t border-line pt-5 text-xs"><div class="flex justify-between gap-4"><dt class="text-muted">员工账号</dt><dd class="font-mono">{user.value?.username}</dd></div><div class="flex justify-between gap-4"><dt class="shrink-0 text-muted">员工标识</dt><dd class="break-all text-right font-mono">{user.value?.id}</dd></div><div class="flex justify-between"><dt class="text-muted">登录方式</dt><dd>本地账号</dd></div></dl>
            </Panel><Panel class="p-4"><h2 class="mb-5 text-sm font-semibold">登录方式</h2><div class="flex items-center gap-3"><KeyRound size={18} class="text-brand" aria-hidden="true" /><span class="flex-1 text-sm">账号与密码</span><Badge tone="success"><Check size={11} aria-hidden="true" />已启用</Badge></div>
                <div class="mt-5 flex justify-between border-t border-line pt-4 text-xs text-muted"><span>飞书 / 钉钉</span><span>后续接入</span></div></Panel></div>
            <Panel><div class="flex items-center gap-3 border-b border-line px-4 py-3"><ShieldCheck size={18} class="text-brand" aria-hidden="true" /><h2 class="text-sm font-semibold">修改登录密码</h2></div>
                <div class="p-4"><Button onClick={() => { error.value = null; editing.value = true; }}>修改登录密码</Button></div>{editing.value && <Modal title="修改登录密码" busy={pending.value} error={error.value} onClose={() => editing.value = false}><form onSubmit={event => void submit(event)} class="space-y-4 p-4" aria-label="修改个人密码">
                    <input type="text" name="username" value={user.value?.username ?? ''} readonly hidden autocomplete="username" />
                    <PasswordField label="当前密码" name="current_password" autocomplete="current-password" required maxlength={128} disabled={pending.value} placeholder="请输入当前登录密码" />
                    <PasswordField label="新密码" name="new_password" autocomplete="new-password" required maxlength={128} disabled={pending.value} placeholder="设置新的登录密码" hint="密码不能为空，最多128个字符，建议避免使用已在其他平台使用的密码。" />
                    <PasswordField label="确认新密码" name="confirm_password" autocomplete="new-password" required maxlength={128} disabled={pending.value} placeholder="再次输入新密码" />
                    <div class="rounded bg-surface px-4 py-3 text-xs leading-6 text-muted">密码修改成功后，所有设备的旧登录会话都会失效，你需要使用新密码重新登录。</div>
                    <ErrorNotice error={error.value} />
                    <div class="flex justify-end border-t border-line pt-5"><Button type="submit" busy={pending.value}>更新密码</Button></div>
                </form></Modal>}
            </Panel>
        </div>
    </>;
    };
}, { name: 'SecurityPage', inheritAttrs: false });

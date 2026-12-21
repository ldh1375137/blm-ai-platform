import { computed, defineComponent, ref, toRefs } from 'vue';
import { LockKeyhole } from '@lucide/vue';

import { useRouter } from 'vue-router';
import { Redirect } from '../components/redirect';
import { useAuth } from '../auth';
import { Brand } from '../components/brand';
import { Button, ErrorNotice, Field, PasswordField } from '../components/ui';

export const LoginPage = defineComponent(() => {
    const { user, loading, signIn } = toRefs(useAuth());
    const router = useRouter();
    const pending = ref(false);
    const error = ref<unknown>(null);
    const username = ref('');
    const password = ref('');
    const destinations = computed(() => ['/', '/accounts', '/security', '/services', '/models', '/tools', '/organization', '/identity-audits',
        '/model-catalog', '/applications', '/approvals', '/model-publishing']);
    const from = computed(() => router.options.history.state?.from);
    const destination = computed(() => typeof from.value === 'string' && destinations.value.includes(from.value) ? from.value : '/');
    async function submit(event: SubmitEvent) {
        event.preventDefault();
        pending.value = true;
        error.value = null;
        try { await signIn.value(username.value, password.value); } catch (failure) { error.value = failure; } finally {
            password.value = '';
            pending.value = false;
        }
    }
    return () => {
        if (user.value) return <Redirect to={destination.value} />;
        return <div class="login-page">
        <header class="login-header"><Brand /></header>
        <main class="login-card">
            <h1>登录 AI 中台</h1><p>请使用员工账号登录</p>
            <form onSubmit={event => void submit(event)} class="space-y-4" aria-label="本地账号登录">
                {router.options.history.state?.passwordChanged && <p role="status" class="rounded bg-brand-soft p-3 text-sm text-brand">密码已更新，请使用新密码重新登录。</p>}
                <Field label="员工账号" name="username" value={username.value} onInput={event => username.value = (event.target as HTMLInputElement).value}
                    autocomplete="username" autocapitalize="none" spellcheck={false} required minlength={3} maxlength={64}
                    pattern="[a-zA-Z0-9][a-zA-Z0-9_.\-]*" placeholder="请输入员工账号" disabled={pending.value || loading.value} />
                <PasswordField label="登录密码" name="password" value={password.value} onInput={event => password.value = (event.target as HTMLInputElement).value}
                    autocomplete="current-password" required maxlength={128} placeholder="请输入登录密码" disabled={pending.value || loading.value} />
                <ErrorNotice error={error.value} />
                <Button type="submit" busy={pending.value || loading.value} class="login-submit">{loading.value ? '正在连接' : '登录'}</Button>
            </form>
            <div class="login-alternatives"><Button variant="secondary" disabled>飞书 · 后续接入</Button><Button variant="secondary" disabled>钉钉 · 后续接入</Button></div>
            <p class="mt-5 text-center text-xs leading-6 text-muted">没有账号或忘记密码？请联系账号管理员。</p>
            <div class="mt-4 flex items-center justify-center gap-1.5 text-xs text-muted"><LockKeyhole size={12} aria-hidden="true" />请妥善保管登录信息</div>
        </main>
        <footer class="login-footer">BLM AI Platform · 企业 AI 中台</footer>
    </div>;
    };
}, { name: 'LoginPage', inheritAttrs: false });

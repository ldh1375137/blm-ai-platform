import { computed, defineComponent, ref, toRefs } from 'vue';
import { LockKeyhole } from '@lucide/vue';
import { useRoute, useRouter } from 'vue-router';
import { Redirect } from '../components/redirect';
import { useAuth } from '../auth';
import { Brand } from '../components/brand';
import { Button, ErrorNotice, Field, PasswordField } from '../components/ui';
import { FeishuQrLogin } from '../components/feishu-qr-login';

export const LoginPage = defineComponent(() => {
    const { user, loading, signIn: localSignIn } = toRefs(useAuth());
    const router = useRouter();
    const route = useRoute();
    const pending = ref(false);
    const qrOpen = ref(false);
    const username = ref(import.meta.env.DEV ? import.meta.env.VITE_DEV_LOGIN_USERNAME ?? '' : '');
    const password = ref(import.meta.env.DEV ? import.meta.env.VITE_DEV_LOGIN_PASSWORD ?? '' : '');
    const error = ref<unknown>(null);
    const destination = computed(() => {
        const from = router.options.history.state?.from;
        return typeof from === 'string' && from.startsWith('/') && !from.startsWith('//') && from !== '/login'
            && router.resolve(from).matched.length ? from : '/';
    });
    const callbackError = computed(() => {
        const messages: Record<string, string> = {
            feishu_permission_denied: '飞书应用尚未开通通讯录读取权限，请联系管理员开通并发布生效。你仍可使用原有账号密码登录。',
            invalid_oauth_state: '飞书登录状态已失效，请从当前登录页重新发起，并使用同一浏览器完成授权。',
            invalid_oauth_callback: '飞书授权已取消或登录已过期，请重新发起登录。',
            feishu_tenant_mismatch: '请使用指定企业的飞书员工账号登录。',
            feishu_employee_pending_sync: '该员工尚未启用，请激活飞书后由管理员重新同步组织架构。',
            feishu_employee_unavailable: '飞书员工未激活、已冻结或已离职，请联系企业管理员。',
            feishu_identity_disabled: '飞书身份关联已停用，请联系平台管理员。',
            feishu_not_configured: '飞书登录尚未配置，请联系平台管理员。',
        };
        const code = route.query.feishu_error;
        return typeof code === 'string' && code
            ? (Object.hasOwn(messages, code) ? messages[code] : '飞书登录未完成，请重试。若持续失败，请联系管理员核对应用权限、企业及员工状态。') : '';
    });
    async function submit(event: SubmitEvent) {
        event.preventDefault();
        pending.value = true;
        error.value = null;
        try {
            await localSignIn.value(username.value, password.value);
        } catch (failure) { error.value = failure; }
        finally { password.value = ''; pending.value = false; }
    }
    return () => {
        if (user.value) return <Redirect to={destination.value} />;
        return <div class="login-page">
            <header class="login-header"><Brand /></header>
            <main class="login-card">
                <h1>登录 AI 中台</h1><p>使用员工账号或企业飞书身份登录</p>
                {qrOpen.value ? <FeishuQrLogin returnTo={destination.value} />
                    : <form onSubmit={event => void submit(event)} class="space-y-4" aria-label="本地账号登录">
                    <Field label="员工账号" name="username" value={username.value} onInput={event => username.value = (event.target as HTMLInputElement).value}
                        autocomplete="username" autocapitalize="none" spellcheck={false} required minlength={3} maxlength={64}
                        pattern="[a-zA-Z0-9][a-zA-Z0-9_.\-]*" placeholder="请输入员工账号" disabled={pending.value || loading.value} />
                    <PasswordField label="登录密码" name="password" value={password.value} onInput={event => password.value = (event.target as HTMLInputElement).value}
                        autocomplete="current-password" required maxlength={128} placeholder="请输入登录密码" disabled={pending.value || loading.value} />
                    <Button type="submit" busy={pending.value || loading.value} class="login-submit">账号密码登录</Button>
                </form>}
                <div class="mt-4 space-y-4">
                    <ErrorNotice error={error.value || callbackError.value} />
                    <Button variant="secondary" busy={pending.value || loading.value} class="login-submit" onClick={() => { error.value = null; qrOpen.value = !qrOpen.value; }}>
                        {qrOpen.value ? '返回账号密码登录' : '飞书扫码登录'}
                    </Button>
                </div>
                <p class="mt-5 text-center text-xs leading-6 text-muted">企业员工首次登录自动加入。模型使用权限需另行申请。</p>
                <div class="mt-4 flex items-center justify-center gap-1.5 text-xs text-muted"><LockKeyhole size={12} aria-hidden="true" />请妥善保管登录信息</div>
            </main>
            <footer class="login-footer">BLM AI Platform · 企业 AI 中台</footer>
        </div>;
    };
}, { name: 'LoginPage', inheritAttrs: false });

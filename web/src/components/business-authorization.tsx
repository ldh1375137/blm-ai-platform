import { defineComponent, onBeforeUnmount, ref, watch } from 'vue';
import { useAuth } from '../auth';
import { api, type BusinessAuthorization as Authorization } from '../lib/api';
import { Badge, Button, ErrorNotice, Field, PasswordField, Modal, Panel } from './ui';

export const BusinessAuthorization = defineComponent(() => {
    const auth = useAuth();
    const state = ref<Authorization | null>(null);
    const error = ref<unknown>(null);
    const formError = ref<unknown>(null);
    const loading = ref(false);
    const busy = ref(false);
    const opened = ref(false);
    const clock = ref(Date.now());
    const revision = ref(0);
    const timer = window.setInterval(() => {
        clock.value = Date.now();
        if (state.value?.status === 'authorized' && state.value.expires_at && state.value.expires_at * 1000 <= clock.value) state.value.status = 'expired';
    }, 1000);
    onBeforeUnmount(() => window.clearInterval(timer));
    watch(() => [auth.user?.id, revision.value], (_value, _previous, onCleanup) => {
        const controller = new AbortController();
        error.value = null; loading.value = true;
        if (!auth.user) { state.value = null; loading.value = false; return; }
        api.businessAuthorization(controller.signal)
            .then(value => { if (!controller.signal.aborted) state.value = value; })
            .catch(failure => { if (!controller.signal.aborted) error.value = failure; })
            .finally(() => { if (!controller.signal.aborted) loading.value = false; });
        onCleanup(() => controller.abort());
    }, { immediate: true });
    async function authorize(event: SubmitEvent) {
        event.preventDefault();
        const form = event.currentTarget as HTMLFormElement;
        const passwordInput = form.elements.namedItem("password") as HTMLInputElement;
        busy.value = true; formError.value = null;
        try {
            await api.authorizeBusiness(passwordInput.value);
            opened.value = false; revision.value += 1;
        } catch (failure) { formError.value = failure; passwordInput.value = ''; }
        finally { busy.value = false; }
    }
    async function revoke() {
        busy.value = true; error.value = null;
        try { await api.revokeBusinessAuthorization(); revision.value += 1; }
        catch (failure) { error.value = failure; }
        finally { busy.value = false; }
    }
    return () => <Panel id="business-authorization" class="mt-4 p-4">
        <div class="mb-4 flex flex-wrap items-center justify-between gap-3"><h2 class="text-sm font-semibold">业务系统授权</h2>
            <Button variant="secondary" disabled={loading.value || busy.value} onClick={() => revision.value += 1}>刷新状态</Button></div>
        <ErrorNotice error={error.value} />
        {loading.value ? <p role="status" class="text-sm text-muted">正在读取业务授权…</p> : state.value && <>
            <div class="mb-3 flex flex-wrap items-center gap-3"><Badge tone={state.value.status === 'authorized' ? 'success' : state.value.status === 'expired' ? 'warning' : 'neutral'}>
                {{ unbound: '未绑定业务账号', unauthorized: '未授权', authorized: '已授权', expired: '已过期' }[state.value.status]}</Badge>
                {state.value.account && <span class="text-sm">{state.value.account.display_name}（{state.value.account.username}）</span>}</div>
            <p class="text-sm text-muted">授权后，你可以通过 Chat 用自然语言查询业务信息，访问范围遵循你的业务权限。</p>
            {state.value.status === 'unbound' ? <p class="mt-3 text-sm text-muted">请联系管理员绑定或核对业务账号后再授权。</p> : <>
                {!state.value.ready && <p class="mt-3 text-sm text-muted">业务授权服务尚未配置完成，请联系管理员。</p>}
                {state.value.status === 'authorized' && state.value.expires_at && <p class="mt-3 text-xs text-muted">授权有效至 {new Date(state.value.expires_at * 1000).toLocaleString('zh-CN')}；业务系统提前撤销登录时需重新授权。</p>}
                <div class="mt-4 flex flex-wrap gap-3"><Button disabled={!state.value.ready || busy.value} onClick={() => { formError.value = null; opened.value = true; }}>
                    {state.value.status === 'unauthorized' ? '授权业务系统' : '重新授权'}</Button>
                    {state.value.status !== 'unauthorized' && <Button variant="secondary" busy={busy.value} onClick={() => void revoke()}>解除授权</Button>}</div>
            </>}
        </>}
        {opened.value && <Modal title="授权业务系统" busy={busy.value} error={formError.value} onClose={() => { opened.value = false; }}>
            <p class="mb-4 text-sm text-muted">请输入已绑定业务账号的登录密码。中台不保存密码，可由浏览器密码管理器记住并自动填充；每次授权仍需点击确认，有效期最长8小时。</p>
            <form autocomplete="on" onSubmit={event => void authorize(event)}><fieldset disabled={busy.value} class="space-y-4">
                <Field label="已绑定业务账号" name="username" value={state.value?.account?.username ?? ''} readonly autocomplete="username" />
                <PasswordField label="业务账号密码" name="password" required minlength={2} maxlength={50} autocomplete="current-password" />
                <Button type="submit" busy={busy.value}>确认授权</Button>
            </fieldset></form>
        </Modal>}
    </Panel>;
}, { name: 'BusinessAuthorization', inheritAttrs: false });

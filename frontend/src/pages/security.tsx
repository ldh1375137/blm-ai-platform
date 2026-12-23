import { defineComponent, ref, watch } from 'vue';
import { Building2, Fingerprint } from '@lucide/vue';
import { useAuth } from '../auth';
import { api, type PersonalProfile } from '../lib/api';
import { Badge, Button, ErrorNotice, Modal, PageHeader, Panel, PasswordField } from '../components/ui';

export const SecurityPage = defineComponent(() => {
    const auth = useAuth();
    const profile = ref<PersonalProfile | null>(null);
    const loading = ref(false);
    const error = ref<unknown>(null);
    const revision = ref(0);
    const changingPassword = ref(false);
    const savingPassword = ref(false);
    const passwordError = ref<unknown>(null);
    const passwordSuccess = ref('');
    async function changePassword(event: SubmitEvent) {
        event.preventDefault();
        const form = event.currentTarget as HTMLFormElement;
        const data = new FormData(form);
        const password = String(data.get('new_password'));
        if (password !== String(data.get('confirm_password'))) {
            passwordError.value = new Error('两次输入的新密码不一致');
            return;
        }
        savingPassword.value = true; passwordError.value = null;
        try {
            await api.changePassword(String(data.get('current_password')), password);
            form.reset(); changingPassword.value = false;
            passwordSuccess.value = '密码已修改，其他旧登录会话已失效。';
            revision.value += 1;
        } catch (failure) { passwordError.value = failure; }
        finally { savingPassword.value = false; }
    }
    watch(() => [auth.user?.id, revision.value], (_value, _previous, onCleanup) => {
        profile.value = null; error.value = null;
        if (!auth.user) return;
        const controller = new AbortController();
        loading.value = true;
        api.profile(controller.signal)
            .then(result => { if (!controller.signal.aborted) profile.value = result; })
            .catch(failure => { if (!controller.signal.aborted) error.value = failure; })
            .finally(() => { if (!controller.signal.aborted) loading.value = false; });
        onCleanup(() => controller.abort());
    }, { immediate: true });
    return () => <>
        <PageHeader eyebrow="MY PROFILE" title="个人资料" description="查看本人的员工信息、所属部门与当前有效角色。"
            action={<Button variant="secondary" busy={loading.value} disabled={loading.value} onClick={() => revision.value += 1}>刷新</Button>} />
        <ErrorNotice error={error.value} />
        {passwordSuccess.value && <p role="status" class="mb-3 text-sm text-brand">{passwordSuccess.value}</p>}
        {loading.value && <Panel class="p-4"><p role="status">正在加载个人资料…</p></Panel>}
        {profile.value && <div class="grid items-start gap-4 xl:grid-cols-2">
            <Panel class="p-4">
                <div class="mb-4 flex items-center justify-between"><h2 class="text-sm font-semibold">员工信息</h2><Fingerprint size={19} class="text-brand" aria-hidden="true" /></div>
                <p class="text-lg font-semibold">{profile.value.display_name}</p>
                <div class="my-4"><Badge tone={profile.value.status === 1 ? 'success' : 'neutral'}>{profile.value.status === 1 ? '账号启用' : '账号未启用'}</Badge></div>
                <dl class="space-y-4 border-t border-line pt-5 text-sm">
                    <div class="flex justify-between gap-4"><dt class="shrink-0 text-muted">中台账号</dt><dd class="break-all font-mono">{profile.value.username}</dd></div>
                    <div class="flex justify-between gap-4"><dt class="shrink-0 text-muted">员工标识</dt><dd class="break-all font-mono">{profile.value.id}</dd></div>
                    <div class="flex justify-between gap-4"><dt class="shrink-0 text-muted">登录方式</dt><dd>{profile.value.login_methods.join(' / ') || '暂无可用登录方式'}</dd></div>
                </dl>
                {profile.value.login_methods.includes('账号密码') && <div class="mt-5 border-t border-line pt-4"><Button type="button" onClick={() => { passwordError.value = null; passwordSuccess.value = ''; changingPassword.value = true; }}>修改密码</Button><p class="mt-3 text-xs text-muted">飞书用户初始密码与中台账号相同；修改后请使用新密码登录。</p></div>}
            </Panel>
            <Panel class="p-4">
                <h2 class="mb-4 flex items-center gap-2 text-sm font-semibold"><Building2 size={18} class="text-brand" aria-hidden="true" />部门与角色</h2>
                <dl class="space-y-4 text-sm">
                    <div><dt class="mb-2 text-muted">所属部门</dt><dd class="flex flex-wrap gap-2">{profile.value.departments.length ? profile.value.departments.map(department =>
                        <Badge key={department.id}>{department.name}{department.primary ? '（主部门）' : ''}{department.status !== 1 ? '（已停用）' : ''}</Badge>) : '暂未分配部门'}</dd></div>
                    <div><dt class="mb-2 text-muted">当前角色</dt><dd class="flex flex-wrap gap-2">{profile.value.roles.length ? profile.value.roles.map(role =>
                        <Badge key={role.id}>{role.name}</Badge>) : '暂无有效角色'}</dd></div>
                </dl>
                <p class="mt-5 border-t border-line pt-4 text-xs leading-6 text-muted">员工姓名、部门来自组织目录；角色由平台管理员配置。部门归属不代表管理权限，模型使用需单独获得授权。</p>
            </Panel>
        </div>}
        {changingPassword.value && <Modal title="修改登录密码" busy={savingPassword.value} error={passwordError.value} onClose={() => changingPassword.value = false}>
            <form onSubmit={event => void changePassword(event)}><fieldset disabled={savingPassword.value} class="space-y-4">
                <PasswordField label="原密码" name="current_password" required maxlength={128} autocomplete="current-password" />
                <PasswordField label="新密码" name="new_password" required maxlength={128} autocomplete="new-password" />
                <PasswordField label="确认新密码" name="confirm_password" required maxlength={128} autocomplete="new-password" />
                <p class="text-xs text-muted">保存后当前登录保留，其他旧登录会话失效。</p>
                <Button type="submit" busy={savingPassword.value}>保存新密码</Button>
            </fieldset></form>
        </Modal>}
    </>;
}, { name: 'SecurityPage', inheritAttrs: false });

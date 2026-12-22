import { defineComponent, toRefs } from 'vue';
import { Fingerprint, ShieldCheck } from '@lucide/vue';
import { useAuth } from '../auth';
import { Badge, PageHeader, Panel } from '../components/ui';

export const SecurityPage = defineComponent(() => {
    const { user } = toRefs(useAuth());
    return () => <>
        <PageHeader eyebrow="MY ACCOUNT" title="账号安全" description="查看企业工作身份与登录方式。" />
        <div class="grid items-start gap-4 xl:grid-cols-2">
            <Panel class="p-4">
                <div class="mb-4 flex items-center justify-between"><h2 class="text-sm font-semibold">我的资料</h2><Fingerprint size={19} class="text-brand" aria-hidden="true" /></div>
                <p class="text-lg font-semibold">{user.value?.display_name}</p>
                <div class="my-4"><Badge tone="success">{user.value?.admin ? '平台管理员' : '团队成员'}</Badge></div>
                <dl class="space-y-4 border-t border-line pt-5 text-xs">
                    <div class="flex justify-between gap-4"><dt class="text-muted">中台账号</dt><dd class="font-mono">{user.value?.username}</dd></div>
                    <div class="flex justify-between gap-4"><dt class="text-muted">员工标识</dt><dd class="break-all font-mono">{user.value?.id}</dd></div>
                    <div class="flex justify-between gap-4"><dt class="text-muted">支持的登录方式</dt><dd>原有账号密码 / 企业飞书</dd></div>
                </dl>
            </Panel>
            <Panel class="p-4">
                <h2 class="mb-4 flex items-center gap-2 text-sm font-semibold"><ShieldCheck size={18} class="text-brand" aria-hidden="true" />企业身份认证</h2>
                <p class="text-sm leading-7 text-muted">原有本地账号可继续使用原密码登录。飞书员工的姓名、部门和状态在飞书登录时同步；飞书凭据在飞书管理。</p>
                <p class="mt-3 text-sm leading-7 text-muted">中台角色、管理范围及模型授权由平台管理员配置。</p>
            </Panel>
        </div>
    </>;
}, { name: 'SecurityPage', inheritAttrs: false });

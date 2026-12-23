import { computed, defineComponent, toRefs } from 'vue';
import { ArrowRight, ArrowUpRight, Boxes, Fingerprint, Plug, ShieldCheck, Users } from '@lucide/vue';
import { RouterLink } from 'vue-router';
import { useAuth } from '../auth';
import { ServiceStatus } from '../components/service-status';
import { Badge, PageHeader, Panel } from '../components/ui';

export const OverviewPage = defineComponent(() => {
    const { user } = toRefs(useAuth());
    const date = computed(() => new Date().toLocaleDateString('zh-CN', { month: 'long', day: 'numeric', weekday: 'long' }));
    const entries = computed(() => [
        { title: '模型目录', text: '查看已发布模型、数据发送范围并提交使用申请。', icon: Boxes, path: '/model-catalog', status: '可使用' },
        { title: 'MCP 管理', text: '管理 MCP 服务与工具授权，查看工具目录及调用记录。', icon: Plug, path: '/mcp/tools', status: '可使用' },
        { title: user.value?.admin ? '用户管理' : '个人资料', text: user.value?.admin ? '查看员工目录，管理角色与数据范围。' : '查看员工资料、所属部门与角色。',
            icon: user.value?.admin ? Users : ShieldCheck, path: user.value?.admin ? '/accounts' : '/security', status: '可使用' },
    ]);
    return () => {
        return <>
        <PageHeader eyebrow="WORKSPACE OVERVIEW" title="工作台" description="查看工作入口、当前身份及基础服务状态。"
            action={<span class="text-xs text-muted">{date.value}</span>} />
        <section class="workspace-welcome">
            <div><h2>欢迎回来，{user.value?.display_name}</h2><p>选择下方入口，管理团队账号与 AI 资源。</p></div>
            <RouterLink to="/security" class="ui-button ui-button--secondary">查看个人资料<ArrowUpRight size={14} aria-hidden="true" /></RouterLink>
        </section>
        <div class="mb-3 grid gap-3 md:grid-cols-3">
            {entries.value.map(entry => <RouterLink key={entry.path} to={entry.path} class="workspace-entry">
                <div class="mb-4 flex items-center justify-between"><entry.icon size={20} strokeWidth={1.6} class="text-brand" aria-hidden="true" />
                    <Badge tone={entry.status === '可使用' ? 'success' : 'neutral'}>{entry.status}</Badge></div>
                <div class="flex items-center justify-between"><h2>{entry.title}</h2><ArrowRight size={14} class="text-muted" aria-hidden="true" /></div>
                <p>{entry.text}</p>
            </RouterLink>)}
        </div>
        <div class="grid items-start gap-3 xl:grid-cols-[1.65fr_1fr]">
            <ServiceStatus />
            <Panel class="p-4"><div class="mb-4 flex items-center justify-between"><h2 class="text-sm font-medium">我的工作身份</h2><Fingerprint size={18} class="text-brand" aria-hidden="true" /></div>
                <div class="flex items-center gap-3"><span class="app-avatar">{user.value?.display_name.slice(0, 1)}</span>
                    <div><p class="text-sm">{user.value?.display_name}</p><p class="mt-1 text-xs text-muted">{user.value?.username}</p></div></div>
                <dl class="mt-4 space-y-3 border-t border-line pt-4 text-sm"><div class="flex justify-between"><dt class="text-muted">账号类型</dt><dd>{user.value?.admin ? '账号管理员' : '团队成员'}</dd></div>
                    <div class="flex justify-between"><dt class="text-muted">平台登录入口</dt><dd>账号密码 / 企业飞书</dd></div></dl>
                <RouterLink to="/security" class="mt-4 flex items-center justify-between border-t border-line pt-4 text-sm text-brand">查看个人资料<ArrowUpRight size={14} aria-hidden="true" /></RouterLink>
            </Panel>
        </div>
    </>;
    };
}, { name: 'OverviewPage', inheritAttrs: false });

import { computed, defineComponent, inject, ref, toRefs } from 'vue';
import type { Ref } from 'vue';
import { ArrowRight, ArrowUpRight, BookOpen, Boxes, Fingerprint, Plug, Settings2 } from '@lucide/vue';
import { RouterLink, useRoute } from 'vue-router';
import { useAuth } from '../auth';
import { ServiceStatus } from '../components/service-status';
import { PageHeader, Panel } from '../components/ui';
import type { SystemMenu } from '../lib/api';

export const OverviewPage = defineComponent(() => {
    const { user } = toRefs(useAuth());
    const route = useRoute();
    const navigation = inject<Ref<SystemMenu[]>>('navigation', ref([]));
    const date = computed(() => new Date().toLocaleDateString('zh-CN', { year: 'numeric', month: 'long', day: 'numeric', weekday: 'long' }));
    const entries = computed(() => {
        const shortcuts = navigation.value.filter(item => item.welcome_entry && item.path !== '/chat')
            .sort((a, b) => b.kind - a.kind);
        const catalog = shortcuts.find(item => item.path === '/model-catalog');
        const modelGroup = catalog && navigation.value.find(item => item.id === catalog.parent_id && item.kind === 1);
        if (!modelGroup) return shortcuts;
        return shortcuts.filter(item => item.id !== modelGroup.id).map(item => item === catalog ? modelGroup : item);
    });
    const chat = computed(() => navigation.value.find(item => item.path === '/chat'));
    const icons = {book:BookOpen,boxes:Boxes,settings:Settings2,plug:Plug};
    return () => {
        return <>
        <PageHeader eyebrow="WORKBENCH" title="工作台"
            action={<span class="text-xs text-muted">{date.value}</span>} />
        <section class="workspace-welcome">
            <div><h2>欢迎回来，{user.value?.display_name}</h2></div>
            <div class="flex flex-wrap gap-2">
                {chat.value && <RouterLink to={{path:chat.value.path,query:typeof route.query.skill==='string'?{skill:route.query.skill}:{}}} class="ui-button ui-button--primary">进入 Chat 对话<ArrowRight size={14} aria-hidden="true" /></RouterLink>}
                <RouterLink to="/security" class="ui-button ui-button--secondary">查看个人资料<ArrowUpRight size={14} aria-hidden="true" /></RouterLink>
            </div>
        </section>
        <div class="mb-3 grid gap-3 md:grid-cols-2 xl:grid-cols-3">
            {entries.value.map(entry => {
                const Icon = icons[entry.icon as keyof typeof icons] || Boxes;
                return <Panel key={entry.id} class="workspace-entry">
                    <div class="mb-4 flex items-center gap-2"><Icon size={20} strokeWidth={1.6} class="text-brand" aria-hidden="true" /><h2>{entry.name}</h2></div>
                    {entry.kind===2?<RouterLink to={entry.path} class="ui-button ui-button--secondary">查看模型<ArrowRight size={14} aria-hidden="true" /></RouterLink>
                    :<div class="flex flex-wrap gap-2">{navigation.value.filter(child=>child.parent_id===entry.id).map(child=><RouterLink key={child.id} to={child.path} class="ui-button ui-button--secondary">{child.name}</RouterLink>)}</div>}
                </Panel>;
            })}
        </div>
        <div class="grid items-start gap-3 xl:grid-cols-[1.65fr_1fr]">
            <ServiceStatus showDetails={navigation.value.some(item=>item.path==='/services')} />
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

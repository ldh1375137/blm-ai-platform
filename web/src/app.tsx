import { LoaderCircle, WifiOff } from '@lucide/vue';
import { computed, defineComponent, nextTick, provide, shallowRef, watch } from 'vue';
import type { InjectionKey, ShallowRef } from 'vue';
import { RouterLink, RouterView, useRoute, useRouter } from 'vue-router';
import { clearDictionaries } from './lib/dictionaries';
import { useAuth } from './auth';
import { Brand } from './components/brand';
import { Button, ErrorNotice, Panel } from './components/ui';

export const SessionGate = defineComponent(() => {
    const auth = useAuth();
    const route = useRoute();
    const router = useRouter();
    watch(() => [auth.loading, auth.error, auth.user, route.path], () => {
        if (!auth.loading && !auth.error && !auth.user) {
            void router.replace({ path: '/login', state: { from: route.path } });
        }
    }, { immediate: true });
    return () => {
        if (auth.loading) return <div class="flex min-h-screen flex-col items-center justify-center gap-6 bg-canvas"><Brand /><p role="status" class="flex items-center gap-2 text-sm text-muted"><LoaderCircle size={16} class="animate-spin" aria-hidden="true" />正在确认登录状态…</p></div>;
        if (auth.error) return <div class="flex min-h-screen items-center justify-center bg-canvas p-6"><Panel class="w-full max-w-md p-8"><WifiOff size={28} class="mb-5 text-muted" aria-hidden="true" /><h1 class="mb-4 text-xl font-semibold">暂时无法连接工作空间</h1><ErrorNotice error={auth.error} /><div class="mt-6 flex items-center gap-4"><Button onClick={() => void auth.refresh()}>重新连接</Button><RouterLink to="/login" class="text-sm text-muted">返回登录</RouterLink></div></Panel></div>;
        return auth.user ? <RouterView /> : null;
    };
}, { name: 'SessionGate' });

export const activeMenuTitle: InjectionKey<ShallowRef<{ path: string; name: string } | undefined>> = Symbol('activeMenuTitle');

export const App = defineComponent(() => {
    const route = useRoute();
    const auth = useAuth();
    watch(() => auth.user?.id, () => clearDictionaries(), { flush: 'sync' });
    const menuTitle = shallowRef<{ path: string; name: string }>();
    provide(activeMenuTitle, menuTitle);
    const menuPath = computed(() => typeof route.meta.menuPath === 'string' ? route.meta.menuPath : route.path);
    watch([menuPath, menuTitle], ([pathname, selected]) => {
        const titles: Record<string, string> = {
            '/resources':'资源管理','/connections':'业务连接','/client-applications':'应用接入','/': '工作台', '/login': '登录', '/models': '模型接入', '/tools': 'MCP 管理', '/chat': 'Chat 对话',
            '/accounts': '用户管理', '/security': '个人资料', '/services': '服务监控', '/skills': 'Skill配置', '/agents': 'Agent配置',
            '/skills/audits': '操作日志', '/agents/tasks': '任务管理', '/agents/versions':'版本管理', '/agents/evaluations':'评测管理',
            '/organization': '部门管理', '/roles': '角色管理', '/menus': '菜单管理', '/dictionaries': '字典管理', '/identity-audits': '操作审计',
            '/model-catalog': '逻辑模型',
            '/api-keys': '访问密钥', '/employee-keys': '员工密钥', '/usage': '用量记录', '/team-usage': '员工用量', '/invocation-settings': '成本趋势', '/budget-settings': '预算配置',
            '/mcp/tools': 'MCP 工具', '/mcp/servers': 'MCP 服务', '/mcp/audits': '管理审计', '/mcp/calls': '调用记录',
        };
        const title = selected?.path === pathname ? selected.name : titles[pathname];
        document.title = `${title ?? '页面未找到'} · BLM AI`;
    }, { immediate: true });
    watch(() => [route.path, auth.user?.admin] as const, async () => {
        await nextTick();
        document.getElementById('main-content')?.focus();
    }, { immediate: true, flush: 'post' });
    return () => <RouterView />;
}, { name: 'App' });

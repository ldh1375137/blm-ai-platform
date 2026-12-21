import { LoaderCircle, WifiOff } from 'lucide-react';
import { useEffect } from 'react';
import { Link, Navigate, Outlet, Route, Routes, useLocation } from 'react-router-dom';

import { useAuth } from './auth';
import { Brand } from './components/brand';
import { Layout } from './components/layout';
import { ServiceStatus } from './components/service-status';
import { Button, ErrorNotice, PageHeader, Panel } from './components/ui';
import { AccountsPage } from './pages/accounts';
import { CatalogPage } from './pages/catalog';
import { LoginPage } from './pages/login';
import { OverviewPage } from './pages/overview';
import { RolesPage, MenusPage, DictionariesPage } from './pages/system';
import { SecurityPage } from './pages/security';
import { ModelsPage } from './pages/models';
import { ApiKeysPage } from './pages/api-keys';
import { ModelUsagePage } from './pages/model-usage';
import { InvocationSettingsPage } from './pages/invocation-settings';
import { OrganizationPage } from './pages/organization';
import { IdentityAuditsPage } from './pages/identity-audits';
import { ModelCatalogPage } from './pages/model-catalog';
import { ApplicationsPage, ApprovalsPage } from './pages/model-applications';
import { ModelPublishingPage } from './pages/model-publishing';

function SessionGate() {
    const { user, loading, error, refresh } = useAuth();
    const location = useLocation();
    if (loading) return <div className="flex min-h-screen flex-col items-center justify-center gap-6 bg-canvas"><Brand /><p role="status" className="flex items-center gap-2 text-sm text-muted"><LoaderCircle size={16} className="animate-spin" aria-hidden="true" />正在确认登录状态…</p></div>;
    if (error) return <div className="flex min-h-screen items-center justify-center bg-canvas p-6"><Panel className="w-full max-w-md p-8"><WifiOff size={28} className="mb-5 text-muted" aria-hidden="true" /><h1 className="mb-4 text-xl font-semibold">暂时无法连接工作空间</h1><ErrorNotice error={error} /><div className="mt-6 flex items-center gap-4"><Button onClick={() => void refresh()}>重新连接</Button><Link to="/login" className="text-sm text-muted">返回登录</Link></div></Panel></div>;
    if (!user) return <Navigate to="/login" replace state={{ from: location.pathname }} />;
    return <Outlet />;
}

export function App() {
    const { pathname } = useLocation();
    useEffect(() => {
        const titles: Record<string, string> = {
            '/': '工作台', '/login': '登录', '/models': '模型资源', '/tools': '工具技能',
            '/accounts': '用户管理', '/security': '账号安全', '/services': '服务监控',
            '/organization': '部门管理', '/roles': '角色管理', '/menus': '菜单管理', '/dictionaries': '字典管理', '/identity-audits': '操作审计',
            '/model-catalog': '模型目录', '/applications': '我的申请',
            '/approvals': '使用审批', '/model-publishing': '模型发布',
            '/api-keys': '访问密钥', '/usage': '用量记录', '/invocation-settings': '预算费率',
        };
        document.title = `${titles[pathname] ?? '页面未找到'} · BLM AI`;
        document.getElementById('main-content')?.focus();
    }, [pathname]);

    return <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route element={<SessionGate />}>
            <Route element={<Layout />}>
                <Route index element={<OverviewPage />} />
                <Route path="models" element={<ModelsPage />} />
                <Route path="api-keys" element={<ApiKeysPage />} />
                <Route path="usage" element={<ModelUsagePage />} />
                <Route path="invocation-settings" element={<InvocationSettingsPage />} />
                <Route path="model-catalog" element={<ModelCatalogPage />} />
                <Route path="applications" element={<ApplicationsPage />} />
                <Route path="approvals" element={<ApprovalsPage />} />
                <Route path="model-publishing" element={<ModelPublishingPage />} />
                <Route path="tools" element={<CatalogPage kind="tools" />} />
                <Route path="roles" element={<RolesPage />} />
                <Route path="menus" element={<MenusPage />} />
                <Route path="dictionaries" element={<DictionariesPage />} />
                <Route path="accounts" element={<AccountsPage />} />
                <Route path="organization" element={<OrganizationPage />} />
                <Route path="identity-audits" element={<IdentityAuditsPage />} />
                <Route path="security" element={<SecurityPage />} />
                <Route path="services" element={<><PageHeader eyebrow="SERVICE HEALTH" title="服务监控" description="查看身份、平台与工具服务的当前存活状态和基础就绪情况。" /><ServiceStatus expanded /></>} />
                <Route path="*" element={<Panel className="p-10 text-center"><p className="mb-3 font-mono text-sm text-muted">404</p><h1 className="text-xl font-semibold">这个页面暂时不在工作空间里</h1><Link to="/" className="mt-5 inline-block text-sm text-brand">返回工作台 →</Link></Panel>} />
            </Route>
        </Route>
    </Routes>;
}

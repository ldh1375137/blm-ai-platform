import { Activity, ArrowUpRight, Boxes, Building2, ChevronRight, ClipboardList, LayoutDashboard, LogOut, Settings2, Users } from 'lucide-react';
import { useState } from 'react';
import { Link, NavLink, Outlet, useLocation } from 'react-router-dom';

import { useAuth } from '../auth';
import { Brand } from './brand';
import { Badge, Button, ErrorNotice } from './ui';

const navigation = [
    { path: '/', title: '工作台', icon: LayoutDashboard, group: '工作空间' },
    { path: '/models', title: '模型资源', icon: Boxes, group: '工作空间' },
    { path: '/tools', title: '工具与技能', icon: Settings2, group: '工作空间' },
    { path: '/accounts', title: '员工账号', icon: Users, group: '平台管理' },
    { path: '/organization', title: '部门与角色', icon: Building2, group: '平台管理' },
    { path: '/identity-audits', title: '身份管理审计', icon: ClipboardList, group: '平台管理', permission: 'audit:read' },
    { path: '/services', title: '服务状态', icon: Activity, group: '平台管理' },
];

export function Layout() {
    const { user, signOut } = useAuth();
    const [leaving, setLeaving] = useState(false);
    const [error, setError] = useState<unknown>(null);
    const { pathname } = useLocation();
    const items = navigation.filter(item => !item.permission || user?.permissions?.includes(item.permission));
    const title = navigation.find(item => item.path === pathname)?.title ?? '账号与安全';

    async function logout() {
        setLeaving(true);
        setError(null);
        try { await signOut(); } catch (failure) { setError(failure); } finally { setLeaving(false); }
    }

    return <div className="min-h-screen bg-canvas">
        <a href="#main-content" className="skip-link">跳至页面内容</a>
        <aside className="fixed inset-y-0 left-0 z-20 hidden w-60 flex-col border-r border-line bg-white lg:flex">
            <Link to="/" className="px-6 pt-8 pb-7" aria-label="BLM AI 工作台"><Brand /></Link>
            <div className="mx-4 mb-7 flex items-center gap-3 rounded-lg border border-line px-3 py-3">
                <span className="flex h-8 w-8 items-center justify-center rounded-md bg-surface text-xs font-semibold">BLM</span>
                <div><p className="text-sm font-medium">企业工作空间</p><p className="mt-0.5 text-[11px] text-muted">Enterprise workspace</p></div>
            </div>
            <nav aria-label="主导航" className="flex-1 px-3">
                {items.map((item, index) => <div key={item.path}>
                    {(index === 0 || items[index - 1].group !== item.group) &&
                        <p className={`px-3 pb-2 text-[11px] font-medium tracking-wider text-muted ${index ? 'mt-7' : ''}`}>{item.group}</p>}
                    <NavLink to={item.path} end className={({ isActive }) =>
                        `mb-1 flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm transition-colors ${isActive ? 'bg-brand-soft font-medium text-brand' : 'text-muted hover:bg-surface hover:text-ink'}`}>
                        <item.icon size={18} strokeWidth={1.7} aria-hidden="true" />{item.title}
                    </NavLink>
                </div>)}
            </nav>
            <div className="m-4 rounded-lg bg-surface p-4">
                <p className="text-xs font-medium text-ink">让每一次连接，都有价值。</p>
                <p className="mt-2 text-xs leading-5 text-muted">从统一身份开始，连接团队的 AI 能力。</p>
            </div>
            <div className="border-t border-line p-4">
                <Link to="/security" className="flex items-center gap-3 rounded-lg p-1 hover:bg-surface">
                    <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-brand-soft text-sm font-semibold text-brand">{user?.display_name.slice(0, 1)}</span>
                    <div className="min-w-0 flex-1"><p className="truncate text-sm font-medium">{user?.display_name}</p>
                        <p className="mt-0.5 text-xs text-muted">{user?.admin ? '账号管理员' : '团队成员'}</p></div>
                    <ArrowUpRight size={15} className="text-muted" aria-hidden="true" />
                </Link>
                <Button variant="ghost" busy={leaving} onClick={() => void logout()} className="mt-3 w-full !justify-start !px-1 text-xs">
                    <LogOut size={15} aria-hidden="true" />退出登录
                </Button>
                <ErrorNotice error={error} />
            </div>
        </aside>
        <div className="lg:pl-60">
            <header className="flex min-h-18 items-center justify-between gap-3 border-b border-line bg-white px-5 sm:px-9">
                <div className="lg:hidden"><Link to="/" aria-label="BLM AI 工作台"><Brand /></Link></div>
                <div className="hidden items-center gap-2 text-xs text-muted lg:flex">工作空间<ChevronRight size={13} aria-hidden="true" /><span className="text-ink">{title}</span></div>
                <div className="flex items-center gap-3"><Badge>本地账号</Badge>
                    <Link to="/security" className="rounded-md px-2 py-1 text-sm text-muted hover:text-ink" aria-label="账号与安全"><Settings2 size={18} aria-hidden="true" /></Link>
                    <Button variant="ghost" busy={leaving} onClick={() => void logout()} className="!px-2 lg:hidden" aria-label="退出登录"><LogOut size={17} aria-hidden="true" /></Button>
                </div>
            </header>
            <nav aria-label="移动端导航" className="flex gap-1 overflow-x-auto border-b border-line bg-white px-3 py-2 lg:hidden">
                {items.map(item => <NavLink key={item.path} to={item.path} end className={({ isActive }) =>
                    `shrink-0 rounded-md px-3 py-2 text-xs ${isActive ? 'bg-brand-soft font-medium text-brand' : 'text-muted'}`}>{item.title}</NavLink>)}
            </nav>
            <main id="main-content" tabIndex={-1} className="mx-auto max-w-[1440px] px-5 pt-8 pb-12 outline-none sm:px-9 lg:pt-10">
                <div className="mb-4 lg:hidden"><ErrorNotice error={error} /></div>
                <Outlet />
            </main>
            <footer className="mx-5 flex flex-wrap justify-between gap-2 border-t border-line py-5 text-[11px] text-muted sm:mx-9">
                <span>BLM AI Platform · 统一的企业智能入口</span><span>v0.1 · 身份与服务基础能力</span>
            </footer>
        </div>
    </div>;
}

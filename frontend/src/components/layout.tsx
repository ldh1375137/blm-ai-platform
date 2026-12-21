import { Activity, ArrowLeft, ArrowLeftRight, Boxes, Building2, ChevronDown, ClipboardList, LayoutDashboard, LogOut, Menu, PanelLeftClose, PanelLeftOpen, PanelsTopLeft, Search, Settings2, Users, X } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { Link, NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom';

import { useAuth } from '../auth';
import { Brand } from './brand';
import { Button, ErrorNotice } from './ui';

const navigation = [
    { path: '/', title: '工作台', icon: LayoutDashboard, group: '工作空间' },
    { path: '/model-catalog', title: '模型目录', icon: Boxes, group: '工作空间' },
    { path: '/applications', title: '我的申请与授权', icon: ClipboardList, group: '工作空间' },
    { path: '/models', title: '模型资源', icon: Boxes, group: '工作空间' },
    { path: '/tools', title: '工具与技能', icon: Settings2, group: '工作空间' },
    { path: '/accounts', title: '员工账号', icon: Users, group: '平台管理' },
    { path: '/organization', title: '部门与角色', icon: Building2, group: '平台管理' },
    { path: '/identity-audits', title: '身份管理审计', icon: ClipboardList, group: '平台管理', permission: 'audit:read' },
    { path: '/services', title: '服务状态', icon: Activity, group: '平台管理' },
    { path: '/approvals', title: '使用审批', icon: ClipboardList, group: '平台管理', permission: 'model:manage' },
    { path: '/model-publishing', title: '模型发布与预算', icon: Boxes, group: '平台管理', permission: 'model:manage' },
    { path: '/security', title: '账号与安全', icon: Settings2, group: '个人设置' },
];

export function Layout() {
    const { user, signOut } = useAuth();
    const { pathname } = useLocation();
    const navigate = useNavigate();
    const [leaving, setLeaving] = useState(false);
    const [error, setError] = useState<unknown>(null);
    const [collapsed, setCollapsed] = useState(false);
    const [mobileOpen, setMobileOpen] = useState(false);
    const [mobile, setMobile] = useState(() => window.matchMedia('(max-width: 900px)').matches);
    const [search, setSearch] = useState('');
    const [closedGroups, setClosedGroups] = useState<string[]>([]);
    const [tabs, setTabs] = useState<string[]>(pathname === '/' ? ['/'] : ['/', pathname]);
    const toggleRef = useRef<HTMLButtonElement>(null);
    const [tabMenu, setTabMenu] = useState<{ path: string; left: number; top: number } | null>(null);
    const items = navigation.filter(item => !item.permission || user?.permissions?.includes(item.permission));
    const current = navigation.find(item => item.path === pathname);
    const visibleItems = items.filter(item => item.title.includes(search.trim()));
    const groups = [...new Set(visibleItems.map(item => item.group))];
    const visibleTabs = tabs.filter(path => items.some(item => item.path === path));

    useEffect(() => {
        const media = window.matchMedia('(max-width: 900px)');
        function update() { setMobile(media.matches); setMobileOpen(false); }
        media.addEventListener('change', update);
        return () => media.removeEventListener('change', update);
    }, []);

    useEffect(() => {
        if (navigation.some(item => item.path === pathname)) {
            setTabs(previous => previous.includes(pathname) ? previous : [...previous, pathname]);
        }
        setMobileOpen(false);
        setTabMenu(null);
    }, [pathname]);

    function toggleMenu() {
        if (mobile) { setCollapsed(false); setMobileOpen(open => !open); }
        else setCollapsed(value => !value);
    }

    function closeMobileMenu() {
        setMobileOpen(false);
        toggleRef.current?.focus();
    }

    function closeTab(path: string) {
        const remaining = visibleTabs.filter(tab => tab !== path);
        setTabs(previous => previous.filter(tab => tab !== path));
        if (path === pathname) navigate(remaining.at(-1) ?? '/');
    }

    function openTabMenu(path: string, element: HTMLElement) {
        const bounds = element.getBoundingClientRect();
        setTabMenu({ path, left: Math.max(8, Math.min(bounds.left, window.innerWidth - 192)), top: bounds.bottom });
    }

    function closeTabs(action: 'current' | 'others' | 'all', path: string) {
        if (action === 'current' && path !== '/') closeTab(path);
        if (action === 'others') {
            setTabs(path === '/' ? ['/'] : ['/', path]);
            if (pathname !== path) navigate(path);
        }
        if (action === 'all') { setTabs(['/']); navigate('/'); }
        setTabMenu(null);
    }

    async function logout() {
        setLeaving(true); setError(null);
        try { await signOut(); } catch (failure) { setError(failure); } finally { setLeaving(false); }
    }

    return <div className={`app-shell${collapsed ? ' is-collapsed' : ''}${mobileOpen ? ' is-menu-open' : ''}`}>
        <a href="#main-content" className="skip-link">跳至页面内容</a>
        <header className="app-navbar">
            <Link to="/" className="app-brand-link" aria-label="BLM AI 中台工作台"><Brand /></Link>
            <button ref={toggleRef} type="button" className="app-icon-button app-menu-toggle" aria-label="展开或收起菜单" aria-expanded={mobile ? mobileOpen : !collapsed} aria-controls="app-sidebar" onClick={toggleMenu}><Menu size={18} aria-hidden="true" /></button>
            <nav className="app-breadcrumb" aria-label="当前位置"><Link to="/"><ArrowLeft size={14} aria-hidden="true" />返回</Link><span>/</span><span>{current?.group ?? '工作空间'}</span><span>/</span><span aria-current="page">{current?.title ?? '页面未找到'}</span></nav>
            <div className="app-navbar-right"><span className="app-timezone">上海时区(GMT+0800)</span>
                <Link to="/security" className="app-user" aria-label="查看账号与安全"><span className="app-avatar">{user?.display_name.slice(0, 1)}</span><span>{user?.display_name}</span></Link>
                <Button variant="ghost" busy={leaving} onClick={() => void logout()} className="app-logout"><LogOut size={15} aria-hidden="true" /><span>退出</span></Button>
            </div>
        </header>
        <button type="button" className="app-menu-backdrop" aria-label="关闭导航菜单" onClick={closeMobileMenu} hidden={!mobileOpen} />
        <aside id="app-sidebar" className="app-sidebar" aria-label="导航菜单" inert={mobile && !mobileOpen} onKeyDown={event => { if (event.key === 'Escape') closeMobileMenu(); }}>
            <div className="app-menu-search"><label htmlFor="menu-search" className="sr-only">搜索菜单</label><input id="menu-search" placeholder="搜索菜单" value={search} onChange={event => setSearch(event.target.value)} /><Search size={13} aria-hidden="true" /></div>
            <nav className="app-menu" aria-label="主导航">{groups.map(group => {
                const open = search.trim() !== '' || !closedGroups.includes(group);
                return <div key={group} className="app-menu-group"><button type="button" className="app-menu-group-title" aria-expanded={open} onClick={() => setClosedGroups(previous => previous.includes(group) ? previous.filter(value => value !== group) : [...previous, group])}><span>{group}</span><ChevronDown size={13} aria-hidden="true" className={open ? '' : 'is-closed'} /></button>
                    {(open || collapsed) && visibleItems.filter(item => item.group === group).map(item => <NavLink key={item.path} to={item.path} end title={collapsed ? item.title : undefined} className={({ isActive }) => `app-menu-item${isActive ? ' is-active' : ''}`} onClick={() => setMobileOpen(false)}><item.icon size={16} strokeWidth={1.6} aria-hidden="true" /><span>{item.title}</span></NavLink>)}
                </div>;
            })}{!visibleItems.length && <p className="app-menu-empty">没有匹配的菜单</p>}</nav>
            <button type="button" className="app-sidebar-collapse" onClick={toggleMenu} aria-label={collapsed ? '展开侧栏' : '收起侧栏'}>{collapsed ? <PanelLeftOpen size={16} aria-hidden="true" /> : <PanelLeftClose size={16} aria-hidden="true" />}<span>收起菜单</span></button>
        </aside>
        <div className="app-body"><nav className="app-tabbar" aria-label="已访问页面"><div className="app-tabs-scroll">{visibleTabs.map(path => {
            const item = navigation.find(entry => entry.path === path);
            return <span key={path} className={`app-tab${pathname === path ? ' is-active' : ''}`}
                onMouseEnter={event => openTabMenu(path, event.currentTarget)} onMouseLeave={() => setTabMenu(null)}
                onFocus={event => { if (!event.currentTarget.contains(event.relatedTarget)) openTabMenu(path, event.currentTarget); }}
                onBlur={event => { if (!event.currentTarget.contains(event.relatedTarget)) setTabMenu(null); }}
                onContextMenu={event => { event.preventDefault(); openTabMenu(path, event.currentTarget); }}
                onKeyDown={event => { if (event.key === 'Escape') { event.preventDefault(); setTabMenu(null); } }}>
                <Link to={path} title={item?.title} aria-current={pathname === path ? 'page' : undefined}>{item?.title}</Link>
                {path !== '/' && <button type="button" onClick={() => { closeTab(path); setTabMenu(null); }} aria-label={`关闭${item?.title}页签`}><X size={12} aria-hidden="true" /></button>}
                {tabMenu?.path === path && <span className="app-tab-actions-panel" style={{ left: tabMenu.left, top: tabMenu.top }}>
                    <button type="button" disabled={path === '/'} onClick={() => closeTabs('current', path)}><X size={15} aria-hidden="true" />关闭当前标签页</button>
                    <button type="button" disabled={!visibleTabs.some(tab => tab !== '/' && tab !== path)} onClick={() => closeTabs('others', path)}><ArrowLeftRight size={15} aria-hidden="true" />关闭其他标签页</button>
                    <button type="button" disabled={!visibleTabs.some(tab => tab !== '/')} onClick={() => closeTabs('all', path)}><PanelsTopLeft size={15} aria-hidden="true" />关闭全部标签页</button>
                </span>}
            </span>;
        })}</div></nav>
            <main id="main-content" tabIndex={-1} className="app-main"><ErrorNotice error={error} /><Outlet /></main>
        </div>
    </div>;
}

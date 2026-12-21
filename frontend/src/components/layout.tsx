import { Activity, ArrowLeft, ArrowLeftRight, Boxes, Building2, ChevronDown, ClipboardList, LayoutDashboard, LogOut, Menu, PanelLeftClose, PanelLeftOpen, PanelsTopLeft, Search, Settings2, Users, X, ShieldCheck, BookOpen, KeyRound } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { Link, NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom';

import { useAuth } from '../auth';
import { Brand } from './brand';
import { Button, ErrorNotice } from './ui';
import { systemRead } from '../lib/api';
import type { SystemMenu } from '../lib/api';
import type { ReactNode } from 'react';

const icons = { dashboard: LayoutDashboard, boxes: Boxes, users: Users, building: Building2, shield: ShieldCheck,
    menu: Menu, book: BookOpen, audit: ClipboardList, activity: Activity, settings: Settings2, key: KeyRound, clipboard: ClipboardList };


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
    const [menuData, setMenuData] = useState<SystemMenu[]>([]);
    const [menuError, setMenuError] = useState<unknown>(null);
    const [menuLoading, setMenuLoading] = useState(true);
    const [menuRevision, setMenuRevision] = useState(0);
    const [tabs, setTabs] = useState<string[]>(pathname === '/' ? ['/'] : ['/', pathname]);
    const toggleRef = useRef<HTMLButtonElement>(null);
    const [tabMenu, setTabMenu] = useState<{ path: string; left: number; top: number } | null>(null);
    const navigation = menuData.filter(item => item.kind === 2).map(item => ({
        ...item, title: item.name, group: menuData.find(parent => parent.id === item.parent_id)?.name ?? '工作空间',
        icon: icons[item.icon as keyof typeof icons] ?? Menu,
    }));
    const items = navigation;
    const current = items.find(item => item.path === pathname);
    const visibleTabs = tabs.filter(path => items.some(item => item.path === path));

    useEffect(() => {
        const controller = new AbortController(); setMenuLoading(true); setMenuError(null); setMenuData([]);
        systemRead<SystemMenu[]>('navigation', controller.signal)
            .then(data => { if (!controller.signal.aborted) setMenuData(data); })
            .catch(failure => { if (!controller.signal.aborted) setMenuError(failure); })
            .finally(() => { if (!controller.signal.aborted) setMenuLoading(false); });
        return () => controller.abort();
    }, [user?.id, menuRevision]);
    useEffect(() => {
        const changed = () => setMenuRevision(value => value + 1);
        window.addEventListener('blm:navigation-changed', changed);
        return () => window.removeEventListener('blm:navigation-changed', changed);
    }, []);

    function matches(item: SystemMenu): boolean {
        return item.name.includes(search.trim()) || menuData.some(child => child.parent_id === item.id && matches(child));
    }
    function renderMenu(parent = '0', depth = 0, showAll = false): ReactNode {
        return menuData.filter(item => item.parent_id === parent && (showAll || matches(item))).map(item => {
            const Icon = icons[item.icon as keyof typeof icons] ?? Menu;
            if (item.kind === 2) return <NavLink key={item.id} to={item.path} end title={item.name}
                className={({ isActive }) => `app-menu-item${isActive ? ' is-active' : ''}`}
                style={!collapsed ? { paddingLeft: 20 + depth * 18 } : undefined} onClick={() => setMobileOpen(false)}>
                <Icon size={16} strokeWidth={1.6} aria-hidden="true" /><span>{item.name}</span></NavLink>;
            const open = search.trim() !== '' || !closedGroups.includes(item.id);
            return <div key={item.id} className="app-menu-group"><button type="button" className="app-menu-group-title"
                title={item.name} aria-expanded={open} style={!collapsed ? { paddingLeft: 20 + depth * 18 } : undefined}
                onClick={() => setClosedGroups(previous => previous.includes(item.id) ? previous.filter(id => id !== item.id) : [...previous, item.id])}>
                <Icon size={16} strokeWidth={1.6} aria-hidden="true" /><span>{item.name}</span><ChevronDown size={13} aria-hidden="true" className={open ? '' : 'is-closed'} />
            </button>{(open || collapsed) && renderMenu(item.id, depth + 1, showAll || (!!search.trim() && item.name.includes(search.trim())))}</div>;
        });
    }

    useEffect(() => {
        const media = window.matchMedia('(max-width: 900px)');
        function update() { setMobile(media.matches); setMobileOpen(false); }
        media.addEventListener('change', update);
        return () => media.removeEventListener('change', update);
    }, []);

    useEffect(() => {
        if (items.some(item => item.path === pathname)) {
            setTabs(previous => previous.includes(pathname) ? previous : [...previous, pathname]);
        }
        setMobileOpen(false);
        setTabMenu(null);
    }, [pathname, menuData]);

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
            <nav className="app-menu" aria-label="主导航">{renderMenu()}
                {menuLoading && <p className="app-menu-empty">正在加载菜单…</p>}
                {menuError != null && <div className="p-3"><ErrorNotice error={menuError} /><Button variant="secondary" onClick={() => setMenuRevision(value => value + 1)}>重新加载</Button></div>}
                {!menuLoading && !menuError && !menuData.some(matches) && <p className="app-menu-empty">没有匹配的菜单</p>}
            </nav>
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
            <main id="main-content" tabIndex={-1} className="app-main"><ErrorNotice error={error} />{menuLoading ? <p role="status" className="p-4">正在加载工作空间…</p> : menuError ? <ErrorNotice error={menuError} /> : current ? <Outlet /> : <div className="ui-panel p-6"><p className="mb-3">当前角色未配置此页面菜单，或菜单已隐藏、停用。</p><Link to="/" className="ui-button ui-button--secondary">返回工作台</Link></div>}</main>
        </div>
    </div>;
}

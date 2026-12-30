import { computed, defineComponent, inject, onBeforeUnmount, onMounted, provide, ref, shallowRef, toRefs, watch } from 'vue';
import { House, ChartNoAxesCombined, Activity, ArrowLeft, ArrowLeftRight, Boxes, Building2, ChevronDown, ClipboardList, LayoutDashboard, LogOut, Menu, PanelLeftClose, PanelLeftOpen, PanelsTopLeft, Search, Settings2, Users, X, ShieldCheck, BookOpen, KeyRound, Plug } from '@lucide/vue';

import { RouterLink, RouterView, useRoute, useRouter } from 'vue-router';
import { useAuth } from '../auth';
import { activeMenuTitle } from '../app';
import { Brand } from './brand';
import { Button, ErrorNotice } from './ui';
import { systemRead } from '../lib/api';
import type { SystemMenu } from '../lib/api';
import type { VNodeChild } from 'vue';
const icons = { dashboard: LayoutDashboard, boxes: Boxes, users: Users, building: Building2, shield: ShieldCheck,
    menu: Menu, book: BookOpen, audit: ClipboardList, activity: Activity, chart: ChartNoAxesCombined, settings: Settings2, key: KeyRound, clipboard: ClipboardList, plug: Plug };

export const Layout = defineComponent(() => {
    const { user, signOut } = toRefs(useAuth());
    const route = useRoute();
    const pathname = computed(() => typeof route.meta.menuPath === 'string' ? route.meta.menuPath : route.path);
    const router = useRouter();
    const leaving = ref(false);
    const error = ref<unknown>(null);
    const collapsed = ref(false);
    const mobileOpen = ref(false);
    const media = window.matchMedia('(max-width: 900px)');
    const mobile = ref(media.matches);
    const search = ref('');
    const closedGroups = ref<string[]>([]);
    const menuData = ref<SystemMenu[]>([]);
    provide('navigation', menuData);
    const menuError = ref<unknown>(null);
    const menuLoading = ref(true);
    const menuRevision = ref(0);
    const homePath = computed(() => '/');
    const tabs = ref<string[]>(pathname.value === homePath.value ? [homePath.value] : [homePath.value, pathname.value]);
    const toggleRef = shallowRef<HTMLButtonElement | null>(null);
    const tabMenu = ref<{ path: string; left: number; top: number } | null>(null);
    const navigation = computed(() => menuData.value.filter(item => item.kind === 2).map(item => ({
        ...item, title: item.name, group: menuData.value.find(parent => parent.id === item.parent_id)?.name ?? '工作台',
        icon: item.path==='/'?House:(icons[item.icon as keyof typeof icons] ?? Menu),
    })));
    const items = computed(() => navigation.value);
    const current = computed(() => items.value.find(item => item.path === pathname.value));
    const menuTitle = inject(activeMenuTitle);
    if (menuTitle) {
        watch(current, item => { menuTitle.value = item && { path: item.path, name: item.title }; }, { immediate: true });
        onBeforeUnmount(() => { menuTitle.value = undefined; });
    }
    const visibleTabs = computed(() => tabs.value.filter(path => items.value.some(item => item.path === path)));
    watch(() => [user.value?.id, menuRevision.value], (_value, _previous, onCleanup) => {
        const controller = new AbortController();
        menuLoading.value = true;
        menuError.value = null;
        menuData.value = [];
        systemRead<SystemMenu[]>('navigation', controller.signal)
            .then(data => {
                if (!controller.signal.aborted) {
                    closedGroups.value = data.filter(item => item.kind !== 2).map(item => item.id);
                    menuData.value = data.map(item => {
                        if (item.path === '/') return { ...item, name: '工作台' };
                        if (item.path === '/model-catalog' && item.name === '内部模型') return { ...item, name: '逻辑模型' };
                        if (item.path === '/approvals' && item.name === '使用审批') return { ...item, name: '模型审批' };
                        return item;
                    }).filter(item => item.kind !== 2 || !router.resolve(item.path).matched.some(record => record.redirect));
                }
            })
            .catch(failure => { if (!controller.signal.aborted) menuError.value = failure; })
            .finally(() => { if (!controller.signal.aborted) menuLoading.value = false; });
        onCleanup(() => controller.abort());
    }, { immediate: true, flush: 'post' });
    const changed = () => { menuRevision.value += 1; };
    const updateMedia = () => { mobile.value = media.matches; mobileOpen.value = false; };
    onMounted(() => {
        window.addEventListener('blm:navigation-changed', changed);
        media.addEventListener('change', updateMedia);
    });
    onBeforeUnmount(() => {
        window.removeEventListener('blm:navigation-changed', changed);
        media.removeEventListener('change', updateMedia);
    });
    function matches(item: SystemMenu): boolean {
        return item.name.includes(search.value.trim()) || menuData.value.some(child => child.parent_id === item.id && matches(child));
    }
    function renderMenu(parent = '0', depth = 0, showAll = false): VNodeChild {
        return menuData.value.filter(item => item.parent_id === parent && item.path !== '/chat' && (showAll || matches(item))).map(item => {
            const Icon = item.path==='/'?House:(icons[item.icon as keyof typeof icons] ?? Menu);
            if (item.kind === 2) return <RouterLink key={item.id} to={item.path}  title={item.name}
                class={`app-menu-item${pathname.value === item.path ? ' is-active' : ''}`}
                style={!collapsed.value ? { paddingLeft: `${20 + depth * 18}px` } : undefined} onClick={() => mobileOpen.value = false}>
                <Icon size={16} strokeWidth={1.6} aria-hidden="true" /><span>{item.name}</span></RouterLink>;
            const open = search.value.trim() !== '' || !closedGroups.value.includes(item.id);
            return <div key={item.id} class="app-menu-group"><button type="button" class="app-menu-group-title"
                title={item.name} aria-expanded={!collapsed.value && open} style={!collapsed.value ? { paddingLeft: `${20 + depth * 18}px` } : undefined}
                onClick={() => { if (collapsed.value) { collapsed.value = false; closedGroups.value = closedGroups.value.filter(id => id !== item.id); } else closedGroups.value = closedGroups.value.includes(item.id) ? closedGroups.value.filter(id => id !== item.id) : [...closedGroups.value, item.id]; }}>
                <Icon size={16} strokeWidth={1.6} aria-hidden="true" /><span>{item.name}</span><ChevronDown size={13} aria-hidden="true" class={open ? '' : 'is-closed'} />
            </button>{(open || collapsed.value) && renderMenu(item.id, depth + 1, showAll || (!!search.value.trim() && item.name.includes(search.value.trim())))}</div>;
        });
    }
    watch(() => [pathname.value, menuData.value], (_value, _previous) => {
        const activeGroups: string[] = [];
        let parentId = current.value?.parent_id;
        while (parentId && parentId !== '0') {
            activeGroups.push(parentId);
            parentId = menuData.value.find(item => item.id === parentId)?.parent_id;
        }
        closedGroups.value = closedGroups.value.filter(id => !activeGroups.includes(id));
        if (items.value.some(item => item.path === pathname.value)) {
            tabs.value = tabs.value.includes(pathname.value) ? tabs.value : [...tabs.value, pathname.value];
        }
        mobileOpen.value = false;
        tabMenu.value = null;
    }, { immediate: true, flush: 'post' });
    function toggleMenu() {
        if (mobile.value) { collapsed.value = false; mobileOpen.value = !mobileOpen.value; }
        else collapsed.value = !collapsed.value;
    }
    function closeMobileMenu() {
        mobileOpen.value = false;
        toggleRef.value?.focus();
    }
    function closeTab(path: string) {
        const remaining = visibleTabs.value.filter(tab => tab !== path);
        tabs.value = tabs.value.filter(tab => tab !== path);
        if (path === pathname.value) void router.push(remaining.at(-1) ?? homePath.value);
    }
    function openTabMenu(path: string, element: HTMLElement) {
        const bounds = element.getBoundingClientRect();
        tabMenu.value = { path, left: Math.max(8, Math.min(bounds.left, window.innerWidth - 192)), top: bounds.bottom };
    }
    function closeTabs(action: 'current' | 'others' | 'all', path: string) {
        if (action === 'current' && path !== homePath.value) closeTab(path);
        if (action === 'others') {
            tabs.value = path === homePath.value ? [homePath.value] : [homePath.value, path];
            if (pathname.value !== path) void router.push(path);
        }
        if (action === 'all') { tabs.value = [homePath.value]; void router.push(homePath.value); }
        tabMenu.value = null;
    }
    async function logout() {
        leaving.value = true; error.value = null;
        try { await signOut.value(); } catch (failure) { error.value = failure; } finally { leaving.value = false; }
    }
    return () => {
        return <div class={`app-shell${collapsed.value ? ' is-collapsed' : ''}${mobileOpen.value ? ' is-menu-open' : ''}`}>
        <a href="#main-content" class="skip-link">跳至页面内容</a>
        <header class="app-navbar">
            <RouterLink to={homePath.value} class="app-brand-link" aria-label="BLM AI 中台首页"><Brand /></RouterLink>
            <button ref={toggleRef} type="button" class="app-icon-button app-menu-toggle" aria-label="展开或收起菜单" aria-expanded={mobile.value ? mobileOpen.value : !collapsed.value} aria-controls="app-sidebar" onClick={toggleMenu}><Menu size={18} aria-hidden="true" /></button>
            <nav class="app-breadcrumb" aria-label="当前位置"><RouterLink to={homePath.value}><ArrowLeft size={14} aria-hidden="true" />返回</RouterLink>{pathname.value !== '/'&&<><span>/</span><span>{pathname.value === '/security' ? '个人资料' : current.value?.group ?? '工作台'}</span></>}<span>/</span><span aria-current="page">{pathname.value === '/security' ? '个人资料' : current.value?.title ?? '页面未找到'}</span></nav>
            <div class="app-navbar-right">
                <details class="relative"><summary class="app-user cursor-pointer" aria-label="打开个人资料菜单"><span class="app-avatar">{user.value?.display_name.slice(0, 1)}</span><span>{user.value?.display_name}</span><ChevronDown size={13} aria-hidden="true" /></summary>
                    <div class="absolute right-0 top-full z-50 mt-2 min-w-40 rounded border border-line bg-white p-2 shadow-lg">
                        <RouterLink to="/security" class="block rounded px-3 py-2 text-sm hover:bg-canvas" onClick={event => { const menu = (event.currentTarget as HTMLElement).closest('details'); if (menu) menu.open = false; }}>个人资料</RouterLink>
                    </div>
                </details>
                <Button variant="ghost" busy={leaving.value} onClick={() => void logout()} class="app-logout"><LogOut size={15} aria-hidden="true" /><span>退出</span></Button>
            </div>
        </header>
        <button type="button" class="app-menu-backdrop" aria-label="关闭导航菜单" onClick={closeMobileMenu} hidden={!mobileOpen.value} />
        <aside id="app-sidebar" class="app-sidebar" aria-label="导航菜单" inert={mobile.value && !mobileOpen.value} onKeydown={event => { if (event.key === 'Escape') closeMobileMenu(); }}>
            <div class="app-menu-search"><label for="menu-search" class="sr-only">搜索菜单</label><input id="menu-search" placeholder="搜索菜单" value={search.value} onInput={event => search.value = (event.target as HTMLInputElement).value} /><Search size={13} aria-hidden="true" /></div>
            <nav class="app-menu" aria-label="主导航">{renderMenu()}
                {menuLoading.value && <p class="app-menu-empty">正在加载菜单…</p>}
                {menuError.value != null && <div class="p-3"><ErrorNotice error={menuError.value} /><Button variant="secondary" onClick={() => menuRevision.value = menuRevision.value + 1}>重新加载</Button></div>}
                {!menuLoading.value && !menuError.value && !menuData.value.filter(item=>item.parent_id==='0'&&item.path!=='/chat').some(matches) && <p class="app-menu-empty">没有匹配的菜单</p>}
            </nav>
            <button type="button" class="app-sidebar-collapse" onClick={toggleMenu} aria-label={collapsed.value ? '展开侧栏' : '收起侧栏'}>{collapsed.value ? <PanelLeftOpen size={16} aria-hidden="true" /> : <PanelLeftClose size={16} aria-hidden="true" />}<span>收起菜单</span></button>
        </aside>
        <div class="app-body"><nav class="app-tabbar" aria-label="已访问页面"><div class="app-tabs-scroll">{visibleTabs.value.map(path => {
            const item = navigation.value.find(entry => entry.path === path);
            const TabIcon = item?.icon ?? Menu;
            return <span key={path} class={`app-tab${pathname.value === path ? ' is-active' : ''}`}
                onMouseenter={event => openTabMenu(path, (event.currentTarget as HTMLSpanElement))} onMouseleave={() => tabMenu.value = null}
                onFocusin={event => { if (!(event.currentTarget as HTMLSpanElement).contains((event.relatedTarget as Node | null))) openTabMenu(path, (event.currentTarget as HTMLSpanElement)); }}
                onFocusout={event => { if (!(event.currentTarget as HTMLSpanElement).contains((event.relatedTarget as Node | null))) tabMenu.value = null; }}
                onContextmenu={event => { event.preventDefault(); openTabMenu(path, (event.currentTarget as HTMLSpanElement)); }}
                onKeydown={event => { if (event.key === 'Escape') { event.preventDefault(); tabMenu.value = null; } }}>
                <RouterLink to={path} title={item?.title} aria-current={pathname.value === path ? 'page' : undefined}><TabIcon class="app-tab-icon" size={14} strokeWidth={1.6} aria-hidden="true" /><span class="app-tab-title">{item?.title}</span></RouterLink>
                {path !== homePath.value && <button type="button" onClick={() => { closeTab(path); tabMenu.value = null; }} aria-label={`关闭${item?.title}页签`}><X size={12} aria-hidden="true" /></button>}
                {tabMenu.value?.path === path && <span class="app-tab-actions-panel" style={{ left: `${tabMenu.value.left}px`, top: `${tabMenu.value.top}px` }}>
                    <button type="button" disabled={path === homePath.value} onClick={() => closeTabs('current', path)}><X size={15} aria-hidden="true" />关闭当前标签页</button>
                    <button type="button" disabled={!visibleTabs.value.some(tab => tab !== homePath.value && tab !== path)} onClick={() => closeTabs('others', path)}><ArrowLeftRight size={15} aria-hidden="true" />关闭其他标签页</button>
                    <button type="button" disabled={!visibleTabs.value.some(tab => tab !== homePath.value)} onClick={() => closeTabs('all', path)}><PanelsTopLeft size={15} aria-hidden="true" />关闭全部标签页</button>
                </span>}
            </span>;
        })}</div></nav>
            <main id="main-content" tabindex={-1} class={['app-main', pathname.value === '/chat' && 'app-main--chat']}><ErrorNotice error={error.value} />{menuLoading.value ? <p role="status" class="p-4">正在加载导航…</p> : menuError.value ? <ErrorNotice error={menuError.value} /> : current.value || pathname.value === '/security' ? <RouterView key={pathname.value} /> : <div class="ui-panel p-6"><p class="mb-3">当前角色未配置此页面菜单，或菜单已隐藏、停用。</p><RouterLink to={homePath.value} class="ui-button ui-button--secondary">返回首页</RouterLink></div>}</main>
        </div>
    </div>;
    };
}, { name: 'Layout', inheritAttrs: false });

import { RouterLink, createRouter, createWebHistory } from 'vue-router';
import { SessionGate } from './app';
import { Layout } from './components/layout';
import { ServiceStatus } from './components/service-status';
import { PageHeader, Panel } from './components/ui';
import { AccountsPage } from './pages/accounts';
import { ApiKeysPage } from './pages/api-keys';
import { ApplicationKeysPage } from './pages/application-keys';
import { EmployeeKeysPage } from './pages/employee-keys';
import { ChatPage } from './pages/chat';
import { CostTrendsPage } from './pages/cost-trends';
import { BudgetSettingsPage } from './pages/budget-settings';
import { IdentityAuditsPage } from './pages/identity-audits';
import { LoginPage } from './pages/login';
import { ApprovalsPage } from './pages/model-applications';
import { ModelCatalogPage } from './pages/model-catalog';
import { ModelPublishingPage } from './pages/model-publishing';
import { ModelUsagePage } from './pages/model-usage';
import { ModelsPage } from './pages/models';
import { McpPage } from './pages/mcp';
import { OrganizationPage } from './pages/organization';
import { OverviewPage } from './pages/overview';
import { SecurityPage } from './pages/security';
import { PermissionsPage, GovernedResourcesPage } from './pages/permissions';
import { SkillsPage } from './pages/skills';
import { AgentsPage } from './pages/agents';
import { DictionariesPage, MenusPage, RolesPage } from './pages/system';

export const router = createRouter({
    history: createWebHistory(),
    routes: [
        { path: '/login', component: LoginPage },
        { path: '/', component: SessionGate, children: [
            { path: '', component: Layout, children: [
                { path: '', component: OverviewPage },
                { path: 'chat', component: ChatPage },
                { path:'permissions',component:PermissionsPage },
                { path:'connections',component:GovernedResourcesPage,props:{connections:true} },
                { path:'client-applications',component:GovernedResourcesPage },
                { path:'client-applications/:appId(\\d+)/keys',component:ApplicationKeysPage,meta:{menuPath:'/client-applications'} },
                { path: 'skills', component: SkillsPage },
                { path: 'agents', component: AgentsPage },
                { path: 'agents/tasks', component: AgentsPage, props: { section: 'tasks' } },
                { path: 'agents/releases', component: AgentsPage, props: { section: 'release' } },
                { path: 'skills/releases', component: SkillsPage, props: { section: 'release' } },
                { path: 'skills/audits', component: SkillsPage, props: { section: 'audits' } },
                { path: 'skills/manage', redirect: '/skills' },
                { path: 'chat/:conversationId(\\d+)', component: ChatPage, meta: { menuPath: '/chat' } },
                { path: 'models', component: ModelsPage },
                { path: 'api-keys', component: ApiKeysPage },
                { path: 'employee-keys', component: EmployeeKeysPage },
                { path: 'usage', component: ModelUsagePage },
                { path: 'team-usage', component: ModelUsagePage, props: { team: true } },
                { path: 'invocation-settings', component: CostTrendsPage },
                { path: 'budget-settings', component: BudgetSettingsPage },
                { path: 'model-catalog', component: ModelCatalogPage },
                { path: 'applications', redirect: { path: '/model-catalog', query: { view: 'access' } } },
                { path: 'approvals', component: ApprovalsPage },
                { path: 'model-publishing', component: ModelPublishingPage },
                { path: 'tools', redirect: '/mcp/tools' },
                { path: 'mcp', redirect: '/mcp/tools' },
                { path: 'mcp/tools', component: McpPage, props: { section: 'tools' } },
                { path: 'mcp/servers', component: McpPage, props: { section: 'servers' } },
                { path: 'mcp/audits', component: McpPage, props: { section: 'audits' } },
                { path: 'mcp/calls', component: McpPage, props: { section: 'calls' } },
                { path: 'roles', component: RolesPage },
                { path: 'menus', component: MenusPage },
                { path: 'dictionaries', component: DictionariesPage },
                { path: 'accounts', component: AccountsPage },
                { path: 'organization', component: OrganizationPage },
                { path: 'identity-audits', component: IdentityAuditsPage },
                { path: 'security', component: SecurityPage },
                { path: 'services', component: () => <><PageHeader eyebrow="SERVICE HEALTH" title="服务监控" /><ServiceStatus expanded /></> },
                { path: ':pathMatch(.*)*', component: () => <Panel class="p-10 text-center"><p class="mb-3 font-mono text-sm text-muted">404</p><h1 class="text-xl font-semibold">这个页面暂时不可用</h1><RouterLink to="/" class="mt-5 inline-block text-sm text-brand">返回工作台 →</RouterLink></Panel> },
            ] },
        ] },
    ],
});

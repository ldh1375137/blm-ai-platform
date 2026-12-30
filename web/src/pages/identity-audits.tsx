import { AccessPagination, PAGE_SIZE } from '../components/model-access';
import { computed, defineComponent, ref, toRefs, watch } from 'vue';

import { useAuth } from '../auth';
import { ErrorNotice, FilterActions, PageHeader, Panel } from '../components/ui';
import { api } from '../lib/api';
import type { IdentityAudit } from '../lib/api';
const actions: Record<string, string> = {
    'auth:password:initialize': '初始化本地密码', 'auth:password:change': '修改本地密码',
    'user:create': '创建员工', 'user:update': '修改员工资料或状态', 'user:roles': '分配角色与部门范围',
    'feishu:provision': '飞书员工首次加入', 'feishu:login': '飞书登录与资料同步',
    'feishu:directory:sync': '飞书组织架构同步',
    'user:password:reset': '重置本地密码', 'department:create': '创建部门', 'department:update': '修改部门',
    'system:resource:save': '保存操作资源', 'system:resource:delete': '删除操作资源',
    'system:role:save': '保存角色与授权', 'system:menu:save': '保存菜单配置',
    'system:dictionary:save': '保存字典类型', 'system:dictionary:item:save': '保存字典项',
};

export const IdentityAuditsPage = defineComponent(() => {
    const { user } = toRefs(useAuth());
    const allowed = computed(() => user.value?.permissions?.includes('audit:read') ?? false);
    const page = ref(1), total = ref(0);
    const filters = ref<Record<string, string>>({});
    const items = ref<IdentityAudit[]>([]);
    const loading = ref(false);
    const error = ref<unknown>(null);
    watch(() => [page.value, allowed.value, filters.value], (_value, _previous, onCleanup) => {
        if (!allowed.value) return;
        const controller = new AbortController();
        loading.value = true;
        error.value = null;
        items.value = [];
        api.identityAudits(page.value, controller.signal, filters.value).then(result => {
            if (!controller.signal.aborted) { items.value = result.items; total.value = result.total; }
        }).catch(failure => { if (!controller.signal.aborted) error.value = failure; })
            .finally(() => { if (!controller.signal.aborted) loading.value = false; });
        onCleanup(() => controller.abort());
    }, { immediate: true, flush: 'post' });
    return () => {
        if (!allowed.value) return <Panel class="p-8 text-center"><h1 class="text-lg font-semibold">当前账号没有身份审计查看权限</h1></Panel>;
        return <>
        <PageHeader eyebrow="IDENTITY AUDIT" title="操作审计" />
        <ErrorNotice error={error.value} />
        <Panel><form class="system-filter-bar" onSubmit={event => {
            event.preventDefault(); const form = new FormData(event.currentTarget as HTMLFormElement);
            page.value = 1; filters.value = { action: String(form.get('action')), request_id: String(form.get('request_id')).trim() };
        }} onReset={() => { page.value = 1; filters.value = {}; }}>
            <label>操作<select class="ui-select" name="action"><option value="">全部</option>{Object.entries(actions).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>
            <label>请求标识<input class="ui-input" name="request_id" maxlength={100} /></label>
            <FilterActions disabled={loading.value} />
        </form><div class="table-scroll"><table class="ui-table min-w-[800px]"><caption class="sr-only">身份管理操作记录</caption><thead><tr>{['序号', '时间', '操作', '操作人', '操作对象', '请求标识'].map(title => <th key={title} scope="col" class={title === '序号' ? 'table-index' : undefined}>{title}</th>)}</tr></thead><tbody>{items.value.map((item, index) => <tr key={item.id}><td class="table-index">{(page.value - 1) * PAGE_SIZE + index + 1}</td><td class="whitespace-nowrap">{new Date(item.created_at).toLocaleString('zh-CN')}</td><td>{actions[item.action] ?? '身份管理操作'}</td><td>{item.actor_name}</td><td>{item.target_name || '历史对象名称不可用'}</td><td class="font-mono text-xs text-muted">{item.request_id || '—'}</td></tr>)}</tbody></table></div>
            {!items.value.length && <p role="status" class="p-10 text-center text-sm text-muted">{loading.value ? '正在读取审计…' : error.value ? '审计读取失败' : '当前页暂无记录'}</p>}
            <AccessPagination page={page.value} total={total.value} loading={loading.value || !!error.value} onPage={v=>page.value=v}/>
        </Panel>
    </>;
    };
}, { name: 'IdentityAuditsPage', inheritAttrs: false });

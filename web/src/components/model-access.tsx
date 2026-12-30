import { defineComponent } from 'vue';
import { Badge, Button } from './ui';
import type { ModelRoute } from '../lib/api';
export const accessStatusNames: Record<string, string> = {
    pending: '待审批', approved: '审批通过', rejected: '已驳回', cancelled: '已撤回',
    active: '授权有效', revoked: '已撤销', expired: '已过期', suspended: '已暂停',
};

export const AccessStatus = defineComponent((props: { status: string }) => {

    return () => {
        return <Badge tone={props.status === 'approved' || props.status === 'active' ? 'success' : props.status === 'pending' || props.status === 'suspended' ? 'warning' : 'neutral'}>{accessStatusNames[props.status] ?? props.status}</Badge>;
    };
}, { name: 'AccessStatus', inheritAttrs: false, props: ['status'] });
export function shanghaiTime(value: string) {
    return new Date(value).toLocaleString('zh-CN', { timeZone: 'Asia/Shanghai', hour12: false });
}
export function inputDate(value: string) {
    return new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit' }).format(new Date(value));
}
export function endOfDay(value: string) { return `${value}T23:59:59+08:00`; }

export const RouteDetails = defineComponent((props: { route: ModelRoute }) => {

    return () => {
        return <dl class="space-y-2 rounded border border-line bg-surface p-3 text-sm leading-6">
        <div><dt class="inline text-muted">发布版本：</dt><dd class="inline">v{props.route.version}</dd></div>
        <div><dt class="inline text-muted">路由ID：</dt><dd class="inline break-all font-mono">{props.route.id}</dd></div>
        <div><dt class="inline text-muted">数据发送方：</dt><dd class="inline">{props.route.provider} / {props.route.model}</dd></div>
        <div><dt class="inline text-muted">发送地址：</dt><dd class="inline break-all">{props.route.destination}</dd></div>
        <div><dt class="inline text-muted">数据范围：</dt><dd class="inline whitespace-pre-wrap">{props.route.data_policy}</dd></div>
        <div><dt class="inline text-muted">降级范围：</dt><dd class="inline">{props.route.fallback}</dd></div>
    </dl>;
    };
}, { name: 'RouteDetails', inheritAttrs: false, props: ['route'] });

export const AccessPagination = defineComponent((props: { page: number; total: number; loading: boolean; onPage: (page: number) => void }) => {

    return () => {
        return <div class="table-pagination"><span>共 {props.total} 条 · 第 {props.page} 页 · 20 条/页</span><div class="flex gap-2">
        <Button type="button" variant="secondary" disabled={props.loading || props.page <= 1} onClick={() => props.onPage(props.page - 1)}>上一页</Button>
        <Button type="button" variant="secondary" disabled={props.loading || props.page * 20 >= props.total} onClick={() => props.onPage(props.page + 1)}>下一页</Button>
    </div></div>;
    };
}, { name: 'AccessPagination', inheritAttrs: false, props: ['page', 'total', 'loading', 'onPage'] });

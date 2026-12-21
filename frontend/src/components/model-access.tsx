import { Badge, Button } from './ui';
import type { ModelRoute } from '../lib/api';

export const accessStatusNames: Record<string, string> = {
    pending: '待审批', approved: '审批通过', rejected: '已驳回', cancelled: '已撤回',
    active: '授权有效', revoked: '已撤销', expired: '已过期', suspended: '已暂停',
};

export function AccessStatus({ status }: { status: string }) {
    return <Badge tone={status === 'approved' || status === 'active' ? 'success' : status === 'pending' || status === 'suspended' ? 'warning' : 'neutral'}>{accessStatusNames[status] ?? status}</Badge>;
}

export function shanghaiTime(value: string) {
    return new Date(value).toLocaleString('zh-CN', { timeZone: 'Asia/Shanghai', hour12: false });
}

export function inputDate(value: string) {
    return new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit' }).format(new Date(value));
}

export function endOfDay(value: string) { return `${value}T23:59:59+08:00`; }

export function RouteDetails({ route }: { route: ModelRoute }) {
    return <dl className="space-y-2 rounded border border-line bg-surface p-3 text-xs leading-6">
        <div><dt className="inline text-muted">发布版本：</dt><dd className="inline">v{route.version}</dd></div>
        <div><dt className="inline text-muted">路由ID：</dt><dd className="inline break-all font-mono">{route.id}</dd></div>
        <div><dt className="inline text-muted">数据发送方：</dt><dd className="inline">{route.provider} / {route.model}</dd></div>
        <div><dt className="inline text-muted">发送地址：</dt><dd className="inline break-all">{route.destination}</dd></div>
        <div><dt className="inline text-muted">数据范围：</dt><dd className="inline whitespace-pre-wrap">{route.data_policy}</dd></div>
        <div><dt className="inline text-muted">降级范围：</dt><dd className="inline">{route.fallback}</dd></div>
    </dl>;
}

export function AccessPagination({ page, total, loading, onPage }: { page: number; total: number; loading: boolean; onPage: (page: number) => void }) {
    return <div className="table-pagination"><span>共 {total} 条 · 第 {page} 页 · 20 条/页</span><div className="flex gap-2">
        <Button variant="secondary" disabled={loading || page <= 1} onClick={() => onPage(page - 1)}>上一页</Button>
        <Button variant="secondary" disabled={loading || page * 20 >= total} onClick={() => onPage(page + 1)}>下一页</Button>
    </div></div>;
}

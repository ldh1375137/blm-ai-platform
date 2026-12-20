import { useEffect, useState } from 'react';

import { useAuth } from '../auth';
import { Button, ErrorNotice, PageHeader, Panel } from '../components/ui';
import { api } from '../lib/api';
import type { IdentityAudit } from '../lib/api';

const actions: Record<string, string> = {
    'user:create': '创建员工', 'user:update': '修改员工资料或状态', 'user:roles': '分配角色与部门范围',
    'user:password:reset': '重置本地密码', 'department:create': '创建部门', 'department:update': '修改部门',
};

export function IdentityAuditsPage() {
    const { user } = useAuth();
    const allowed = user?.permissions?.includes('audit:read') ?? false;
    const [page, setPage] = useState(1);
    const [revision, setRevision] = useState(0);
    const [items, setItems] = useState<IdentityAudit[]>([]);
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState<unknown>(null);
    useEffect(() => {
        if (!allowed) return;
        const controller = new AbortController();
        setLoading(true); setError(null); setItems([]);
        api.identityAudits(page, controller.signal).then(result => {
            if (!controller.signal.aborted) setItems(result);
        }).catch(failure => { if (!controller.signal.aborted) setError(failure); })
            .finally(() => { if (!controller.signal.aborted) setLoading(false); });
        return () => controller.abort();
    }, [page, revision, allowed]);
    if (!allowed) return <Panel className="p-8 text-center"><h1 className="text-lg font-semibold">当前账号没有身份审计查看权限</h1></Panel>;
    return <>
        <PageHeader eyebrow="IDENTITY AUDIT" title="身份管理审计" description="查询公司账号、部门与角色的成功变更记录，时间按本机时区显示。"
            action={<Button variant="secondary" busy={loading} onClick={() => setRevision(value => value + 1)}>刷新</Button>} />
        <ErrorNotice error={error} />
        <Panel className="mt-5"><div className="overflow-x-auto"><table className="w-full min-w-[740px] text-left text-sm"><caption className="sr-only">身份管理操作记录</caption><thead className="bg-surface text-xs text-muted"><tr>{['时间', '操作', '操作人', '对象ID', '请求标识'].map(title => <th key={title} scope="col" className="px-5 py-4 font-medium">{title}</th>)}</tr></thead><tbody>{items.map(item => <tr key={item.id} className="border-t border-line"><td className="px-5 py-4 text-xs">{new Date(item.created_at).toLocaleString('zh-CN')}</td><td className="px-5 py-4">{actions[item.action] ?? '身份管理操作'}</td><td className="px-5 py-4">{item.actor_name}</td><td className="px-5 py-4 font-mono text-xs">{item.target_id}</td><td className="px-5 py-4 font-mono text-[11px] text-muted">{item.request_id || '—'}</td></tr>)}</tbody></table></div>
            {!items.length && <p role="status" className="p-10 text-center text-sm text-muted">{loading ? '正在读取审计…' : error ? '审计读取失败' : '当前页暂无记录'}</p>}
            <div className="flex items-center justify-between border-t border-line p-5"><span className="text-xs text-muted">第 {page} 页</span><div className="flex gap-2"><Button variant="secondary" disabled={loading || page === 1} onClick={() => setPage(page - 1)}>上一页</Button><Button variant="secondary" disabled={loading || !!error || items.length < 20} onClick={() => setPage(page + 1)}>下一页</Button></div></div>
        </Panel>
    </>;
}

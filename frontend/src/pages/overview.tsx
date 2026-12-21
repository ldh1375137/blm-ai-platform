import { ArrowRight, ArrowUpRight, Boxes, Fingerprint, Plug, ShieldCheck, Users } from 'lucide-react';
import { Link } from 'react-router-dom';

import { useAuth } from '../auth';
import { ServiceStatus } from '../components/service-status';
import { Badge, PageHeader, Panel } from '../components/ui';

export function OverviewPage() {
    const { user } = useAuth();
    const date = new Date().toLocaleDateString('zh-CN', { month: 'long', day: 'numeric', weekday: 'long' });
    const entries = [
        { title: '模型资源', text: user?.admin ? '管理 DeepSeek、千问配置与模型调试。' : '查看模型能力与当前开放范围。', icon: Boxes, path: '/models', status: user?.admin ? '管理员入口' : '员工使用待开放' },
        { title: '工具与技能', text: '业务工具目录与技能管理，后续开放。', icon: Plug, path: '/tools', status: '待开放' },
        { title: user?.admin ? '员工账号' : '账号与安全', text: user?.admin ? '维护员工资料、部门归属与角色范围。' : '查看个人身份，管理登录密码。',
            icon: user?.admin ? Users : ShieldCheck, path: user?.admin ? '/accounts' : '/security', status: '可使用' },
    ];

    return <>
        <PageHeader eyebrow="WORKSPACE OVERVIEW" title="工作台" description="查看工作入口、当前身份及基础服务状态。"
            action={<span className="text-xs text-muted">{date}</span>} />
        <section className="workspace-welcome">
            <div><h2>欢迎回来，{user?.display_name}</h2><p>选择下方入口，管理团队账号与 AI 资源。</p></div>
            <Link to="/security" className="ui-button ui-button--secondary">查看我的账号<ArrowUpRight size={14} aria-hidden="true" /></Link>
        </section>
        <div className="mb-3 grid gap-3 md:grid-cols-3">
            {entries.map(entry => <Link key={entry.path} to={entry.path} className="workspace-entry">
                <div className="mb-4 flex items-center justify-between"><entry.icon size={20} strokeWidth={1.6} className="text-brand" aria-hidden="true" />
                    <Badge tone={entry.status === '可使用' ? 'success' : 'neutral'}>{entry.status}</Badge></div>
                <div className="flex items-center justify-between"><h2>{entry.title}</h2><ArrowRight size={14} className="text-muted" aria-hidden="true" /></div>
                <p>{entry.text}</p>
            </Link>)}
        </div>
        <div className="grid items-start gap-3 xl:grid-cols-[1.65fr_1fr]">
            <ServiceStatus />
            <Panel className="p-4"><div className="mb-4 flex items-center justify-between"><h2 className="text-sm font-medium">我的工作身份</h2><Fingerprint size={18} className="text-brand" aria-hidden="true" /></div>
                <div className="flex items-center gap-3"><span className="app-avatar">{user?.display_name.slice(0, 1)}</span>
                    <div><p className="text-sm">{user?.display_name}</p><p className="mt-1 text-xs text-muted">{user?.username}</p></div></div>
                <dl className="mt-4 space-y-3 border-t border-line pt-4 text-sm"><div className="flex justify-between"><dt className="text-muted">账号类型</dt><dd>{user?.admin ? '账号管理员' : '团队成员'}</dd></div>
                    <div className="flex justify-between"><dt className="text-muted">登录方式</dt><dd>本地账号</dd></div></dl>
                <Link to="/security" className="mt-4 flex items-center justify-between border-t border-line pt-4 text-sm text-brand">管理账号与密码<ArrowUpRight size={14} aria-hidden="true" /></Link>
            </Panel>
        </div>
    </>;
}

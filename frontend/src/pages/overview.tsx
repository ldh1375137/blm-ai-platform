import { ArrowRight, ArrowUpRight, Boxes, Check, Fingerprint, KeyRound, Plug, ShieldCheck, Users } from 'lucide-react';
import { Link } from 'react-router-dom';

import { useAuth } from '../auth';
import { Orbit } from '../components/brand';
import { ServiceStatus } from '../components/service-status';
import { Badge, PageHeader, Panel } from '../components/ui';

export function OverviewPage() {
    const { user } = useAuth();
    const date = new Date().toLocaleDateString('zh-CN', { month: 'long', day: 'numeric', weekday: 'long' });
    const entries = [
        { title: '模型资源', text: user?.admin ? 'DeepSeek 模型目录与接入调试。' : '团队的模型能力，统一发现与使用。', icon: Boxes, path: '/models', status: user?.admin ? '管理员入口' : '员工使用待开放' },
        { title: '工具与技能', text: '把业务连接，变成可复用的能力。', icon: Plug, path: '/tools', status: '待开放' },
        { title: user?.admin ? '员工账号' : '账号与安全', text: user?.admin ? '为团队创建专属的工作空间账号。' : '查看个人身份，管理登录密码。',
            icon: user?.admin ? Users : ShieldCheck, path: user?.admin ? '/accounts' : '/security', status: '可使用' },
    ];

    return <>
        <PageHeader eyebrow="WORKSPACE OVERVIEW" title={`欢迎回来，${user?.display_name}`} description="从这里开始，连接你的团队与 AI 能力。"
            action={<span className="pb-1 text-xs text-muted">{date}</span>} />
        <section className="relative mb-7 overflow-hidden rounded-xl bg-[#183b32] px-6 py-8 text-white sm:px-8 sm:py-9">
            <div className="relative z-10 max-w-lg"><span className="mb-5 inline-flex items-center gap-2 rounded-full border border-white/15 bg-white/5 px-3 py-1.5 text-[11px] text-[#d3e8d4]"><span className="h-1.5 w-1.5 rounded-full bg-lime" />你的团队，从这里连接</span>
                <h2 className="text-[26px] leading-snug font-medium tracking-tight sm:text-[32px]">为日常工作，<br className="sm:hidden" />打开新的可能。</h2>
                <p className="mt-4 max-w-sm text-sm leading-7 text-white/60">一个属于团队的 AI 工作空间。<br />从统一身份起步，逐步连接模型、工具与业务。</p>
                <Link to="/security" className="mt-6 inline-flex items-center gap-2 rounded-lg bg-lime px-4 py-2.5 text-xs font-semibold text-[#183b32] transition hover:bg-white">查看我的账号<ArrowUpRight size={15} aria-hidden="true" /></Link>
            </div>
            <Orbit className="pointer-events-none absolute -top-26 -right-12 hidden w-[410px] text-white/80 md:block xl:right-5" />
            <span className="absolute right-6 bottom-5 font-mono text-[10px] tracking-[.16em] text-white/60">BLM / CONNECTED WORKSPACE</span>
        </section>
        <div className="mb-8 grid gap-4 md:grid-cols-3">
            {entries.map(entry => <Link key={entry.path} to={entry.path} className="group rounded-xl border border-line bg-white p-5 transition hover:border-brand/30 hover:shadow-sm">
                <div className="mb-5 flex items-center justify-between"><span className="flex h-10 w-10 items-center justify-center rounded-lg bg-surface text-ink"><entry.icon size={20} strokeWidth={1.6} aria-hidden="true" /></span>
                    <Badge tone={entry.status === '可使用' ? 'success' : 'neutral'}>{entry.status}</Badge></div>
                <div className="flex items-center justify-between"><h2 className="text-sm font-semibold">{entry.title}</h2><ArrowRight size={15} className="text-muted transition-transform group-hover:translate-x-1" aria-hidden="true" /></div>
                <p className="mt-2 text-xs leading-6 text-muted">{entry.text}</p>
            </Link>)}
        </div>
        <div className="grid items-start gap-6 xl:grid-cols-[1.65fr_1fr]">
            <ServiceStatus />
            <div className="space-y-5">
                <Panel className="p-6"><div className="mb-5 flex items-center justify-between"><h2 className="text-sm font-semibold">我的工作身份</h2><Fingerprint size={18} className="text-brand" aria-hidden="true" /></div>
                    <div className="flex items-center gap-3"><span className="flex h-11 w-11 items-center justify-center rounded-full bg-brand-soft text-lg font-medium text-brand">{user?.display_name.slice(0, 1)}</span>
                        <div><p className="text-sm font-medium">{user?.display_name}</p><p className="mt-1 font-mono text-xs text-muted">{user?.username}</p></div></div>
                    <dl className="mt-5 space-y-3 border-t border-line pt-4 text-xs"><div className="flex justify-between"><dt className="text-muted">账号类型</dt><dd>{user?.admin ? '账号管理员' : '团队成员'}</dd></div>
                        <div className="flex justify-between"><dt className="text-muted">登录方式</dt><dd>本地账号</dd></div></dl>
                    <Link to="/security" className="mt-5 flex items-center justify-between border-t border-line pt-4 text-xs font-medium text-brand">管理账号与密码<ArrowUpRight size={14} aria-hidden="true" /></Link>
                </Panel>
                <div className="rounded-xl border border-dashed border-line p-5"><h2 className="mb-4 text-xs font-semibold">工作空间，逐步就绪</h2>
                    <ol className="space-y-4 text-xs"><li className="flex items-center gap-3"><span className="flex h-6 w-6 items-center justify-center rounded-full bg-brand-soft text-brand"><Check size={13} aria-hidden="true" /></span><span>使用员工账号登录</span><Badge tone="success">已完成</Badge></li>
                        <li className="flex items-center gap-3 text-muted"><span className="flex h-6 w-6 items-center justify-center rounded-full border border-line">2</span>接入模型资源<span className="ml-auto text-[11px]">待开放</span></li>
                        <li className="flex items-center gap-3 text-muted"><span className="flex h-6 w-6 items-center justify-center rounded-full border border-line"><KeyRound size={12} aria-hidden="true" /></span>申请资源与访问凭据<span className="ml-auto text-[11px]">待开放</span></li></ol>
                </div>
            </div>
        </div>
    </>;
}

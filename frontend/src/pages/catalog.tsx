import { ArrowLeft, ArrowRight, Boxes, Check, Layers3, Plug, ShieldCheck, Workflow } from 'lucide-react';
import { Link } from 'react-router-dom';

import { Badge, PageHeader, Panel } from '../components/ui';

export function CatalogPage({ kind }: { kind: 'models' | 'tools' }) {
    const models = kind === 'models';
    const Icon = models ? Boxes : Plug;
    const details = models ? [
        { icon: Layers3, title: '统一模型目录', text: '按资源发现模型，查看适用场景与可用能力。' },
        { icon: ShieldCheck, title: '受控使用', text: '申请使用资格，按批准范围访问模型资源。' },
        { icon: Workflow, title: '清晰的用量', text: '查看 Token 消耗与月度金额预算。' },
    ] : [
        { icon: Plug, title: '连接业务工具', text: '通过 MCP 目录发现团队可用的工具。' },
        { icon: Layers3, title: '复用工作技能', text: '将有效的工作方式沉淀为可管理的技能。' },
        { icon: ShieldCheck, title: '按权限执行', text: '以当前员工身份校验工具访问范围。' },
    ];

    return <>
        <PageHeader eyebrow={models ? 'MODEL RESOURCES' : 'TOOLS & SKILLS'} title={models ? '模型资源' : '工具与技能'}
            description={models ? '为不同工作，发现合适的模型能力。' : '连接业务上下文，让 AI 更懂你的工作。'} action={<Badge>待开放</Badge>} />
        <Panel className="overflow-hidden"><div className="relative px-6 py-16 text-center sm:py-20">
            <div className="empty-orbit mx-auto mb-8 flex h-24 w-24 items-center justify-center rounded-3xl border border-brand/15 bg-brand-soft text-brand"><Icon size={36} strokeWidth={1.2} aria-hidden="true" /></div>
            <p className="mb-3 text-[11px] tracking-[.18em] text-brand">{models ? 'THE NEXT CONNECTION' : 'EXTEND YOUR WORKSPACE'}</p>
            <h2 className="text-2xl font-semibold tracking-tight">{models ? '下一站，连接模型能力' : '让工具与经验，成为团队能力'}</h2>
            <p className="mx-auto mt-4 max-w-md text-sm leading-7 text-muted">{models ? '模型资源接入尚未开放。完成接入后，你将在这里查看模型目录、申请使用资格，并管理自己的访问凭据。' : '工具目录与技能管理尚未开放。完成接入后，你将在这里发现、了解并使用团队授权的工具与技能。'}</p>
            <Link to="/" className="mt-7 inline-flex items-center gap-2 rounded-lg border border-line bg-white px-4 py-2.5 text-xs font-medium hover:bg-surface"><ArrowLeft size={14} aria-hidden="true" />返回工作台</Link>
        </div>
            <div className="grid border-t border-line bg-surface/50 md:grid-cols-3">{details.map(item => <div key={item.title} className="border-b border-line p-6 last:border-0 md:border-r md:border-b-0"><item.icon size={20} strokeWidth={1.5} className="mb-4 text-muted" aria-hidden="true" /><h3 className="text-sm font-medium">{item.title}</h3><p className="mt-2 text-xs leading-6 text-muted">{item.text}</p></div>)}</div>
        </Panel>
        <div className="mt-6 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-line bg-white p-5 text-xs"><span className="flex items-center gap-2 text-muted"><Check size={15} className="text-brand" aria-hidden="true" />当前可使用员工账号与个人密码管理</span><Link to="/security" className="flex items-center gap-2 font-medium text-brand">管理我的账号<ArrowRight size={14} aria-hidden="true" /></Link></div>
    </>;
}

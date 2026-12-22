import { computed, defineComponent } from 'vue';
import { ArrowLeft, ArrowRight, Boxes, Check, Layers3, Plug, ShieldCheck, Workflow } from '@lucide/vue';
import { RouterLink } from 'vue-router';
import { Badge, PageHeader, Panel } from '../components/ui';

export const CatalogPage = defineComponent((props: { kind: 'models' | 'tools' }) => {
    const models = computed(() => props.kind === 'models');
    const Icon = computed(() => models.value ? Boxes : Plug);
    const details = computed(() => models.value ? [
        { icon: Layers3, title: '统一模型目录', text: '按资源发现模型，查看适用场景与可用能力。' },
        { icon: ShieldCheck, title: '受控使用', text: '申请使用资格，按批准范围访问模型资源。' },
        { icon: Workflow, title: '清晰的用量', text: '查看 Token 消耗与月度金额预算。' },
    ] : [
        { icon: Plug, title: '连接业务工具', text: '通过 MCP 目录发现团队可用的工具。' },
        { icon: Layers3, title: '复用工作技能', text: '将有效的工作方式沉淀为可管理的技能。' },
        { icon: ShieldCheck, title: '按权限执行', text: '以当前员工身份校验工具访问范围。' },
    ]);
    return () => {
        return <>
        <PageHeader eyebrow={models.value ? 'MODEL RESOURCES' : 'TOOLS & SKILLS'} title={models.value ? '模型资源' : '工具与技能'}
            description={models.value ? '为不同工作，发现合适的模型能力。' : '连接业务上下文，让 AI 更懂你的工作。'} action={<Badge>待开放</Badge>} />
        <Panel class="overflow-hidden"><div class="empty-state">
            <Icon.value size={32} strokeWidth={1.5} aria-hidden="true" />
            <h2>{models.value ? '模型使用入口待开放' : '工具与技能暂未开放'}</h2>
            <p>{models.value ? '员工模型目录、使用申请与访问凭据管理将在后续接入。' : '工具目录与技能管理将在后续接入，届时可查看团队授权的工具与技能。'}</p>
            <RouterLink to="/" class="ui-button ui-button--secondary mt-4"><ArrowLeft size={14} aria-hidden="true" />返回工作台</RouterLink>
        </div>
            <div class="grid border-t border-line bg-surface/50 md:grid-cols-3">{details.value.map(item => <div key={item.title} class="border-b border-line p-4 last:border-0 md:border-r md:border-b-0"><item.icon size={20} strokeWidth={1.5} class="mb-4 text-muted" aria-hidden="true" /><h3 class="text-sm font-medium">{item.title}</h3><p class="mt-2 text-xs leading-6 text-muted">{item.text}</p></div>)}</div>
        </Panel>
        <div class="mt-4 flex flex-wrap items-center justify-between gap-3 rounded border border-line bg-white p-5 text-xs"><span class="flex items-center gap-2 text-muted"><Check size={15} class="text-brand" aria-hidden="true" />当前可查看员工身份、部门与角色信息</span><RouterLink to="/security" class="flex items-center gap-2 font-medium text-brand">查看个人资料<ArrowRight size={14} aria-hidden="true" /></RouterLink></div>
    </>;
    };
}, { name: 'CatalogPage', inheritAttrs: false, props: ['kind'] });

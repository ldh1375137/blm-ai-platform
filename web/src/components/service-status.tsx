import { defineComponent, onBeforeUnmount, onMounted, ref, shallowRef } from 'vue';
import { ArrowUpRight, Server, RefreshCw, Cpu, MemoryStick, HardDrive } from '@lucide/vue';

import { RouterLink } from 'vue-router';
import { systemRead, type Health } from '../lib/api';
import { Badge, Button, Panel } from './ui';
const services = [
    { key: 'auth', title: '身份认证', name: 'auth-service', detail: '本地与飞书身份及会话', port: 9001 },
    { key: 'platform', title: '平台网关', name: 'platform-gateway', detail: '平台资源与模型调用入口', port: 9000 },
    { key: 'mcp', title: 'MCP 网关', name: 'mcp-gateway', detail: '工具授权、调用调度与审计', port: 9002 },
    { key: 'business', title: '业务 MCP 服务', name: 'business-mcp', detail: 'OMS、WMS、AMS 只读业务查询', port: 9004 },
];
interface Capacity { total: number; available: number; percent: number }
interface HostMetrics {
    os: string;
    logical_cpus: number | null;
    cpu_percent: number;
    uptime_seconds: number;
    memory: Capacity;
    disk: Capacity;
}

function capacityText(item: Capacity) {
    const gib = (bytes: number) => (bytes / 2 ** 30).toFixed(1);
    return `可用 ${gib(item.available)} GiB / 共 ${gib(item.total)} GiB`;
}

function resourceCards(host: HostMetrics) {
    const hours = Math.floor(host.uptime_seconds / 3600);
    const cards = [
        { title: 'CPU 使用率', icon: Cpu, percent: host.cpu_percent,
            detail: [host.os, host.logical_cpus && `${host.logical_cpus} 个逻辑核心`].filter(Boolean).join(' · ') },
        { title: '内存使用率', icon: MemoryStick, percent: host.memory.percent, detail: capacityText(host.memory) },
        { title: '系统盘使用率', icon: HardDrive, percent: host.disk.percent, detail: capacityText(host.disk) },
    ];
    return <>
        <div class="grid gap-3 md:grid-cols-3">{cards.map(({ title, icon: Icon, percent, detail }) =>
            <div key={title} class="rounded border border-line p-4">
                <div class="flex items-center gap-2 text-sm"><Icon size={17} class="text-brand" />{title}
                    <strong class="ml-auto text-xl tabular-nums">{percent.toFixed(1)}%</strong></div>
                <div class="my-3 h-1.5 overflow-hidden rounded-full bg-surface" aria-hidden="true">
                    <div class="h-full rounded-full" style={{ width: percent + '%', backgroundColor:
                        percent >= 90 ? '#f53f3f' : percent >= 75 ? '#ff7d00' : '#165dff' }} />
                </div>
                <p class="text-xs text-muted">{detail}</p>
            </div>)}</div>
        <p class="mt-3 text-xs text-muted">服务器已运行 {Math.floor(hours / 24)} 天 {hours % 24} 小时 {Math.floor(host.uptime_seconds / 60) % 60} 分钟</p>
    </>;
}

interface ServiceState {
    key: string;
    alive: boolean;
    ready: boolean;
    checks?: Health['checks'];
}
async function probe(path: string, signal: AbortSignal): Promise<Health | null> {
    try {
        const response = await fetch(path, {
            cache: 'no-store', credentials: 'same-origin', signal: AbortSignal.any([signal, AbortSignal.timeout(5000)]),
        });
        if (!response.ok && response.status !== 503) return null;
        const body: Health = await response.json();
        return ['ok', 'ready', 'not_ready'].includes(body.status) ? body : null;
    } catch {
        return null;
    }
}

export const ServiceStatus = defineComponent((props: { expanded?: boolean; showDetails?: boolean }) => {
    const metrics = shallowRef<HostMetrics | null>(null);
    let timer: number | undefined;
    const states = ref<ServiceState[]>([]);
    const loading = ref(true);
    const checkedAt = ref('');
    const activeRequest = shallowRef<AbortController | null>(null);
    const refresh = async () => {
        activeRequest.value?.abort();
        const controller = new AbortController();
        activeRequest.value = controller;
        loading.value = true;
        const host = props.expanded
            ? systemRead<HostMetrics>('host-metrics', AbortSignal.any([controller.signal, AbortSignal.timeout(5000)])).catch(() => null)
            : null;
        const results = await Promise.all(services.map(async service => {
            const [health, readiness] = await Promise.all([
                probe(`/services/${service.key}/healthz`, controller.signal),
                probe(`/services/${service.key}/readyz`, controller.signal),
            ]);
            return {
                key: service.key,
                alive: health?.service === service.name && health.status === 'ok',
                ready: readiness?.service === service.name && readiness.status === 'ready',
                checks: readiness?.service === service.name ? readiness.checks : undefined,
            };
        }));
        const sample = await host;
        if (controller.signal.aborted) return;
        metrics.value = sample;
        states.value = results;
        checkedAt.value = new Intl.DateTimeFormat('zh-CN', {
            dateStyle: 'long', timeStyle: 'medium', hour12: false,
        }).format(new Date());
        loading.value = false;
    };
    onMounted(() => {
        void refresh();
        timer = window.setInterval(() => {
            if (!document.hidden && !loading.value) void refresh();
        }, props.expanded ? 15000 : 60000);
    });
    onBeforeUnmount(() => {
        window.clearInterval(timer);
        activeRequest.value?.abort();
    });
    const checkLabels: Record<string, string> = { mysql: '数据库', redis: '会话缓存', schema: '数据版本' };
    const checkValues: Record<string, string> = {
        ok: '正常', not_configured: '未配置', unavailable: '不可用', version_mismatch: '版本待更新',
    };
    return () => {
        const initial = !checkedAt.value;
        return <>
        {props.expanded && <Panel class="mb-3 p-4">
            <div class="mb-4 flex flex-wrap items-center justify-between gap-3">
                <div><h2 class="text-sm font-semibold">部署服务器</h2>
                    <p class="mt-1 text-xs text-muted">认证服务所在节点 · 每 15 秒自动刷新</p></div>
                <Button variant="secondary" disabled={loading.value} onClick={() => void refresh()}>
                    <RefreshCw size={14} class={loading.value ? 'animate-spin' : ''} />刷新</Button>
            </div>
            {metrics.value ? resourceCards(metrics.value) :
                <p class="text-sm text-muted">{initial ? '正在采集服务器指标…' : '服务器指标暂不可用，请检查监控权限或稍后刷新。'}</p>}
        </Panel>}
        <Panel>
        <div class="flex flex-wrap items-center justify-between gap-3 border-b border-line px-4 py-3 sm:px-4">
            <div><h2 class="text-sm font-semibold">基础服务</h2><p class="mt-1 text-xs text-muted">{checkedAt.value ? `最近检查 ${checkedAt.value}` : '正在读取服务状态'}</p></div>
            <div class="flex items-center gap-2">{!(props.expanded ?? false) && props.showDetails !== false && <RouterLink to="/services" class="rounded-md p-2 text-muted hover:bg-surface" aria-label="查看完整服务状态"><ArrowUpRight size={16} aria-hidden="true" /></RouterLink>}</div>
        </div>
        <div aria-live="polite" aria-busy={loading.value}>
            {services.map(service => {
                const state = states.value.find(item => item.key === service.key);
                const title = initial ? '检查中' : state?.ready ? '已就绪' : state?.alive ? '未就绪' : '无法连接';
                return <div key={service.key} class="border-b border-line px-4 py-3 last:border-0 sm:px-4">
                    <div class="flex flex-wrap items-center gap-4">
                        <span class="flex h-10 w-10 shrink-0 items-center justify-center rounded border border-line bg-surface"><Server size={18} class="text-muted" aria-hidden="true" /></span>
                        <div class="min-w-0 flex-1"><h3 class="text-sm font-medium">{service.title}<span class="ml-2 hidden font-mono text-xs font-normal text-muted sm:inline">{service.name} · {service.port}</span></h3>
                            <p class="mt-1 text-xs text-muted">{service.detail}</p></div>
                        <Badge tone={initial ? 'neutral' : state?.ready ? 'success' : state?.alive ? 'warning' : 'danger'}><span class={`h-1.5 w-1.5 rounded-full ${initial ? 'bg-muted' : state?.ready ? 'bg-brand' : 'bg-amber-500'}`} />{title}</Badge>
                    </div>
                    {(props.expanded ?? false) && <div class="mt-4 grid grid-cols-2 gap-2 sm:ml-14 sm:grid-cols-4">
                        <div class="rounded bg-surface px-3 py-2.5"><p class="text-xs text-muted">存活状态</p><p class="mt-1 text-sm font-medium">{initial ? '检查中' : state?.alive ? '在线' : '无法确认'}</p></div>
                        {Object.entries(checkLabels).map(([key, label]) => <div key={key} class="rounded bg-surface px-3 py-2.5">
                            <p class="text-xs text-muted">{label}</p><p class="mt-1 text-sm font-medium">{service.key === 'business' ? '不适用' : initial ? '检查中' : checkValues[state?.checks?.[key] ?? ''] ?? '无法确认'}</p>
                        </div>)}
                    </div>}
                </div>;
            })}
        </div>
    </Panel></>;
    };
}, { name: 'ServiceStatus', inheritAttrs: false, props: ['expanded', 'showDetails'] });

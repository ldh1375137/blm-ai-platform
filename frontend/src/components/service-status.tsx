import { defineComponent, onBeforeUnmount, onMounted, ref, shallowRef } from 'vue';
import { Activity, ArrowUpRight, RefreshCw, Server } from '@lucide/vue';

import { RouterLink } from 'vue-router';
import type { Health } from '../lib/api';
import { Badge, Button, Panel } from './ui';
const services = [
    { key: 'auth', title: '身份认证', name: 'auth-service', detail: '本地与飞书身份及会话', port: 9001 },
    { key: 'platform', title: '平台网关', name: 'platform-gateway', detail: '平台资源与模型调用入口', port: 9000 },
    { key: 'mcp', title: '工具网关', name: 'mcp-gateway', detail: '工具与技能的独立服务', port: 9002 },
];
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

export const ServiceStatus = defineComponent((props: { expanded?: boolean }) => {
    const states = ref<ServiceState[]>([]);
    const loading = ref(true);
    const checkedAt = ref('');
    const activeRequest = shallowRef<AbortController | null>(null);
    const refresh = async () => {
        activeRequest.value?.abort();
        const controller = new AbortController();
        activeRequest.value = controller;
        loading.value = true;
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
        if (controller.signal.aborted) return;
        states.value = results;
        checkedAt.value = new Date().toLocaleTimeString('zh-CN', { hour12: false });
        loading.value = false;
    };
    onMounted(() => { void refresh(); });
    onBeforeUnmount(() => activeRequest.value?.abort());
    const checkLabels: Record<string, string> = { mysql: '数据库', redis: '会话缓存', schema: '数据版本' };
    const checkValues: Record<string, string> = {
        ok: '正常', not_configured: '未配置', unavailable: '不可用', version_mismatch: '版本待更新',
    };
    return () => {
        return <Panel>
        <div class="flex flex-wrap items-center justify-between gap-3 border-b border-line px-4 py-3 sm:px-4">
            <div><h2 class="text-sm font-semibold">基础服务</h2><p class="mt-1 text-xs text-muted">{checkedAt.value ? `最近检查 ${checkedAt.value}` : '正在读取服务状态'} · 手动刷新</p></div>
            <div class="flex items-center gap-2"><Button variant="ghost" busy={loading.value} onClick={() => void refresh()}>
                {!loading.value && <RefreshCw size={14} aria-hidden="true" />}刷新
            </Button>{!(props.expanded ?? false) && <RouterLink to="/services" class="rounded-md p-2 text-muted hover:bg-surface" aria-label="查看完整服务状态"><ArrowUpRight size={16} aria-hidden="true" /></RouterLink>}</div>
        </div>
        <div aria-live="polite" aria-busy={loading.value}>
            {services.map(service => {
                const state = states.value.find(item => item.key === service.key);
                const title = loading.value ? '检查中' : state?.ready ? '已就绪' : state?.alive ? '未就绪' : '无法连接';
                return <div key={service.key} class="border-b border-line px-4 py-3 last:border-0 sm:px-4">
                    <div class="flex flex-wrap items-center gap-4">
                        <span class="flex h-10 w-10 shrink-0 items-center justify-center rounded border border-line bg-surface"><Server size={18} class="text-muted" aria-hidden="true" /></span>
                        <div class="min-w-0 flex-1"><h3 class="text-sm font-medium">{service.title}<span class="ml-2 hidden font-mono text-[11px] font-normal text-muted sm:inline">{service.name}</span></h3>
                            <p class="mt-1 text-xs text-muted">{service.detail}</p></div>
                        <Badge tone={loading.value ? 'neutral' : state?.ready ? 'success' : 'warning'}><span class={`h-1.5 w-1.5 rounded-full ${loading.value ? 'bg-muted' : state?.ready ? 'bg-brand' : 'bg-amber-500'}`} />{title}</Badge>
                    </div>
                    {(props.expanded ?? false) && <div class="mt-4 grid grid-cols-2 gap-2 sm:ml-14 sm:grid-cols-4">
                        <div class="rounded bg-surface px-3 py-2.5"><p class="text-[11px] text-muted">存活状态</p><p class="mt-1 text-xs font-medium">{loading.value ? '检查中' : state?.alive ? '在线' : '无法确认'}</p></div>
                        {Object.entries(checkLabels.value).map(([key, label]) => <div key={key} class="rounded bg-surface px-3 py-2.5">
                            <p class="text-[11px] text-muted">{label}</p><p class="mt-1 text-xs font-medium">{loading.value ? '检查中' : checkValues[state?.checks?.[key] ?? ''] ?? '无法确认'}</p>
                        </div>)}
                    </div>}
                </div>;
            })}
        </div>
        <div class="flex gap-2 rounded-b border-t border-line bg-surface/50 px-4 py-3 text-[11px] leading-5 text-muted sm:px-4"><Activity size={13} class="mt-1 shrink-0" aria-hidden="true" />服务就绪仅表示基础存储可用，模型与工具能力以实际开放情况为准。</div>
    </Panel>;
    };
}, { name: 'ServiceStatus', inheritAttrs: false, props: ['expanded'] });

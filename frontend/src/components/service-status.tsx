import { Activity, ArrowUpRight, RefreshCw, Server } from 'lucide-react';
import { useCallback, useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';

import type { Health } from '../lib/api';
import { Badge, Button, Panel } from './ui';

const services = [
    { key: 'auth', title: '身份认证', name: 'auth-service', detail: '员工身份与本地登录', port: 9001 },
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

export function ServiceStatus({ expanded = false }: { expanded?: boolean }) {
    const [states, setStates] = useState<ServiceState[]>([]);
    const [loading, setLoading] = useState(true);
    const [checkedAt, setCheckedAt] = useState('');
    const activeRequest = useRef<AbortController | null>(null);

    const refresh = useCallback(async () => {
        activeRequest.current?.abort();
        const controller = new AbortController();
        activeRequest.current = controller;
        setLoading(true);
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
        setStates(results);
        setCheckedAt(new Date().toLocaleTimeString('zh-CN', { hour12: false }));
        setLoading(false);
    }, []);

    useEffect(() => {
        void refresh();
        return () => activeRequest.current?.abort();
    }, [refresh]);

    const checkLabels: Record<string, string> = { mysql: '数据库', redis: '会话缓存', schema: '数据版本' };
    const checkValues: Record<string, string> = {
        ok: '正常', not_configured: '未配置', unavailable: '不可用', version_mismatch: '版本待更新',
    };

    return <Panel>
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line px-5 py-5 sm:px-6">
            <div><h2 className="text-sm font-semibold">基础服务</h2><p className="mt-1 text-xs text-muted">{checkedAt ? `最近检查 ${checkedAt}` : '正在读取服务状态'} · 手动刷新</p></div>
            <div className="flex items-center gap-2"><Button variant="ghost" busy={loading} onClick={() => void refresh()} className="!min-h-8 !px-2 !py-1 text-xs">
                {!loading && <RefreshCw size={14} aria-hidden="true" />}刷新
            </Button>{!expanded && <Link to="/services" className="rounded-md p-2 text-muted hover:bg-surface" aria-label="查看完整服务状态"><ArrowUpRight size={16} aria-hidden="true" /></Link>}</div>
        </div>
        <div aria-live="polite" aria-busy={loading}>
            {services.map(service => {
                const state = states.find(item => item.key === service.key);
                const title = loading ? '检查中' : state?.ready ? '已就绪' : state?.alive ? '未就绪' : '无法连接';
                return <div key={service.key} className="border-b border-line px-5 py-5 last:border-0 sm:px-6">
                    <div className="flex flex-wrap items-center gap-4">
                        <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg border border-line bg-surface"><Server size={18} className="text-muted" aria-hidden="true" /></span>
                        <div className="min-w-0 flex-1"><h3 className="text-sm font-medium">{service.title}<span className="ml-2 hidden font-mono text-[11px] font-normal text-muted sm:inline">{service.name}</span></h3>
                            <p className="mt-1 text-xs text-muted">{service.detail}</p></div>
                        <Badge tone={loading ? 'neutral' : state?.ready ? 'success' : 'warning'}><span className={`h-1.5 w-1.5 rounded-full ${loading ? 'bg-muted' : state?.ready ? 'bg-brand' : 'bg-amber-500'}`} />{title}</Badge>
                    </div>
                    {expanded && <div className="mt-4 grid grid-cols-2 gap-2 sm:ml-14 sm:grid-cols-4">
                        <div className="rounded-lg bg-surface px-3 py-2.5"><p className="text-[11px] text-muted">存活状态</p><p className="mt-1 text-xs font-medium">{loading ? '检查中' : state?.alive ? '在线' : '无法确认'}</p></div>
                        {Object.entries(checkLabels).map(([key, label]) => <div key={key} className="rounded-lg bg-surface px-3 py-2.5">
                            <p className="text-[11px] text-muted">{label}</p><p className="mt-1 text-xs font-medium">{loading ? '检查中' : checkValues[state?.checks?.[key] ?? ''] ?? '无法确认'}</p>
                        </div>)}
                    </div>}
                </div>;
            })}
        </div>
        <div className="flex gap-2 rounded-b-xl border-t border-line bg-surface/50 px-5 py-3 text-[11px] leading-5 text-muted sm:px-6"><Activity size={13} className="mt-1 shrink-0" aria-hidden="true" />服务就绪仅表示基础存储可用，模型与工具能力以实际开放情况为准。</div>
    </Panel>;
}

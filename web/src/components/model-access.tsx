import { dictionaryLabel } from '../lib/dictionaries';
import { computed, defineComponent, ref, watch, type ComputedRef } from 'vue';
import { Badge, Button } from './ui';
import type { ModelRoute } from '../lib/api';

export const AccessStatus = defineComponent((props: { status: string }) => {

    return () => {
        return <Badge tone={props.status === 'approved' || props.status === 'active' ? 'success' : props.status === 'pending' || props.status === 'suspended' ? 'warning' : 'neutral'}>{dictionaryLabel(['pending', 'approved', 'rejected', 'cancelled'].includes(props.status) ? 'model_application' : 'model_grant', props.status)}</Badge>;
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

export const PAGE_SIZE = 10;

export function useLocalPagination<T>(rows: ComputedRef<T[]>) {
    const page = ref(1);
    const offset = computed(() => (page.value - 1) * PAGE_SIZE);
    const visible = computed(() => rows.value.slice(offset.value, offset.value + PAGE_SIZE));
    watch(() => rows.value.length, count => {
        page.value = Math.min(page.value, Math.max(1, Math.ceil(count / PAGE_SIZE)));
    });
    return { page, offset, visible };
}

export const AccessPagination = defineComponent((props: { page: number; total: number; loading: boolean; onPage: (page: number) => void }) => {
    const input = ref<HTMLInputElement>();
    function jump() {
        const field = input.value;
        if (!field || props.loading || !field.value || !field.reportValidity()) return;
        if (field.valueAsNumber !== props.page) props.onPage(field.valueAsNumber);
    }
    return () => {
        const last = Math.max(1, Math.ceil(props.total / PAGE_SIZE));
        return <div class="table-pagination">
            <span>共 {props.total} 条 · 第 {props.page}/{last} 页 · {PAGE_SIZE} 条/页</span>
            <div class="flex items-center gap-2">
                <Button type="button" variant="secondary" disabled={props.loading || props.page <= 1} onClick={() => props.onPage(props.page - 1)}>上一页</Button>
                <Button type="button" variant="secondary" disabled={props.loading || props.page >= last} onClick={() => props.onPage(props.page + 1)}>下一页</Button>
            </div>
            <div class="flex items-center gap-2">
                <input ref={input} key={props.page} aria-label="跳转页码" class="ui-input" style={{width:'72px'}} type="number"
                    min={1} max={last} step={1} value={props.page} disabled={props.loading || !props.total}
                    onKeydown={event=>{ if (event.key === 'Enter') { event.preventDefault(); event.stopPropagation(); jump(); } }}/>
                <Button type="button" variant="secondary" disabled={props.loading || !props.total} onClick={jump}>跳转</Button>
            </div>
        </div>;
    };
}, { name: 'AccessPagination', props: ['page', 'total', 'loading', 'onPage'] });

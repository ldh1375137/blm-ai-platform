import { AccessPagination, PAGE_SIZE, useLocalPagination } from './model-access';
import { notifySuccess } from './tips';
import { computed, defineComponent, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { api, type ModelCurrency, type UsageTrend } from '../lib/api';
import { Button, ErrorNotice, Panel, SelectValue } from './ui';
import { formatMoney } from '../lib/money';

type Point = UsageTrend['points'][number];
type Series = { label: string; color: string; value: (point: Point) => number };
const amount = (value: number) => value.toLocaleString('zh-CN', { maximumFractionDigits: 6 });

const LineChart = defineComponent((props: { title: string; unit: string; points: Point[]; series: Series[] }) => {
    const active = ref<number | null>(null);
    const canvas = ref<HTMLElement | null>(null);
    const width = ref(800);
    let observer: ResizeObserver | undefined;
    onMounted(() => {
        observer = new ResizeObserver(([entry]) => {
            if (entry) width.value = Math.max(420, Math.round(entry.contentRect.width));
        });
        if (canvas.value) observer.observe(canvas.value);
    });
    onBeforeUnmount(() => observer?.disconnect());
    watch(() => props.points, () => { active.value = null; });
    return () => {
        const money = props.unit === 'CNY' || props.unit === 'USD';
        const display = money ? formatMoney : amount;
        const maximum = Math.max(money ? 0.04 : 0, ...props.points.flatMap(point => props.series.map(series => series.value(point))));
        const magnitude = 10 ** Math.floor(Math.log10(maximum || 1));
        const ceiling = maximum ? Math.ceil(maximum / magnitude / 4) * magnitude * 4 : 4;
        const x = (index: number) => 90 + index * (width.value - 120) / Math.max(1, props.points.length - 1);
        const y = (value: number) => 200 - value / ceiling * 160;
        const point = active.value === null ? null : props.points[active.value];
        return <section class="usage-line-chart">
            <div class="usage-chart-heading"><h3>{props.title}</h3><span>单位：{props.unit}</span></div>
            <div class="usage-chart-legend">{props.series.map((series, index) => <span key={series.label}><i style={{ borderColor: series.color, borderTopStyle: index ? 'dashed' : 'solid' }} />{series.label}</span>)}</div>
            <div class="usage-chart-canvas" ref={canvas}><svg viewBox={`0 0 ${width.value} 240`} role="group" aria-label={`${props.title}，横轴日期，纵轴${props.unit}`}>
                {[0, 1, 2, 3, 4].map(tick => <g key={tick}><line x1="90" x2={width.value - 30} y1={200 - tick * 40} y2={200 - tick * 40} stroke="#E5E6EB" stroke-dasharray="3 4" /><text x="78" y={204 - tick * 40} text-anchor="end">{display(ceiling * tick / 4)}</text></g>)}
                {props.points.map((item, index) => (index === 0 || index === props.points.length - 1 || index % Math.ceil(props.points.length / 6) === 0) && <text key={item.date} x={x(index)} y="225" text-anchor="middle">{item.date.slice(5).replace('-', '/')}</text>)}
                {props.series.map((series, index) => <g key={series.label}><polyline points={props.points.map((item, i) => `${x(i)},${y(series.value(item))}`).join(' ')} fill="none" stroke={series.color} stroke-width="2.5" stroke-dasharray={index ? '6 4' : undefined} />{props.points.map((item, i) => <circle key={item.date} cx={x(i)} cy={y(series.value(item))} r={active.value === i ? 5 : 3} fill="white" stroke={series.color} stroke-width="2" />)}</g>)}
                {props.points.map((item, index) => <rect key={item.date} x={x(index) - 10} y="36" width="20" height="170" fill="transparent" tabindex="0" role="img" aria-label={`${item.date}，${props.series.map(series => `${series.label} ${display(series.value(item))} ${props.unit}`).join('，')}`} onMouseenter={() => active.value = index} onMouseleave={() => active.value = null} onFocus={() => active.value = index} onBlur={() => active.value = null} />)}
            </svg></div>
            <p class="usage-chart-readout" aria-live="polite">{point ? `${point.date}　${props.series.map(series => `${series.label} ${display(series.value(point))} ${props.unit}`).join('　')}` : '移入图表或使用 Tab 聚焦日期，查看当天数据'}</p>
        </section>;
    };
}, { props: ['title', 'unit', 'points', 'series'] });

export const UsageTrends = defineComponent((props: {
    scope: 'company' | 'department'; mode: 'usage' | 'cost'; days: 7 | 30; currency: ModelCurrency;
    revision: number; onChange: (days: 7 | 30, currency: ModelCurrency) => void;
}) => {
    const data = ref<UsageTrend | null>(null);
    const daily = useLocalPagination(computed(() => data.value?.points ?? []));
    watch(data, () => { daily.page.value = 1; });
    const loading = ref(false);
    const error = ref<unknown>(null);
    const retry = ref(0);
    watch(() => [props.scope, props.days, props.currency, props.revision, retry.value], (_value, _previous, onCleanup) => {
        const controller = new AbortController();
        const retrying = !!error.value;
        data.value = null; error.value = null; loading.value = true;
        Promise.all([api.usageTrend(props.scope, props.days, props.currency, controller.signal), api.budgetCurrency(controller.signal)])
            .then(([value, policy]) => {
                if (controller.signal.aborted) return;
                if (props.currency !== policy.currency) props.onChange(props.days, policy.currency);
                else {
                    data.value = value;
                    if (retrying) notifySuccess('趋势数据已刷新');
                }
            })
            .catch(failure => { if (!controller.signal.aborted) error.value = failure; })
            .finally(() => { if (!controller.signal.aborted) loading.value = false; });
        onCleanup(() => controller.abort());
    }, { immediate: true });
    return () => {
        const points = data.value?.points ?? [];
        const sum = (value: (point: Point) => number) => points.reduce((total, point) => total + value(point), 0);
        const calls = sum(point => point.calls);
        const cards = props.mode === 'usage' ? [
            ['调用次数', `${amount(calls)} 次`], ['输入 Token', amount(sum(point => point.input_tokens))],
            ['输出 Token', amount(sum(point => point.output_tokens))], ['估算成本', `${formatMoney(sum(point => Number(point.cost)))} ${props.currency}`],
        ] : [
            ['区间估算成本', `${formatMoney(sum(point => Number(point.cost)))} ${props.currency}`],
            ['日均估算成本', `${formatMoney(sum(point => Number(point.cost)) / props.days)} ${props.currency}`],
            ['未决预占', `${formatMoney(sum(point => Number(point.pending)))} ${props.currency}`],
            ['进行中 / 待核对', `${amount(sum(point => point.pending_calls))} 次`],
        ];
        return <Panel class="usage-trends mb-3">
            <div class="usage-trends-toolbar"><div><h2>{props.mode === 'usage' ? '员工调用趋势' : '成本趋势'}</h2><p>{props.scope === 'company' ? '全公司' : '明确管理部门'} · 含今天，今日数据持续更新</p></div><div class="usage-trends-controls">
                {([7, 30] as const).map(days => <Button key={days} type="button" variant={props.days === days ? 'primary' : 'secondary'} aria-pressed={props.days === days} onClick={() => props.onChange(days, props.currency)}>近 {days} 天</Button>)}
                <select class="ui-select" aria-label="统计币种" value={props.currency} onChange={event => props.onChange(props.days, (event.target as HTMLSelectElement).value as ModelCurrency)}><SelectValue /><option value={props.currency}>{props.currency} · 预算币种</option></select>

            </div></div>
            <ErrorNotice error={error.value} />
            {!!error.value && <Button type="button" variant="secondary" disabled={loading.value} onClick={() => retry.value++}>重试</Button>}
            {loading.value ? <p role="status" class="usage-trends-state">正在汇总近 {props.days} 天数据…</p> : data.value && <>
                <div class="usage-stat-grid">{cards.map(([label, value]) => <div key={label}><span>{label}</span><strong>{value}</strong></div>)}</div>
                {!calls && <p class="usage-empty" role="status">当前条件暂无调用记录</p>}
                <div class={props.mode === 'usage' ? 'usage-chart-grid' : ''}>
                    {props.mode === 'usage' ? <><LineChart title="每日调用次数" unit="次" points={points} series={[{ label: '调用次数（含待核对）', color: '#165DFF', value: point => point.calls }]} /><LineChart title="每日 Token 用量" unit="Token" points={points} series={[{ label: '输入 Token', color: '#165DFF', value: point => point.input_tokens }, { label: '输出 Token', color: '#722ED1', value: point => point.output_tokens }]} /></> : <LineChart title="每日与累计估算成本" unit={props.currency} points={points} series={[{ label: '每日估算成本', color: '#165DFF', value: point => Number(point.cost) }, { label: '区间累计成本', color: '#722ED1', value: point => Number(point.cumulative_cost) }]} />}
                </div>
                <p class="usage-trends-note">{points[0]?.date} 至 {points.at(-1)?.date} · 成本按调用时汇率折算，不含未决预占；Token 为已记录用量。{props.mode === 'cost' && '区间成本不等于月度预算消耗。'}</p>
                <details class="usage-daily-table"><summary>查看每日汇总数据</summary><div class="table-scroll"><table class="ui-table"><thead><tr>{['日期', '调用次数', '输入 Token', '输出 Token', `估算成本（${props.currency}）`, '未决预占'].map(label => <th key={label}>{label}</th>)}</tr></thead><tbody>{daily.visible.value.map(point => <tr key={point.date}><td>{point.date}</td><td>{point.calls}</td><td>{point.input_tokens}</td><td>{point.output_tokens}</td><td>{formatMoney(point.cost)}</td><td>{formatMoney(point.pending)} {props.currency}</td></tr>)}</tbody></table></div>
                    {points.length > PAGE_SIZE && <AccessPagination page={daily.page.value} total={points.length}
                        loading={false} onPage={value => daily.page.value = value}/>}
                </details>
            </>}
        </Panel>;
    };
}, { name: 'UsageTrends', props: ['scope', 'mode', 'days', 'currency', 'revision', 'onChange'] });

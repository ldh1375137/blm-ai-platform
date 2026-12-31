import { notifySuccess } from '../components/tips';
import { defineComponent, ref, toRefs, watch } from 'vue';

import { formatMoney } from '../lib/money';
import { useAuth } from '../auth';
import { api, type Paged, type ApplicationUsage, type ModelCurrency, type UsageAttempt } from '../lib/api';
import { UsageTrends } from '../components/usage-trends';
import { Badge, Button, ErrorNotice, Field, PageHeader, Panel, Modal } from '../components/ui';
import { PAGE_SIZE, AccessPagination, shanghaiTime } from '../components/model-access';

export const ModelUsagePage = defineComponent((props: { team?: boolean }) => {
    const { user } = toRefs(useAuth());
    const admin = ref(!!props.team && !!user.value?.admin);
    const days = ref<7 | 30>(7);
    const currency = ref<ModelCurrency>('CNY');
    const page = ref(1);
    const data = ref<Paged<UsageAttempt> | null>(null);
    const selected = ref<UsageAttempt | null>(null);
    const busy = ref(false);
    const loading = ref(false);
    const error = ref<unknown>(null);
    const revision = ref(0);
    watch(() => [admin.value, page.value, revision.value, days.value, currency.value], (_value, _previous, onCleanup) => {
        const controller = new AbortController();
        loading.value = true;
        error.value = null;
        data.value = null;
        api.modelUsage(props.team ? (user.value?.admin ? 'company' : 'department') : admin.value ? 'company' : 'self', page.value, controller.signal, props.team ? days.value : undefined, props.team ? currency.value : undefined).then((value => { if (!controller.signal.aborted) data.value = value; })).catch(failure => { if (!controller.signal.aborted) error.value = failure; }).finally(() => { if (!controller.signal.aborted) loading.value = false; });
        onCleanup(() => controller.abort());
    }, { immediate: true, flush: 'post' });
    const appPage=ref(1), appRows=ref<Paged<ApplicationUsage>|null>(null), appError=ref<unknown>(null);
    const appBreakdownOpen=ref(false), appLoading=ref(false);
    watch([appBreakdownOpen, appPage, days, currency, revision, admin], (_value, _previous, onCleanup)=>{
        if(!appBreakdownOpen.value||!admin.value)return;
        const controller=new AbortController();
        onCleanup(()=>controller.abort());
        appLoading.value=true;appError.value=null;appRows.value=null;
        void api.applicationUsage(appPage.value,days.value,currency.value,controller.signal)
            .then(result=>{if(!controller.signal.aborted)appRows.value=result;})
            .catch(failure=>{if(!controller.signal.aborted)appError.value=failure;})
            .finally(()=>{if(!controller.signal.aborted)appLoading.value=false;});
    });
    async function reconcile(event: SubmitEvent) {
        event.preventDefault(); if (!selected.value) return;
        const form = new FormData((event.currentTarget as HTMLFormElement)); busy.value = true; error.value = null;
        try { await api.reconcileUsage(selected.value.id, { version: selected.value.version, cost_amount: String(form.get('cost')), reason: String(form.get('reason')) }); notifySuccess('用量核对已保存'); selected.value = null; revision.value = revision.value + 1; }
        catch (failure) { error.value = failure; } finally { busy.value = false; }
    }
    return () => {
        return <>
        <PageHeader eyebrow="MODEL USAGE" title={props.team ? '员工用量' : '用量记录'} description="成本为估算值，待核对调用仍占用预算。" />
        {!props.team && user.value?.admin && <div class="mb-3 flex gap-2"><Button type="button" variant={admin.value ? 'secondary' : 'primary'} disabled={busy.value} onClick={() => { admin.value = false; page.value = 1; selected.value = null; }}>我的用量</Button><Button type="button" variant={admin.value ? 'primary' : 'secondary'} disabled={busy.value} onClick={() => { admin.value = true; page.value = 1; selected.value = null; }}>公司用量与核对</Button></div>}
        {props.team && <UsageTrends scope={user.value?.admin ? 'company' : 'department'} mode="usage" days={days.value} currency={currency.value} revision={revision.value} onChange={(value, unit) => { days.value = value; currency.value = unit; page.value = 1; appPage.value = 1; }} />}
        {props.team && <h2 class="mb-3 text-sm font-semibold">调用明细 · 近 {days.value} 天 · {currency.value}</h2>}
        {admin.value&&<div class="mb-3">
            <Button variant="secondary" type="button" aria-expanded={appBreakdownOpen.value} onClick={()=>appBreakdownOpen.value=!appBreakdownOpen.value}>按应用汇总</Button>
            {appBreakdownOpen.value&&<Panel class="mt-2 p-3">
                <p class="mb-2">近 {days.value} 天 · {currency.value}</p>
                <ErrorNotice error={appError.value}/>
                {appLoading.value?<p role="status">正在读取…</p>:appRows.value?.items.length?<div class="table-scroll"><table class="ui-table">
                    <thead><tr><th>应用编号</th><th>调用尝试</th><th>已结算</th><th>待核对预占</th></tr></thead>
                    <tbody>{appRows.value.items.map(row=><tr key={row.app_id}>
                        <td>{row.app_id}</td><td>{row.attempts}</td><td>{formatMoney(row.settled)}</td>
                        <td>{formatMoney(row.reserved)}（{row.pending_attempts} 笔）</td>
                    </tr>)}</tbody>
                </table></div>:!appError.value&&<p>当前范围暂无应用调用费用。</p>}
                <AccessPagination page={appPage.value} total={appRows.value?.total??0} loading={appLoading.value} onPage={value=>appPage.value=value}/>
            </Panel>}
        </div>}
        <ErrorNotice error={error.value} /><Panel><div class="table-scroll"><table class="ui-table min-w-[1100px]"><caption class="sr-only">模型调用用量</caption><thead><tr>{['序号', '调用编号', '员工名称', '模型名称', '输入 / 输出Token', '原始预占', '预算扣减', '厂商原币成本 / 汇率', '时间', '状态', '操作'].map(title => <th key={title}>{title}</th>)}</tr></thead><tbody>
            {data.value?.items.map((item, index) => <tr key={item.id}><td>{(page.value - 1) * PAGE_SIZE + index + 1}</td><td title={item.error_code}>{item.id}</td><td>{item.user_name || '员工名称不可用'}</td><td>{item.product_name || '模型名称不可用'}{item.usage_kind&&<small class="block text-muted">{{routing:'意图识别',agent:'Agent 任务',chat:'普通对话',skill:'Skill',knowledge:'知识库'}[item.usage_kind]}</small>}{item.routing && <span class="block text-xs text-muted" title={`路由v${item.routing.route_version}；关联调用${item.routing.root_attempt_id}；厂商请求${item.routing.provider_request_id || '未取得'}；切换原因${item.routing.fallback_reason || '主部署'}`}>{item.routing.actual_deployment.provider} / {item.routing.actual_deployment.model}{item.routing.fallback_reason ? ' · 已切备用' : ''}</span>}</td><td>{item.prompt_tokens} / {item.completion_tokens}</td><td>{formatMoney(item.reserved_amount)} {item.currency}</td><td>{item.status === 'pending_reconciliation' ? '待确认' : `${formatMoney(item.cost_amount)} ${item.currency}`}</td><td title={`原币精确金额：${item.source_cost_amount} ${item.source_currency}；换算乘数：${item.exchange?.multiplier ?? 1}`}><span>{item.status === 'pending_reconciliation' ? '待确认' : `${formatMoney(item.source_cost_amount)} ${item.source_currency}`}</span><span class="block text-xs text-muted">{item.exchange && item.source_currency !== item.currency ? `1 USD ≈ ${formatMoney(item.exchange.usd_cny)} CNY` : '同币种，无换算'}</span></td><td>{shanghaiTime(item.created_at)}</td><td><Badge tone={item.status === 'pending_reconciliation' ? 'warning' : 'success'}>{{ pending_reconciliation: '进行中 / 待核对', settled: '已结算', reconciled: '已核对' }[item.status]}</Badge></td><td>{user.value?.admin && (props.team || admin.value) && item.status === 'pending_reconciliation' && <Button type="button" variant="ghost" disabled={busy.value} onClick={() => selected.value = item}>核对</Button>}</td></tr>)}
            {!data.value?.items.length && <tr><td colspan={11} class="text-center">{loading.value ? '正在加载…' : error.value ? '读取失败，请重试' : '暂无调用记录'}</td></tr>}
        </tbody></table></div><AccessPagination page={page.value} total={data.value?.total ?? 0} loading={loading.value || busy.value} onPage={(value => { page.value = value; })} /></Panel>
        {selected.value && <Modal title="核对模型调用" busy={busy.value} error={error.value} onClose={() => selected.value = null}><form onSubmit={event => void reconcile(event)}><fieldset disabled={busy.value} class="space-y-4"><h2 class="text-sm font-semibold">核对调用 {selected.value.id}</h2><p class="text-sm">请依据厂商记录填写实际费用，超时也可能产生费用。</p><Field label={`确认厂商原币成本（${selected.value.source_currency}）`} name="cost" required pattern="[0-9]+(\.[0-9]{1,6})?" /><Field label="核对依据与原因" name="reason" maxlength={2000} /><label class="flex items-center gap-2 text-sm"><input type="checkbox" required />我已核对厂商记录并确认金额。</label><div class="flex gap-2"><Button type="submit" busy={busy.value}>确认并释放原预占</Button><Button type="button" variant="secondary" disabled={busy.value} onClick={() => selected.value = null}>取消</Button></div></fieldset></form></Modal>}
    </>;
    };
}, { name: 'ModelUsagePage', inheritAttrs: false, props: ['team'] });

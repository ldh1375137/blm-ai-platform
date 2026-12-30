import { dictionaryOptions } from '../lib/dictionaries';
import { computed, defineComponent, ref, shallowRef, toRefs, watch } from 'vue';


import { useAuth } from '../auth';
import { AccessPagination, AccessStatus, endOfDay, inputDate, RouteDetails, shanghaiTime } from '../components/model-access';
import { Button, DetailLink, ErrorNotice, Field, FilterActions, PageHeader, Panel, Modal, SelectValue } from '../components/ui';
import { formatMoney } from '../lib/money';
import { api, can } from '../lib/api';
import { requestKey as newRequestKey } from '../lib/request-key';
import type { ApplicationStatus, ModelApplication, ModelGrant, Paged } from '../lib/api';

export const ApplicationsPage = defineComponent(() => {
    const { user } = toRefs(useAuth());
    return () => {
        return <ApplicationRecords admin={false} grantsOnly={can(user.value,'model:subscription:review')} />;
    };
}, { name: 'ApplicationsPage', inheritAttrs: false });

export const ApprovalsPage = defineComponent(() => {

    return () => {
        return <ApplicationRecords admin />;
    };
}, { name: 'ApprovalsPage', inheritAttrs: false });

export const ApplicationRecords = defineComponent((props: { admin: boolean; grantsOnly?: boolean; embedded?: boolean }) => {
    const { user } = toRefs(useAuth());
    const allowed = computed(() => !props.admin || can(user.value,'model:subscription:review'));
    const tab = ref<'applications' | 'grants'>(props.grantsOnly ? 'grants' : 'applications');
    const page = ref(1);
    const status = ref<ApplicationStatus>('');
    const draftStatus = ref<ApplicationStatus>('');
    const modelCode = ref('');
    const draftModelCode = ref('');
    const applications = ref<Paged<ModelApplication> | null>(null);
    const grants = ref<Paged<ModelGrant> | null>(null);
    const selected = ref<ModelApplication | null>(null);
    const approvalTarget = shallowRef<ModelApplication | null>(null);
    const selectedGrant = ref<ModelGrant | null>(null);
    const cancelTarget = ref<ModelApplication | null>(null);
    const choice = ref<'approve' | 'reject'>('approve');
    const loading = ref(false);
    const pending = ref(false);
    const error = ref<unknown>(null);
    const success = ref('');
    const requestKey = shallowRef('');
    const active = shallowRef<AbortController | null>(null);
    const load = async () => {
        if (!allowed.value) return;
        active.value?.abort(); const controller = new AbortController(); active.value = controller;
        loading.value = true; error.value = null; applications.value = null; grants.value = null; selected.value = null; selectedGrant.value = null; cancelTarget.value = null; approvalTarget.value = null;
        try {
            if (tab.value === 'applications') { const result = await api.modelApplications(props.admin, page.value, status.value, controller.signal, modelCode.value); if (!controller.signal.aborted) applications.value = result; }
            else { const result = await api.modelGrants(props.admin, page.value, controller.signal); if (!controller.signal.aborted) grants.value = result; }
        } catch (failure) { if (!controller.signal.aborted) error.value = failure; }
        finally { if (!controller.signal.aborted) loading.value = false; }
    };
    watch(() => [props.admin, allowed.value, page.value, status.value, modelCode.value, tab.value], (_value, _previous, onCleanup) => {
        void load();
        onCleanup(() => active.value?.abort());
    }, { immediate: true, flush: 'post' });
    function search(statusValue: ApplicationStatus, code: string) {
        if (page.value === 1 && status.value === statusValue && modelCode.value === code) void load();
        else { page.value = 1; status.value = statusValue; modelCode.value = code; }
    }
    async function mutate(work: () => Promise<unknown>, message: string) {
        pending.value = true; error.value = null; success.value = '';
        try { await work(); success.value = message; await load(); }
        catch (failure) { error.value = failure; } finally { pending.value = false; }
    }
    async function decide(event: SubmitEvent) {
        event.preventDefault();
        const application = approvalTarget.value;
        if (!application || !props.admin || !allowed.value || pending.value || application.applicant_id === user.value?.id) return;
        const fields = new FormData((event.currentTarget as HTMLFormElement));
        const date = String(fields.get('until'));
        await mutate(() => api.decideModelApplication(application.id, {
            decision: choice.value, version: application.version, reason: String(fields.get('reason')), request_key: requestKey.value,
            ...(choice.value === 'approve' ? { approved_monthly_budget: String(fields.get('budget')),
                valid_until: date === inputDate(application.valid_until) ? application.valid_until : endOfDay(date) } : {}),
        }), choice.value === 'approve' ? '审批通过，使用授权与月度金额规则已保存。' : '申请已驳回，审批意见已保存。');
    }
    function openApproval(application: ModelApplication) {
        error.value = null;
        choice.value = 'approve';
        requestKey.value = newRequestKey();
        approvalTarget.value = application;
    }
    function openDetails(application: ModelApplication) {
        error.value = null;
        selected.value = application;
        selectedGrant.value = null;
    }
    async function revoke(event: SubmitEvent) {
        event.preventDefault(); const grant = selectedGrant.value; if (!grant) return;
        const fields = new FormData((event.currentTarget as HTMLFormElement));
        await mutate(() => api.revokeModelGrant(grant.id, { version: grant.version, reason: String(fields.get('reason')) }), '使用授权已撤销，原审批记录保留。');
    }
    const total = computed(() => tab.value === 'applications' ? applications.value?.total : grants.value?.total);
    const ready = computed(() => tab.value === 'applications' ? !!applications.value : !!grants.value);
    const empty = computed(() => tab.value === 'applications' ? !applications.value?.items.length : !grants.value?.items.length);
    return () => {
        if (!allowed.value) return <Panel class="p-8 text-center">仅平台管理员可处理使用申请与授权。</Panel>;
        return <>
        {!props.embedded && <PageHeader eyebrow="MODEL ACCESS" title={props.admin ? '模型审批' : props.grantsOnly ? '我的授权' : '我的申请与授权'} />}

        {!props.admin && !props.grantsOnly && <div class="mb-3 flex gap-2">{(['applications', 'grants'] as const).map(value => <Button key={value} disabled={pending.value || loading.value} variant={tab.value === value ? 'primary' : 'secondary'} onClick={() => { tab.value = value; page.value = 1; success.value = ''; }}>{value === 'applications' ? '申请记录' : '我的授权'}</Button>)}</div>}
        <ErrorNotice error={error.value} />{success.value && <p role="status" class="mb-3 rounded bg-brand-soft p-3 text-sm text-brand">{success.value}</p>}
        <Panel class="pt-4">
            {tab.value === 'applications' && <form class="system-filter-bar" onSubmit={event => { event.preventDefault(); search(draftStatus.value, draftModelCode.value.trim()); }}
                onReset={event => { event.preventDefault(); draftStatus.value = ''; draftModelCode.value = ''; search('', ''); }}>
                <label>申请状态<select class="ui-select" value={draftStatus.value} disabled={pending.value || loading.value} onChange={event => { draftStatus.value = (event.target as HTMLSelectElement).value as ApplicationStatus; }}><SelectValue /><option value="">全部状态</option>{dictionaryOptions('model_application').map(({value, label}) => <option key={value} value={value}>{label}</option>)}</select></label>
                <label>模型编码前缀<input class="ui-input" maxlength={64} value={draftModelCode.value} onInput={event => { draftModelCode.value = event.currentTarget.value; }} /></label>
                <FilterActions disabled={pending.value || loading.value} /></form>}
            <div class="table-scroll">{tab.value === 'applications' ? <table class="ui-table min-w-[1000px]"><caption class="sr-only">模型使用申请</caption><thead><tr>{['序号', ...(props.admin ? ['审批单号', '申请人'] : []), '模型', '申请月度金额', '申请有效期至', '申请时间', '审批状态', ...(props.admin ? ['授权状态'] : []), '操作'].map(title => <th key={title} class={title.endsWith('状态') || title === '操作' ? 'table-action' : undefined}>{title}</th>)}</tr></thead>
                <tbody>{applications.value?.items.map((item, index) => <tr key={item.id}>
                    <td class="table-index">{(page.value - 1) * 20 + index + 1}</td>
                    {props.admin && <>
                        <td class="tabular-nums"><DetailLink disabled={pending.value || loading.value} onClick={() => openDetails(item)}>SP-{item.id}</DetailLink></td>
                        <td>{item.applicant_name}</td>
                    </>}
                    <td>{props.admin ? item.product_name : <DetailLink disabled={pending.value || loading.value} onClick={() => openDetails(item)}>{item.product_name}</DetailLink>} · v{item.route.version}</td>
                    <td>{formatMoney(item.requested_monthly_budget)} {item.currency}</td><td>{shanghaiTime(item.valid_until)}</td><td>{shanghaiTime(item.created_at)}</td><td class="table-action"><AccessStatus status={item.status} /></td>
                    {props.admin && <td class="table-action">{item.grant ? <AccessStatus status={item.grant.status} /> : '—'}</td>}
                    <td class="table-action">{item.status === 'pending' && (props.admin
                        ? item.applicant_id === user.value?.id ? '需他人审批' : <Button variant="ghost" disabled={pending.value || loading.value} onClick={() => openApproval(item)}>审批</Button>
                        : <Button variant="ghost" disabled={pending.value || loading.value} onClick={() => { error.value = null; cancelTarget.value = item; }}>撤回</Button>)}</td>
                </tr>)}</tbody>
            </table> : <table class="ui-table min-w-[1000px]"><caption class="sr-only">模型使用授权</caption><thead><tr>{['序号', ...(props.admin ? ['员工'] : []), '逻辑模型', '批准月度金额', '有效期至', '状态'].map(title => <th key={title} class={title === '状态' ? 'table-action' : undefined}>{title}</th>)}</tr></thead><tbody>{grants.value?.items.map((item, index) => <tr key={item.id}><td class="table-index">{(page.value - 1) * 20 + index + 1}</td>{props.admin && <td>{item.applicant_name}</td>}<td><DetailLink disabled={pending.value || loading.value} onClick={() => { selectedGrant.value = item; selected.value = null; }}>{item.product_name}</DetailLink> · v{item.route.version}</td><td>{formatMoney(item.monthly_budget)} {item.currency}</td><td>{shanghaiTime(item.valid_until)}</td><td class="table-action"><AccessStatus status={item.status} /></td></tr>)}</tbody></table>}</div>
            {empty.value && <p role="status" class="p-10 text-center text-sm text-muted">{loading.value ? '正在读取记录…' : error.value ? '读取失败，请重新打开页面' : '当前条件暂无记录'}</p>}
            <AccessPagination page={page.value} total={total.value ?? 0} loading={loading.value || pending.value || !ready.value} onPage={(value => { page.value = value; })} />
        </Panel>
        {cancelTarget.value && <Modal title="撤回使用申请" busy={pending.value} error={error.value} onClose={() => cancelTarget.value = null}><p class="mb-4 text-sm">确认撤回“{cancelTarget.value.product_name}”的使用申请？已有授权保持原状态。</p><Button busy={pending.value} onClick={() => { const target = cancelTarget.value; if (target) void mutate(() => api.cancelModelApplication(target.id, target.version), '申请已撤回，已有授权保持原状态。'); }}>确认撤回</Button></Modal>}
        {selected.value && <Modal title={`申请详情 · ${selected.value.product_name}`} busy={pending.value} error={error.value} onClose={() => selected.value = null}>
            {props.admin && <p class="mb-3 text-sm"><span class="text-muted">审批单号</span> SP-{selected.value.id}</p>}
            <RouteDetails route={selected.value.route} />
            <dl class="my-4 space-y-2 text-sm leading-6"><div><dt class="inline text-muted">用途：</dt><dd class="inline whitespace-pre-wrap">{selected.value.reason}</dd></div><div><dt class="inline text-muted">预计使用量：</dt><dd class="inline whitespace-pre-wrap">{selected.value.estimated_usage}</dd></div></dl>
            {selected.value.decision && <div class="rounded bg-surface p-3 text-sm leading-6"><p>审批人：{selected.value.decision.actor} · {shanghaiTime(selected.value.decision.created_at)}</p><p class="whitespace-pre-wrap">审批意见：{selected.value.decision.reason}</p>{selected.value.decision.approved_monthly_budget && <p>获批月度金额：{formatMoney(selected.value.decision.approved_monthly_budget)} {selected.value.currency} · 有效期至：{shanghaiTime(selected.value.decision.valid_until!)}</p>}</div>}
            {props.admin && selected.value.grant && <div class="mt-3 flex items-center gap-3 text-sm">
                <AccessStatus status={selected.value.grant.status} />
                <DetailLink onClick={() => { selectedGrant.value = selected.value?.grant ?? null; selected.value = null; error.value = null; }}>查看授权详情</DetailLink>
            </div>}
        </Modal>}
        {props.admin && approvalTarget.value && <Modal title={`审批模型申请 · ${approvalTarget.value.product_name}`} busy={pending.value} error={error.value}
            onClose={() => { approvalTarget.value = null; error.value = null; }}>
            <RouteDetails route={approvalTarget.value.route} />
            <p class="mt-3 text-sm">申请人 {approvalTarget.value.applicant_name} · 申请月度金额 {formatMoney(approvalTarget.value.requested_monthly_budget)} {approvalTarget.value.currency}</p>
            {approvalTarget.value.reason && <p class="mt-2 whitespace-pre-wrap text-sm text-muted">使用用途：{approvalTarget.value.reason}</p>}
            <form onSubmit={event => void decide(event)}><fieldset disabled={pending.value} class="mt-4 grid gap-4 md:grid-cols-2">
                <div><label for="decision-choice" class="ui-field-label">审批决定</label><select id="decision-choice" required class="ui-select" value={choice.value} onChange={event => choice.value = (event.target as HTMLSelectElement).value as 'approve' | 'reject'}><SelectValue /><option value="approve">通过</option><option value="reject">驳回</option></select></div>
                {choice.value === 'approve' && <><Field label={`批准月度金额（${approvalTarget.value.currency}）`} name="budget" defaultValue={Number(approvalTarget.value.requested_monthly_budget).toFixed(2)} required inputmode="decimal" pattern="[0-9]+([.][0-9]{1,2})?" maxlength={25} /><Field label="批准有效期至" name="until" type="date" defaultValue={inputDate(approvalTarget.value.valid_until)} min={inputDate(new Date().toISOString())} max={inputDate(approvalTarget.value.valid_until)} required /></>}
                <div class="md:col-span-2"><label for="decision-reason" class="ui-field-label">审批意见</label><textarea id="decision-reason" class="ui-textarea" name="reason" maxlength={2000} placeholder="请输入审批理由" /></div>
                <div><Button type="submit" busy={pending.value}>{choice.value === 'approve' ? '确认通过并生成授权' : '确认驳回'}</Button></div>
            </fieldset></form>
        </Modal>}
        {selectedGrant.value && <Modal title={`授权详情 · ${selectedGrant.value.product_name}`} busy={pending.value} error={error.value} onClose={() => selectedGrant.value = null}><RouteDetails route={selectedGrant.value.route} />
            <p class="my-4 text-sm leading-6">批准月度金额：{formatMoney(selectedGrant.value.monthly_budget)} {selectedGrant.value.currency}；受公司当前共享上限约束，当前有效上限 {formatMoney(selectedGrant.value.effective_monthly_cap)} {selectedGrant.value.currency}。该数值不是剩余余额。员工 API 还需个人 Key、路由费率及公司、部门、员工预算；Chat 会话尚未开放。</p>
            {selectedGrant.value.revoke_reason && <p class="mb-4 text-sm">撤销原因：{selectedGrant.value.revoke_reason}</p>}
            {props.admin && selectedGrant.value.status !== 'revoked' && <form onSubmit={event => void revoke(event)}><fieldset disabled={pending.value} class="space-y-4"><Field label="撤销原因" name="reason" maxlength={2000} placeholder="撤销后保留原审批与授权历史" /><Button type="submit" variant="secondary" busy={pending.value}>确认撤销授权</Button></fieldset></form>}
        </Modal>}
    </>;
    };
}, { name: 'ApplicationRecords', inheritAttrs: false, props: ['admin', 'grantsOnly', 'embedded'] });

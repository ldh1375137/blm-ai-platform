import { defineComponent, onBeforeUnmount, onMounted, ref, shallowRef, toRefs, watch } from 'vue';

import { RouterLink } from 'vue-router';
import { useAuth } from '../auth';
import { api, type VirtualKeyInfo } from '../lib/api';
import { Badge, Button, ErrorNotice, Field, PageHeader, Panel, Modal } from '../components/ui';
import { AccessPagination, endOfDay, shanghaiTime } from '../components/model-access';
import type { Paged } from '../lib/api';

export const ApiKeysPage = defineComponent(() => {
    const { user } = toRefs(useAuth());
    const info = ref<VirtualKeyInfo | null>(null);
    const secret = ref<string | null>(null);
    const busy = ref(false);
    const error = ref<unknown>(null);
    const message = ref('');
    const operation = ref<'issue' | 'revoke' | null>(null);
    const command = shallowRef<{ action: 'issue' | 'rotate'; version: number; valid_until: string; request_key: string } | null>(null);
    const controller = new AbortController();
    onMounted(() => {
        api.virtualKey(controller.signal).then((value => { info.value = value; })).catch(failure => { if (!controller.signal.aborted) error.value = failure; });
    });
    onBeforeUnmount(() => controller.abort());
    async function issue(event: SubmitEvent) {
        event.preventDefault();
        if (!info.value) return;
        const date = String(new FormData((event.currentTarget as HTMLFormElement)).get('valid_until'));
        command.value ??= { action: info.value.key ? 'rotate' : 'issue', version: info.value.version, valid_until: endOfDay(date), request_key: crypto.randomUUID() };
        busy.value = true; error.value = null; message.value = ''; secret.value = null;
        try {
            const result = await api.issueVirtualKey(command.value);
            operation.value = null; secret.value = result.secret;
            message.value = result.replayed ? '该操作已完成，重试不会再次显示明文。如未保存，请明确开始一次新的轮换。' : '请立即保存个人 Key。关闭本页或隐藏后无法再次读取明文。';
            command.value = null;
            info.value = await api.virtualKey();
        } catch (failure) { error.value = failure; } finally { busy.value = false; }
    }
    async function revoke() {
        if (!info.value) return;
        busy.value = true; error.value = null; secret.value = null;
        try { await api.revokeVirtualKey(info.value.version); info.value = await api.virtualKey(); message.value = '当前 Key 已撤销。浏览器登录与模型授权不受此操作影响。'; operation.value = null; }
        catch (failure) { error.value = failure; } finally { busy.value = false; }
    }
    return () => {
        return <>
        <PageHeader eyebrow="PERSONAL KEY" title="访问密钥" description="每人一个当前 Key，仅用于已批准模型的 API 调用。明文只在领取或轮换成功时显示一次。" action={<RouterLink to="/usage" class="ui-button ui-button--secondary">查看我的用量</RouterLink>} />
        <ErrorNotice error={error.value} />
        <Panel class="mb-3 p-4">
            {!info.value ? <p role="status">正在读取个人 Key 信息；读取失败后可刷新页面重试。</p> : info.value.key ? <dl class="grid gap-3 text-sm md:grid-cols-2">
                <div><dt class="text-muted">公开标识</dt><dd class="mt-1 break-all font-mono">{info.value.key.public_id}</dd></div>
                <div><dt class="text-muted">状态</dt><dd class="mt-1"><Badge tone={info.value.key.status === 'active' ? 'success' : 'neutral'}>{{ active: '有效', revoked: '已撤销', expired: '已过期' }[info.value.key.status]}</Badge></dd></div>
                <div><dt class="text-muted">有效期</dt><dd class="mt-1">{shanghaiTime(info.value.key.valid_until)}</dd></div>
                <div><dt class="text-muted">权限范围</dt><dd class="mt-1">模型调用，不包含账号管理、审批或 MCP 工具</dd></div>
            </dl> : <p>尚未领取个人 Key。领取 Key 不会自动获得模型使用权。</p>}
        </Panel>
        <div class="mb-3 flex flex-wrap gap-2"><Button disabled={!info.value || busy.value} onClick={() => { error.value = null; operation.value = 'issue'; }}>{info.value?.key ? '轮换个人 Key' : '领取个人 Key'}</Button>{info.value?.key?.status === 'active' && <Button variant="secondary" disabled={busy.value} onClick={() => { error.value = null; operation.value = 'revoke'; }}>撤销当前 Key</Button>}</div>
        {operation.value === 'issue' && <Modal title={info.value?.key ? "轮换个人 Key" : "领取个人 Key"} busy={busy.value} error={error.value} onClose={() => operation.value = null}><form onSubmit={event => void issue(event)} class="space-y-4"><fieldset disabled={!info.value || busy.value} class="space-y-4">
            <h2 class="text-sm font-semibold">{info.value?.key ? '轮换个人 Key' : '首次领取'}</h2>
            <Field label="有效期至（上海时区）" type="date" name="valid_until" required hint="有效期需晚于当前时间且不超过366天。轮换立即使旧 Key 失效，不清空当月用量。" />
            <label class="flex items-center gap-2 text-sm"><input type="checkbox" required />我已了解明文只显示一次，轮换会立即替换旧 Key。</label>
            <div class="flex flex-wrap gap-2"><Button type="submit" busy={busy.value}>{info.value?.key ? '立即轮换' : '领取个人 Key'}</Button>
                <Button type="button" variant="secondary" onClick={() => { command.value = null; secret.value = null; message.value = ''; error.value = null; void api.virtualKey().then((value => { info.value = value; })).catch((value => { error.value = value; })); }}>重新读取 / 开始新操作</Button></div>
        </fieldset></form></Modal>}
        {operation.value === 'revoke' && <Modal title="撤销当前 Key" busy={busy.value} error={error.value} onClose={() => operation.value = null}><p class="mb-4 text-sm">撤销后当前 Key 立即失效，浏览器会话和已有用量保持不变。</p><Button disabled={busy.value} busy={busy.value} onClick={() => void revoke()}>确认撤销</Button></Modal>}
        {message.value && <p role="status" class="mb-3 border border-line bg-white p-3 text-sm">{message.value}</p>}
        {secret.value && <Modal title="个人 Key · 仅显示一次" onClose={() => secret.value = null}><label for="one-time-key" class="ui-field-label">本次个人 Key（请妥善保存）</label><textarea id="one-time-key" readonly value={secret.value} class="ui-textarea font-mono" rows={3} spellcheck={false} /><Button type="button" variant="secondary" onClick={() => secret.value = null}>我已保存，隐藏明文</Button></Modal>}
        <Panel class="space-y-2 p-4 text-sm leading-6"><h2 class="font-semibold">调用方式</h2><p>网关 Base URL：<code>{window.location.origin}/v1</code>。模型填写“我的申请与授权”中的逻辑模型编码。</p><p>请求携带 Authorization: Bearer 个人Key；每次新调用需提供唯一 Idempotency-Key UUID。重复请求不会重新发送给厂商，也不会回放正文。</p><p>当前支持 GET /v1/models 和非流式纯文本 POST /v1/chat/completions；必须显式传入 max_tokens。流式、工具、多模态及 Responses 尚未开放，不代表已适配 WorkBuddy 或 Codex。</p><p>调用需具备有效授权、启用的费率及公司、部门、个人预算。只有打开本页面或领取 Key 不会调用模型。</p></Panel>
        {user.value?.admin && <CompanyKeys onRevoked={async userId => { if (userId === user.value?.id) { secret.value = null; info.value = await api.virtualKey(); } }} />}
    </>;
    };
}, { name: 'ApiKeysPage', inheritAttrs: false });

const CompanyKeys = defineComponent((props: { onRevoked: (userId: string) => Promise<void> }) => {
    type Record = { user_id: string; version: number; key: NonNullable<VirtualKeyInfo['key']> };
    const data = ref<Paged<Record> | null>(null);
    const selected = ref<Record | null>(null);
    const page = ref(1);
    const revision = ref(0);
    const busy = ref(false);
    const loading = ref(false);
    const error = ref<unknown>(null);
    watch(() => [page.value, revision.value], (_value, _previous, onCleanup) => {
        const controller = new AbortController();
        loading.value = true;
        error.value = null;
        api.companyVirtualKeys(page.value, controller.signal).then((value => { data.value = value; })).catch(failure => { if (!controller.signal.aborted) error.value = failure; }).finally(() => { if (!controller.signal.aborted) loading.value = false; });
        onCleanup(() => controller.abort());
    }, { immediate: true, flush: 'post' });
    async function revoke(event: SubmitEvent) {
        event.preventDefault(); if (!selected.value) return;
        const reason = String(new FormData((event.currentTarget as HTMLFormElement)).get('reason')); busy.value = true; error.value = null;
        try { await api.adminRevokeVirtualKey(selected.value.user_id, { version: selected.value.version, reason }); await props.onRevoked(selected.value.user_id); selected.value = null; revision.value = revision.value + 1; }
        catch (failure) { error.value = failure; } finally { busy.value = false; }
    }
    return () => {
        return <Panel class="mt-3"><div class="flex items-center justify-between p-4"><h2 class="text-sm font-semibold">公司 Key 管理（仅公开元数据）</h2><Button type="button" variant="secondary" busy={loading.value} disabled={busy.value} onClick={() => revision.value = revision.value + 1}>刷新</Button></div><ErrorNotice error={error.value} /><div class="table-scroll"><table class="ui-table min-w-[700px]"><caption class="sr-only">员工当前个人Key</caption><thead><tr>{['序号', '员工ID', '公开标识', '有效期', '状态', '操作'].map(title => <th key={title}>{title}</th>)}</tr></thead><tbody>{data.value?.items.map((item, index) => <tr key={item.user_id}><td>{(page.value - 1) * 20 + index + 1}</td><td>{item.user_id}</td><td>{item.key.public_id}</td><td>{shanghaiTime(item.key.valid_until)}</td><td>{{ active: '有效', revoked: '已撤销', expired: '已过期' }[item.key.status]}</td><td><Button type="button" variant="ghost" disabled={busy.value || loading.value || item.key.status !== 'active'} onClick={() => selected.value = item}>撤销</Button></td></tr>)}{!data.value?.items.length && <tr><td colspan={6} class="text-center">{loading.value ? '正在加载…' : error.value ? '读取失败' : '暂无已领取Key'}</td></tr>}</tbody></table></div><AccessPagination page={page.value} total={data.value?.total ?? 0} loading={busy.value || loading.value} onPage={(value => { page.value = value; })} />{selected.value && <Modal title="撤销员工 Key" busy={busy.value} error={error.value} onClose={() => selected.value = null}><form onSubmit={event => void revoke(event)} class="space-y-3 border-t border-line p-4"><fieldset disabled={busy.value} class="space-y-3"><p class="text-sm">撤销员工 {selected.value.user_id} 的当前 Key；不会注销其浏览器会话或清空用量。</p><Field label="撤销原因" name="reason" required maxlength={2000} /><div class="flex gap-2"><Button type="submit" busy={busy.value}>确认撤销</Button><Button type="button" variant="secondary" disabled={busy.value} onClick={() => selected.value = null}>取消</Button></div></fieldset></form></Modal>}</Panel>;
    };
}, { name: 'CompanyKeys', inheritAttrs: false, props: ['onRevoked'] });

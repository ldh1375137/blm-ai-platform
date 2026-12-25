import { defineComponent, onBeforeUnmount, onMounted, ref, shallowRef } from 'vue';
import { RouterLink } from 'vue-router';
import { api, type VirtualKeyInfo } from '../lib/api';
import { requestKey } from '../lib/request-key';
import { KeyTestModal } from '../components/key-test-modal';
import { Badge, Button, ErrorNotice, Field, PageHeader, Panel, Modal } from '../components/ui';
import { endOfDay, shanghaiTime } from '../components/model-access';

export const ApiKeysPage = defineComponent(() => {
    const info = ref<VirtualKeyInfo | null>(null);
    const secret = ref<string | null>(null);
    const testOpen = ref(false);
    const busy = ref(false);
    const error = ref<unknown>(null);
    const message = ref('');
    const operation = ref<'issue' | 'revoke' | null>(null);
    const command = shallowRef<{ action: 'issue' | 'rotate'; version: number; valid_until: string; request_key: string;allowed_models:string[];monthly_limit?:string;access_group_id:string } | null>(null);
    const controller = new AbortController();
    onMounted(() => {
        api.virtualKey(controller.signal).then((value => { info.value = value; })).catch(failure => { if (!controller.signal.aborted) error.value = failure; });
    });
    onBeforeUnmount(() => {controller.abort();secret.value=null;});
    async function issue(event: SubmitEvent) {
        event.preventDefault();
        if (!info.value) return;
        const form=new FormData(event.currentTarget as HTMLFormElement);
        const date = String(form.get('valid_until'));
        command.value ??= { action: info.value.key ? 'rotate' : 'issue', version: info.value.version, valid_until: endOfDay(date), request_key: requestKey(),allowed_models:String(form.get('models') ?? '').split(/[,，\s]+/).filter(Boolean),monthly_limit:String(form.get('limit') || '') || undefined,access_group_id:String(form.get('access_group_id') || '0') };
        busy.value = true; error.value = null; message.value = ''; secret.value = null;
        try {
            const result = await api.issueVirtualKey(command.value);
            operation.value = null; secret.value = result.secret;
            message.value = result.replayed ? '操作已完成，明文不重复返回；遗失请轮换。' : '请立即保存 Key；明文仅显示一次。';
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
        <PageHeader eyebrow="PERSONAL KEY" title="访问密钥" description="Key仅签发时展示一次；调用权限、允许模型和预算实时校验。" action={<RouterLink to="/usage" class="ui-button ui-button--secondary">查看我的用量</RouterLink>} />
        <ErrorNotice error={error.value} />
        <Panel class="mb-3 p-4">
            {!info.value ? <p role="status">正在读取 Key…</p> : info.value.key ? <dl class="grid gap-3 text-sm md:grid-cols-2">
                <div><dt class="text-muted">公开标识</dt><dd class="mt-1 break-all font-mono">{info.value.key.public_id}</dd></div>
                <div><dt class="text-muted">状态</dt><dd class="mt-1"><Badge tone={info.value.key.status === 'active' ? 'success' : 'neutral'}>{{ active: '有效', revoked: '已撤销', expired: '已过期' }[info.value.key.status]}</Badge></dd></div>
                <div><dt class="text-muted">有效期</dt><dd class="mt-1">{shanghaiTime(info.value.key.valid_until)}</dd></div>
                <div><dt class="text-muted">权限范围</dt><dd class="mt-1">模型调用，不包含账号管理、审批或 MCP 工具</dd></div>
            </dl> : <p>尚未领取个人 Key。</p>}
        </Panel>
        <div class="mb-3 flex gap-2"><Button disabled={!info.value || busy.value} onClick={() => { error.value = null; operation.value = 'issue'; }}>{info.value?.key ? '轮换个人 Key' : '领取个人 Key'}</Button>{info.value?.key?.status === 'active' && <Button disabled={busy.value} onClick={() => { error.value = null; operation.value = 'revoke'; }}>撤销当前 Key</Button>}<Button type="button" disabled={busy.value || info.value?.key?.status !== 'active'} onClick={() => { secret.value = null; testOpen.value = true; }}>测试调用</Button></div>
        {testOpen.value && <KeyTestModal onClose={() => testOpen.value = false} />}
        {info.value?.key?.status === 'active' && !info.value.key.retrievable && <p class="mb-3 text-sm text-muted">明文不再提供回看，遗失请轮换。</p>}
        {operation.value === 'issue' && <Modal title={info.value?.key ? "轮换个人 Key" : "领取个人 Key"} busy={busy.value} error={error.value} onClose={() => operation.value = null}><form onSubmit={event => void issue(event)} class="space-y-4"><fieldset disabled={!info.value || busy.value} class="space-y-4">
            <h2 class="text-sm font-semibold">{info.value?.key ? '轮换个人 Key' : '首次领取'}</h2>
            <Field label="有效期至" type="date" name="valid_until" required hint="有效期最长366天；轮换后旧 Key 立即失效。" />
            <Field label="允许模型编码" name="models" hint="逗号分隔；留空继承本人可用模型，不增加授权。" />
            <Field label="月度额度" name="limit" type="number" min="0.01" step="0.01" hint="留空沿用本人预算上限；仍受公司、部门和模型预算约束。" />
            <Field label="访问组ID（可选）" name="access_group_id" hint="权限中心查看本人访问组；只会进一步收窄允许模型。" />
            <label class="flex items-center gap-2 text-sm"><input type="checkbox" required />我已了解轮换会立即替换旧 Key；新 Key 仅本次展示，请妥善保存。</label>
            <div class="flex flex-wrap gap-2"><Button type="submit" busy={busy.value}>{info.value?.key ? '立即轮换' : '领取个人 Key'}</Button>
                <Button type="button" variant="secondary" onClick={() => { command.value = null; secret.value = null; message.value = ''; error.value = null; void api.virtualKey().then((value => { info.value = value; })).catch((value => { error.value = value; })); }}>重新读取 / 开始新操作</Button></div>
        </fieldset></form></Modal>}
        {operation.value === 'revoke' && <Modal title="撤销当前 Key" busy={busy.value} error={error.value} onClose={() => operation.value = null}><p class="mb-4 text-sm">撤销后当前 Key 立即失效。</p><Button disabled={busy.value} busy={busy.value} onClick={() => void revoke()}>确认撤销</Button></Modal>}
        {message.value && <p role="status" class="mb-3 border border-line bg-white p-3 text-sm">{message.value}</p>}
        {secret.value && <Modal title="个人 Key" onClose={() => secret.value = null}><label for="one-time-key" class="ui-field-label">当前个人 Key（请妥善保存）</label><textarea id="one-time-key" readonly value={secret.value} class="ui-textarea font-mono" rows={3} spellcheck={false} /><Button type="button" variant="secondary" onClick={() => secret.value = null}>我已保存，隐藏明文</Button></Modal>}
        <Panel class="space-y-2 p-4 text-sm leading-6"><h2 class="font-semibold">调用方式</h2><p>网关 Base URL：<code>{window.location.origin}/v1</code>。模型填写“模型目录”中的逻辑模型编码。</p><p>请求头：Authorization: Bearer 个人Key；每次新调用使用唯一 Idempotency-Key（UUID）。</p></Panel>
    </>;
    };
}, { name: 'ApiKeysPage', inheritAttrs: false });

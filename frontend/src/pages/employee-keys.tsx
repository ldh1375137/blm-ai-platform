import { defineComponent, ref, toRefs, watch } from 'vue';
import { RouterLink } from 'vue-router';
import { useAuth } from '../auth';
import { api, type EmployeeKey, type Paged } from '../lib/api';
import { AccessPagination, shanghaiTime } from '../components/model-access';
import { Badge, Button, ErrorNotice, Field, Modal, PageHeader, Panel, SelectValue } from '../components/ui';

const statusNames = { active: '有效', revoked: '已撤销', expired: '已过期' };

export const EmployeeKeysPage = defineComponent(() => {
    const { user } = toRefs(useAuth());
    const data = ref<Paged<EmployeeKey> | null>(null);
    const page = ref(1);
    const filters = ref({ user_id: '', public_id: '', status: '' });
    const revision = ref(0);
    const selected = ref<EmployeeKey | null>(null);
    const operation = ref<'detail' | 'revoke'>('detail');
    const busy = ref(false);
    const loading = ref(false);
    const error = ref<unknown>(null);
    const message = ref('');
    watch(() => [page.value, filters.value, revision.value, user.value?.admin], (_value, _previous, onCleanup) => {
        if (!user.value?.admin) return;
        const controller = new AbortController();
        loading.value = true; error.value = null; data.value = null;
        api.companyVirtualKeys(page.value, filters.value, controller.signal)
            .then(result => { if (!controller.signal.aborted) data.value = result; })
            .catch(failure => { if (!controller.signal.aborted) error.value = failure; })
            .finally(() => { if (!controller.signal.aborted) loading.value = false; });
        onCleanup(() => controller.abort());
    }, { immediate: true, flush: 'post' });
    function search(event: SubmitEvent) {
        event.preventDefault();
        const form = new FormData(event.currentTarget as HTMLFormElement);
        filters.value = { user_id: String(form.get('user_id')).trim(), public_id: String(form.get('public_id')).trim(), status: String(form.get('status')) };
        page.value = 1;
    }
    async function revoke(event: SubmitEvent) {
        event.preventDefault(); if (!selected.value) return;
        const reason = String(new FormData(event.currentTarget as HTMLFormElement).get('reason'));
        busy.value = true; error.value = null; message.value = '';
        try {
            await api.adminRevokeVirtualKey(selected.value.user_id, { version: selected.value.version, reason });
            selected.value = null; revision.value += 1;
            message.value = '密钥已撤销，后续新调用将被拒绝；员工登录、模型授权和历史用量保留。';
        } catch (failure) { error.value = failure; } finally { busy.value = false; }
    }
    function open(item: EmployeeKey, action: 'detail' | 'revoke') {
        error.value = null; selected.value = item; operation.value = action;
    }
    return () => {
        if (!user.value?.admin) return <Panel class="p-6">仅超级管理员可管理员工密钥。</Panel>;
        return <>
            <PageHeader eyebrow="EMPLOYEE KEYS" title="员工密钥" description="管理已领取员工的当前密钥。仅展示公开资料，密钥领取、轮换及扫码查看由员工本人完成。"
                action={<RouterLink to="/team-usage" class="ui-button ui-button--secondary">查看员工用量</RouterLink>} />
            <ErrorNotice error={selected.value ? null : error.value} />
            {message.value && <p role="status" class="mb-3 border border-line bg-white p-3 text-sm">{message.value}</p>}
            <Panel class="p-4">
                <form onSubmit={search} class="mb-4 flex flex-wrap items-end gap-3">
                    <Field label="员工 ID" name="user_id" pattern="[1-9][0-9]{0,18}" maxlength={19} placeholder="输入完整员工 ID" disabled={busy.value} />
                    <Field label="密钥公开标识" name="public_id" pattern="[a-f0-9]{0,32}" maxlength={32} placeholder="支持公开标识前缀" disabled={busy.value} />
                    <label class="text-sm">密钥状态<select name="status" class="ui-select mt-1" disabled={busy.value}><SelectValue /><option value="">全部状态</option>{Object.entries(statusNames).map(([value, name]) => <option key={value} value={value}>{name}</option>)}</select></label>
                    <Button type="submit" disabled={busy.value || loading.value}>查询</Button>
                    <Button type="button" variant="secondary" disabled={busy.value} busy={loading.value} onClick={() => revision.value += 1}>刷新</Button>
                </form>
                <div class="table-scroll"><table class="ui-table min-w-[1200px]"><caption class="sr-only">员工当前密钥</caption>
                    <thead><tr>{['序号', '员工', '部门', '公开标识', '领取 / 轮换时间', '最近调用', '有效期至', '状态', '操作'].map(title => <th key={title} class={title === '状态' || title === '操作' ? 'table-action' : undefined}>{title}</th>)}</tr></thead>
                    <tbody>{data.value?.items.map((item, index) => <tr key={item.user_id}>
                        <td class="table-index">{(page.value - 1) * 20 + index + 1}</td>
                        <td>{item.employee?.display_name || '员工资料不可用'}<div class="text-xs text-muted">{item.employee?.username || '账号名称不可用'}{item.employee && item.employee.status !== 1 && ' · 账号不可用'}</div></td>
                        <td>{item.employee?.department_name || '未分配 / 不可用'}</td><td class="font-mono">{item.key.public_id}</td>
                        <td>{shanghaiTime(item.created_at)}</td><td>{item.last_used_at ? shanghaiTime(item.last_used_at) : '暂无调用'}</td><td>{shanghaiTime(item.key.valid_until)}</td>
                        <td class="table-action"><Badge tone={item.key.status === 'active' ? 'success' : 'neutral'}>{statusNames[item.key.status]}</Badge></td>
                        <td class="table-action"><Button variant="ghost" disabled={busy.value || loading.value} onClick={() => open(item, 'detail')}>详情</Button><Button variant="ghost" disabled={busy.value || loading.value || item.key.status !== 'active'} onClick={() => open(item, 'revoke')}>撤销</Button></td>
                    </tr>)}{!data.value?.items.length && <tr><td colspan={9} class="p-8 text-center">{loading.value ? '正在加载…' : error.value ? '读取失败，请重试' : '当前条件暂无已领取密钥'}</td></tr>}</tbody>
                </table></div>
                <AccessPagination page={page.value} total={data.value?.total ?? 0} loading={loading.value || busy.value} onPage={value => page.value = value} />
                <p class="mt-3 text-xs text-muted">最近调用表示该密钥最近一次登记调用的时间，不代表调用成功。密钥状态与员工账号、模型授权分别校验；有效密钥也需有效授权和预算才能调用。</p>
            </Panel>
            {selected.value && <Modal title={operation.value === 'revoke' ? '撤销员工密钥' : '员工密钥详情'} busy={busy.value} error={error.value} onClose={() => selected.value = null}>
                <dl class="mb-4 grid gap-3 text-sm md:grid-cols-2">
                    <div><dt class="text-muted">员工</dt><dd>{selected.value.employee?.display_name || '员工资料不可用'}</dd></div>
                    <div><dt class="text-muted">员工 ID</dt><dd>{selected.value.user_id}</dd></div>
                    <div><dt class="text-muted">账号</dt><dd>{selected.value.employee?.username || '—'}</dd></div>
                    <div><dt class="text-muted">部门</dt><dd>{selected.value.employee?.department_name || '—'}</dd></div>
                    <div><dt class="text-muted">公开标识</dt><dd class="break-all font-mono">{selected.value.key.public_id}</dd></div>
                    <div><dt class="text-muted">密钥状态</dt><dd>{statusNames[selected.value.key.status]}</dd></div>
                    <div><dt class="text-muted">有效期至</dt><dd>{shanghaiTime(selected.value.key.valid_until)}</dd></div>
                    <div><dt class="text-muted">权限范围</dt><dd>已授权模型调用</dd></div>
                </dl>
                {operation.value === 'revoke' && <form onSubmit={event => void revoke(event)}><fieldset disabled={busy.value} class="space-y-3">
                    <p class="text-sm">撤销立即阻止后续新调用，不能恢复此密钥；员工可自行轮换领取新密钥。若需禁止员工继续使用模型，请同时处理其模型授权或账号状态。已发出的调用可能继续计费。</p>
                    <Field label="撤销原因" name="reason" maxlength={2000} placeholder="例如：密钥泄露、离职交接、违规使用" />
                    <label class="flex items-center gap-2 text-sm"><input type="checkbox" required />我已确认员工及密钥标识，并了解撤销的影响。</label>
                    <Button type="submit" busy={busy.value}>确认撤销</Button>
                </fieldset></form>}
            </Modal>}
        </>;
    };
}, { name: 'EmployeeKeysPage', inheritAttrs: false });

import { useEditorRoute } from '../components/editor-page';
import { notifySuccess } from '../components/tips';
import { dictionaryLabel, dictionaryOptions } from '../lib/dictionaries';
import { defineComponent, ref, toRefs, watch } from 'vue';
import { useAuth } from '../auth';
import { api, can, type EmployeeKey, type Paged } from '../lib/api';
import { PAGE_SIZE, AccessPagination, shanghaiTime } from '../components/model-access';
import { Badge, Button, DetailLink, ErrorNotice, Field, FilterActions, Modal, PageHeader, Panel, SelectValue } from '../components/ui';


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
    watch(() => [page.value, filters.value, revision.value, can(user.value,'key:manage')], (_value, _previous, onCleanup) => {
        if (!can(user.value,'key:manage')) return;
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
        busy.value = true; error.value = null;
        try {
            await api.adminRevokeVirtualKey(selected.value.user_id, { version: selected.value.version, reason });
            selected.value = null; revision.value += 1;
            notifySuccess('密钥已撤销，后续新调用将被拒绝；员工登录、模型授权和历史用量保留。');
        } catch (failure) { error.value = failure; } finally { busy.value = false; }
    }
    const keyPage = useEditorRoute({
        ready: () => !loading.value, active: () => !!selected.value && operation.value === 'detail', busy: () => false,
        close() { selected.value = null; },
        detail(id) {
            const row = data.value?.items.find(item => item.user_id === id);
            if (!row) return false;
            open(row, 'detail');
            return true;
        },
    });
    function open(item: EmployeeKey, action: 'detail' | 'revoke') {
        error.value = null; selected.value = item; operation.value = action;
    }
    return () => {
        if (!can(user.value,'key:manage')) return <Panel class="p-6">仅超级管理员可管理员工密钥。</Panel>;
        return <>
            <PageHeader eyebrow="EMPLOYEE KEYS" title="员工密钥" />
            <ErrorNotice error={selected.value ? null : error.value} />

            <Panel class="p-4">
                <form onSubmit={search} class="system-filter-bar" onReset={() => { filters.value = { user_id: '', public_id: '', status: '' }; page.value = 1; }}>
                    <label class="text-sm">员工 ID<input class="ui-input" name="user_id" pattern="[1-9][0-9]{0,18}" maxlength={19} placeholder="输入完整员工 ID" disabled={busy.value} /></label>
                    <label class="text-sm">密钥公开标识<input class="ui-input" name="public_id" pattern="[a-f0-9]{0,32}" maxlength={32} placeholder="支持公开标识前缀" disabled={busy.value} /></label>
                    <label class="text-sm">密钥状态<select name="status" class="ui-select" disabled={busy.value}><SelectValue /><option value="">全部状态</option>{dictionaryOptions('employee_key_status').map(({value, label: name}) => <option key={value} value={value}>{name}</option>)}</select></label>
                    <FilterActions disabled={busy.value || loading.value} />

                </form>
                <div class="table-scroll"><table class="ui-table min-w-[1200px]"><caption class="sr-only">员工当前密钥</caption>
                    <thead><tr>{['序号', '员工', '部门', '公开标识', '领取 / 轮换时间', '最近调用', '有效期至', '状态', '操作'].map(title => <th key={title} class={title === '状态' || title === '操作' ? 'table-action' : undefined}>{title}</th>)}</tr></thead>
                    <tbody>{data.value?.items.map((item, index) => <tr key={item.user_id}>
                        <td class="table-index">{(page.value - 1) * PAGE_SIZE + index + 1}</td>
                        <td>{item.employee?.display_name || '员工资料不可用'}<div class="text-xs text-muted">{item.employee?.username || '账号名称不可用'}{item.employee && item.employee.status !== 1 && ' · 账号不可用'}</div></td>
                        <td>{item.employee?.department_name || '未分配 / 不可用'}</td><td class="font-mono"><DetailLink disabled={busy.value || loading.value} to={keyPage.detailTo(item.user_id)}>{item.key.public_id}</DetailLink></td>
                        <td>{shanghaiTime(item.created_at)}</td><td>{item.last_used_at ? shanghaiTime(item.last_used_at) : '暂无调用'}</td><td>{shanghaiTime(item.key.valid_until)}</td>
                        <td class="table-action"><Badge tone={item.key.status === 'active' ? 'success' : 'neutral'}>{dictionaryLabel('employee_key_status', item.key.status)}</Badge></td>
                        <td class="table-action"><Button variant="ghost" disabled={busy.value || loading.value || item.key.status !== 'active'} onClick={() => open(item, 'revoke')}>撤销</Button></td>
                    </tr>)}{!data.value?.items.length && <tr><td colspan={9} class="p-8 text-center">{loading.value ? '正在加载…' : error.value ? '读取失败，请重试' : '当前条件暂无已领取密钥'}</td></tr>}</tbody>
                </table></div>
                <AccessPagination page={page.value} total={data.value?.total ?? 0} loading={loading.value || busy.value} onPage={value => page.value = value} />
                <p class="mt-3 text-xs text-muted">最近调用为请求记录时间，不代表调用成功。</p>
            </Panel>
            {selected.value && <Modal page={operation.value === 'detail'} title={operation.value === 'revoke' ? '撤销员工密钥' : '员工密钥详情'} busy={busy.value} error={error.value} onClose={() => selected.value = null}>
                <dl class="mb-4 grid gap-3 text-sm md:grid-cols-2">
                    <div><dt class="text-muted">员工</dt><dd>{selected.value.employee?.display_name || '员工资料不可用'}</dd></div>
                    <div><dt class="text-muted">员工 ID</dt><dd>{selected.value.user_id}</dd></div>
                    <div><dt class="text-muted">账号</dt><dd>{selected.value.employee?.username || '—'}</dd></div>
                    <div><dt class="text-muted">部门</dt><dd>{selected.value.employee?.department_name || '—'}</dd></div>
                    <div><dt class="text-muted">公开标识</dt><dd class="break-all font-mono">{selected.value.key.public_id}</dd></div>
                    <div><dt class="text-muted">密钥状态</dt><dd>{dictionaryLabel('employee_key_status', selected.value.key.status)}</dd></div>
                    <div><dt class="text-muted">有效期至</dt><dd>{shanghaiTime(selected.value.key.valid_until)}</dd></div>
                    <div><dt class="text-muted">权限范围</dt><dd>已授权模型调用</dd></div>
                </dl>
                {operation.value === 'revoke' && <form onSubmit={event => void revoke(event)}><fieldset disabled={busy.value} class="space-y-3">
                    <p class="text-sm">撤销后密钥立即失效，已发出的调用可能继续计费。员工仍可领取新密钥；禁止使用模型需停用账号或撤销授权。</p>
                    <Field label="撤销原因" name="reason" maxlength={2000} placeholder="例如：密钥泄露、离职交接、违规使用" />
                    <label class="flex items-center gap-2 text-sm"><input type="checkbox" required />我已确认员工及密钥标识，并了解撤销的影响。</label>
                    <Button type="submit" busy={busy.value}>确认撤销</Button>
                </fieldset></form>}
            </Modal>}
        </>;
    };
}, { name: 'EmployeeKeysPage', inheritAttrs: false });

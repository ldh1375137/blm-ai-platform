import { defineComponent, onBeforeUnmount, ref, watch } from 'vue';

import { api } from '../lib/api';
import type { BusinessAccount, BusinessAccountPage, BusinessResolvedScope, BusinessScope, ManagedUser } from '../lib/api';
import { Button, ErrorNotice, Modal } from './ui';

export const BusinessPermissions = defineComponent((props: { account: ManagedUser; onClose: () => void; onSaved: () => void }) => {
    const scope = ref<BusinessScope | null>(null);
    const error = ref<unknown>(null);
    const loading = ref(true);
    const saving = ref(false);
    const selected = ref<BusinessAccount | null>(null);
    const preview = ref<BusinessResolvedScope | null>(null);
    const previewLoading = ref(false);
    const previewError = ref<unknown>(null);
    const confirmed = ref(false);
    const unlink = ref(false);
    const controller = new AbortController();
    onBeforeUnmount(() => controller.abort());
    void api.businessScope(props.account.id, controller.signal).then(value => {
        if (controller.signal.aborted) return;
        scope.value = value;
        if (value.business_user && !value.source_changed) {
            selected.value = { ...value.business_user, status: 0 };
        }
    }).catch(failure => { if (!controller.signal.aborted) error.value = failure; })
        .finally(() => { if (!controller.signal.aborted) loading.value = false; });
    watch(() => selected.value?.id, (_value, _previous, onCleanup) => {
        const active = new AbortController();
        onCleanup(() => active.abort());
        preview.value = null; previewError.value = null; confirmed.value = false; previewLoading.value = false;
        if (!selected.value) return;
        previewLoading.value = true;
        void api.businessAccountScope(selected.value.id, active.signal).then(value => {
            if (!active.signal.aborted) preview.value = value;
        }).catch(failure => { if (!active.signal.aborted) previewError.value = failure; })
            .finally(() => { if (!active.signal.aborted) previewLoading.value = false; });
    });
    async function save() {
        if (!scope.value || !confirmed.value || (!unlink.value && !preview.value?.binding)) return;
        saving.value = true; error.value = null;
        try {
            await api.saveBusinessScope(props.account.id, {
                version: scope.value.version, source_digest: scope.value.source_digest,
                binding: unlink.value ? null : preview.value!.binding, confirmed: true,
            });
            saving.value = false; props.onSaved(); props.onClose();
        } catch (failure) { error.value = failure; saving.value = false; }
    }
    return () => <Modal title={`业务账号绑定 · ${props.account.display_name}`} busy={saving.value} error={error.value} onClose={props.onClose}>
        {loading.value && <p role="status" class="p-4 text-muted">正在读取业务账号绑定…</p>}
        {scope.value && <div class="space-y-4">
            <p class="text-sm">当前绑定：{scope.value.binding
                ? scope.value.business_user?.username ?? scope.value.binding.id
                : '未绑定'}</p>
            {scope.value.binding_error && <p role="alert" class="text-sm text-warning">{scope.value.binding_error}</p>}
            <fieldset disabled={saving.value} class="space-y-3">
                <AccountPicker selected={selected.value} onSelect={value => { selected.value = value; unlink.value = false; confirmed.value = false; }} />
                {selected.value && <p class="text-sm">已选择：{selected.value.username}{selected.value.display_name !== selected.value.username && `（${selected.value.display_name}）`}</p>}
                <ErrorNotice error={previewError.value} />
                {previewLoading.value && <p role="status" class="text-sm text-muted">正在解析业务权限…</p>}
                {preview.value && <div class="space-y-2 border border-line p-3 text-sm">
                    <p>货主：{preview.value.owners_all ? '全部' : `${preview.value.owners.length} 个`}
                        {'；'}仓库：{preview.value.warehouses_all ? '全部' : `${preview.value.warehouses.length} 个`}</p>
                </div>}
                {unlink.value && <p role="alert" class="text-sm text-warning">解绑后将无法访问业务数据。</p>}
                <label class="flex items-start gap-2 text-sm"><input type="checkbox" checked={confirmed.value}
                    onInput={event => confirmed.value = (event.target as HTMLInputElement).checked} />
                    {unlink.value ? '确认解除绑定' : '已核对账号，确认绑定'}</label>
                <div class="flex gap-2"><Button busy={saving.value} disabled={!confirmed.value || previewLoading.value || (!unlink.value && (!preview.value || preview.value.source_digest !== scope.value.source_digest))}
                    onClick={() => void save()}>{unlink.value ? '确认解除绑定' : '保存绑定'}</Button>
                    {scope.value.binding && !unlink.value && <Button variant="secondary" onClick={() => {
                        selected.value = null; preview.value = null; unlink.value = true; confirmed.value = false;
                    }}>解除绑定</Button>}</div>
            </fieldset>
        </div>}
    </Modal>;
}, { name: 'BusinessPermissions', inheritAttrs: false, props: ['account', 'onClose', 'onSaved'] });

const AccountPicker = defineComponent((props: { selected: BusinessAccount | null; onSelect: (value: BusinessAccount) => void }) => {
    const page = ref(1);
    const query = ref('');
    const searchText = ref('');
    const data = ref<BusinessAccountPage | null>(null);
    const loading = ref(false);
    const error = ref<unknown>(null);
    watch(() => [page.value, query.value], (_value, _previous, onCleanup) => {
        const controller = new AbortController();
        onCleanup(() => controller.abort());
        loading.value = true; error.value = null; data.value = null;
        void api.businessAccounts(page.value, query.value, controller.signal).then(value => {
            if (!controller.signal.aborted) data.value = value;
        }).catch(failure => { if (!controller.signal.aborted) error.value = failure; })
            .finally(() => { if (!controller.signal.aborted) loading.value = false; });
    }, { immediate: true });
    return () => <div class="space-y-2 border border-line p-3">
        <form class="flex gap-2" onSubmit={event => { event.preventDefault(); query.value = searchText.value.trim(); page.value = 1; }}>
            <input class="ui-input min-w-0 flex-1" aria-label="账号或姓名前缀" placeholder="账号或姓名前缀" maxlength={100}
                value={searchText.value} onInput={event => searchText.value = (event.target as HTMLInputElement).value} />
            <Button type="submit" variant="secondary" busy={loading.value}>搜索</Button>
        </form>
        <ErrorNotice error={error.value} />
        <div class="table-scroll max-h-60 overflow-y-auto"><table class="ui-table"><thead><tr>
            <th scope="col" class="table-index">选择</th><th scope="col">账号</th><th scope="col">姓名</th>
        </tr></thead><tbody>{data.value?.items.map(item => <tr key={item.id}>
            <td class="table-index"><input type="radio" name="business-account" checked={props.selected?.id === item.id}
                aria-label={`绑定业务账号${item.username}`} onInput={() => props.onSelect(item)} /></td>
            <td>{item.username}</td><td>{item.display_name}</td>
        </tr>)}</tbody></table></div>
        {!data.value?.items.length && <p role="status" class="p-3 text-sm text-muted">{loading.value ? '正在读取业务用户…' : error.value ? '业务用户读取失败' : '没有匹配的有效业务用户'}</p>}
        <div class="table-pagination"><span>共 {data.value?.total ?? '—'} 人 · 第 {page.value} 页</span><div class="flex gap-2">
            <Button variant="secondary" disabled={loading.value || page.value === 1} onClick={() => page.value--}>上一页</Button>
            <Button variant="secondary" disabled={loading.value || !data.value || page.value * 20 >= data.value.total} onClick={() => page.value++}>下一页</Button>
        </div></div>
    </div>;
}, { name: 'BusinessAccountPicker', inheritAttrs: false, props: ['selected', 'onSelect'] });

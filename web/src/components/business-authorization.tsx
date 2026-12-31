import { notifySuccess } from './tips';
import { ChevronDown, Check } from '@lucide/vue';
import { computed, defineComponent, nextTick, onBeforeUnmount, ref, watch } from 'vue';
import { useAuth } from '../auth';
import { api, type BusinessAuthorization as Authorization } from '../lib/api';
import { Badge, Button, ErrorNotice, Field, PasswordField, Modal, Panel } from './ui';

type Owner = NonNullable<Authorization['resources']>['owner_options'][number];
const ownerLabel = (owner: Owner) => `${owner.name}（${owner.uid}）`;

const OwnerPicker = defineComponent((props: { options: Owner[]; current: string; admin: boolean; disabled: boolean }) => {
    const opened = ref(false);
    const above = ref(false);
    const height = ref(224);
    const query = ref('');
    const selected = ref(props.current);
    const active = ref(0);
    const input = ref<HTMLInputElement>();
    const list = ref<HTMLDivElement>();
    const label = computed(() => {
        const found = props.options.find(row => row.id === selected.value);
        return found ? ownerLabel(found) : selected.value;
    });
    const matches = computed(() => {
        const key = query.value.trim().toLowerCase();
        if (!key) return props.options;
        const rows = props.options.filter(row => row.name.toLowerCase().includes(key)
            || row.uid.toLowerCase().includes(key) || row.id.includes(key));
        if (!rows.length && props.admin && /^[1-9][0-9]{0,18}$/.test(key)) {
            return [{ id: key, name: '指定货主 ID', uid: key }];
        }
        return rows;
    });
    function highlight(index: number) {
        active.value = Math.max(0, Math.min(index, matches.value.length - 1));
        void nextTick(() => list.value?.children[active.value]?.scrollIntoView({ block: 'nearest' }));
    }
    function open() {
        if (opened.value || !input.value) return;
        const rect = input.value.getBoundingClientRect();
        const below = window.innerHeight - rect.bottom;
        above.value = below < 244 && rect.top > below;
        height.value = Math.max(64, Math.min(224, (above.value ? rect.top : below) - 16));
        query.value = '';
        opened.value = true;
        highlight(matches.value.findIndex(row => row.id === selected.value));
    }
    function choose(row: Owner) {
        selected.value = row.id;
        opened.value = false;
        input.value?.blur();
    }
    function keys(event: KeyboardEvent) {
        if (event.isComposing) return;
        if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
            event.preventDefault();
            if (!opened.value) open();
            else highlight(active.value + (event.key === 'ArrowDown' ? 1 : -1));
        } else if (opened.value && event.key === 'Enter') {
            event.preventDefault();
            const row = matches.value[active.value];
            if (row) choose(row);
        } else if (opened.value && event.key === 'Escape') {
            event.preventDefault(); event.stopPropagation(); input.value?.blur();
        }
    }
    return () => <div class="relative w-full sm:w-80">
        <input type="hidden" name="owner" value={selected.value} />
        <input ref={input} id="oms-owner" role="combobox" aria-autocomplete="list" aria-expanded={opened.value}
            aria-controls="oms-options" aria-activedescendant={opened.value && matches.value.length ? 'oms-option-' + active.value : undefined}
            class="ui-input w-full truncate" style={{ paddingRight: '32px' }} autocomplete="off" disabled={props.disabled}
            placeholder="搜索货主名称或 UID" value={opened.value ? query.value : label.value} title={label.value}
            onFocus={open} onClick={open} onBlur={() => { opened.value = false; }} onKeydown={keys}
            onInput={event => { query.value = (event.target as HTMLInputElement).value; highlight(0); }} />
        <ChevronDown size={15} class="pointer-events-none absolute right-3 top-1/2 -translate-y-1/2 text-muted" />
        {opened.value && <div ref={list} id="oms-options" role="listbox" aria-label="OMS 货主"
            class={['absolute inset-x-0 z-50 overflow-y-auto overscroll-contain rounded border border-line bg-white py-1 shadow-lg',
                above.value ? 'bottom-full mb-1' : 'top-full mt-1']} style={{ maxHeight: height.value + 'px' }}
            onMousedown={event => event.preventDefault()}>
            {matches.value.map((row, index) => <div key={row.id} id={'oms-option-' + index} role="option"
                aria-selected={selected.value === row.id} title={ownerLabel(row)} onClick={() => choose(row)}
                onMousemove={() => { active.value = index; }}
                class={['flex h-8 cursor-pointer items-center gap-2 px-3 text-sm', active.value === index && 'bg-brand-soft',
                    selected.value === row.id && 'text-brand']}>
                <span class="min-w-0 truncate">{row.name}</span><span class="shrink-0">（{row.uid}）</span>
                {selected.value === row.id && <Check class="ml-auto shrink-0" size={14} />}
            </div>)}
            {!matches.value.length && <div class="p-3 text-center text-sm text-muted">未找到匹配的货主</div>}
        </div>}
    </div>;
}, { name: 'OwnerPicker', props: ['options', 'current', 'admin', 'disabled'] });

export const BusinessAuthorization = defineComponent(() => {
    const auth = useAuth();
    const state = ref<Authorization | null>(null);
    const error = ref<unknown>(null);
    const formError = ref<unknown>(null);
    const loading = ref(false);
    const busy = ref(false);
    const opened = ref(false);
    const clock = ref(Date.now());
    const revision = ref(0);
    const timer = window.setInterval(() => {
        clock.value = Date.now();
        if (state.value?.status === 'authorized' && state.value.expires_at && state.value.expires_at * 1000 <= clock.value) {
            state.value.status = 'expired';
            if (state.value.renewal?.enabled && !busy.value && !opened.value) revision.value++;
        }
    }, 1000);
    onBeforeUnmount(() => window.clearInterval(timer));
    watch(() => [auth.user?.id, revision.value], (_value, _previous, onCleanup) => {
        const controller = new AbortController();
        error.value = null; loading.value = true;
        if (!auth.user) { state.value = null; loading.value = false; return; }
        api.businessAuthorization(controller.signal)
            .then(value => { if (!controller.signal.aborted) state.value = value; })
            .catch(failure => { if (!controller.signal.aborted) error.value = failure; })
            .finally(() => { if (!controller.signal.aborted) loading.value = false; });
        onCleanup(() => controller.abort());
    }, { immediate: true });
    async function authorize(event: SubmitEvent) {
        event.preventDefault();
        const form = event.currentTarget as HTMLFormElement;
        const passwordInput = form.elements.namedItem("password") as HTMLInputElement;
        busy.value = true; formError.value = null;
        try {
            await api.authorizeBusiness(passwordInput.value, new FormData(form).has("autoRenew"));
            opened.value = false; revision.value += 1; notifySuccess('业务授权成功');
        } catch (failure) { formError.value = failure; passwordInput.value = ''; }
        finally { busy.value = false; }
    }
    async function revoke(disableOnly = false) {
        busy.value = true; error.value = null;
        try {
            if (disableOnly) await api.disableBusinessRenewal();
            else await api.revokeBusinessAuthorization();
            notifySuccess(disableOnly ? '已关闭自动续期' : '已解除授权');
            revision.value += 1;
        }
        catch (failure) { error.value = failure; }
        finally { busy.value = false; }
    }
    async function selectOwner(owner: string | null) {
        busy.value = true; error.value = null;
        try { await api.selectOms(owner); notifySuccess('货主设置已更新'); revision.value += 1; }
        catch (failure) { error.value = failure; }
        finally { busy.value = false; }
    }
    function resources(info: NonNullable<Authorization['resources']>) {
        const automatic = !info.admin && info.owner_ids.length === 1;
        const selected = info.selected || (automatic ? info.owner_ids[0] : '');
        return <div class="mt-3 space-y-3 border-t border-line pt-3 text-sm">
            <div class="flex flex-wrap items-center gap-3">
                <Badge tone="success">AMS / WMS 已授权</Badge>
                <span>可见仓库 {info.warehouses ?? '全部'}</span><span>可见货主 {info.owners ?? '全部'}</span>
                <Badge tone={info.oms_access && info.proxy_permission ? 'success' : 'neutral'}>
                    {!info.oms_access ? 'OMS 未获中台凭据权限' : info.proxy_permission ? 'OMS 按货主代登录' : 'OMS 代登录权限待 AMS 确认'}
                </Badge>
            </div>
            {info.oms_access && <form class="flex flex-wrap items-center gap-3" onSubmit={event => {
                event.preventDefault();
                void selectOwner(String(new FormData(event.currentTarget as HTMLFormElement).get('owner') || '').trim() || null);
            }}>
                <label for="oms-owner">默认 OMS 货主</label>
                <OwnerPicker options={info.owner_options ?? []} current={selected} admin={info.admin} disabled={busy.value} />
                <Button type="submit" disabled={busy.value}>保存</Button>
                {info.selected && <Button type="button" variant="secondary" disabled={busy.value} onClick={() => void selectOwner(null)}>清除</Button>}
                <p class="w-full text-xs text-muted">优先使用本次查询已核实的单据货主。没有单据依据时使用默认货主或唯一直接关联的货主，最终权限由 AMS 校验。</p>
            </form>}
        </div>;
    }
    return () => <Panel id="business-authorization" class="mt-4 p-4">
        <div class="mb-4 flex flex-wrap items-center justify-between gap-3"><h2 class="text-sm font-semibold">业务系统授权</h2>
            <Button variant="secondary" disabled={loading.value || busy.value} onClick={() => revision.value += 1}>刷新状态</Button></div>
        <ErrorNotice error={error.value} />
        {loading.value ? <p role="status" class="text-sm text-muted">正在读取业务授权…</p> : state.value && <>
            <div class="mb-3 flex flex-wrap items-center gap-3"><Badge tone={state.value.status === 'authorized' ? 'success' : state.value.status === 'expired' ? 'warning' : 'neutral'}>
                {{ unbound: '未绑定业务账号', unauthorized: '未授权', authorized: '已授权', expired: '已过期' }[state.value.status]}</Badge>
                {state.value.account && <span class="text-sm">{state.value.account.display_name}（{state.value.account.username}）</span>}</div>
            <p class="text-sm text-muted">使用 AMS 账号一次授权。WMS 复用员工身份，OMS 查询时按需代登录，无需客户密码。</p>
            {state.value.status === 'authorized' && state.value.resources && resources(state.value.resources)}
            {state.value.status === 'unbound' ? <p class="mt-3 text-sm text-muted">请联系管理员绑定或核对业务账号后再授权。</p> : <>
                {!state.value.ready && <p class="mt-3 text-sm text-muted">业务授权服务尚未配置完成，请联系管理员。</p>}
                {state.value.renewal && <div class="mt-3 flex flex-wrap items-center gap-3 text-sm">
                    <span>自动续期</span>
                    <Badge tone={state.value.renewal.status === 'active' ? 'success' : state.value.renewal.status === 'off' ? 'neutral' : 'warning'}>
                        {{ active: '已开启', paused: '已暂停', retry: '等待重试', off: '未开启' }[state.value.renewal.status]}
                    </Badge>
                    {state.value.renewal.last && <span>最近续期 {new Date(state.value.renewal.last * 1000).toLocaleString('zh-CN')}</span>}
                    {state.value.renewal.reason && <span class="text-warning">{state.value.renewal.reason}</span>}
                    {state.value.renewal.enabled && <Button variant="secondary" disabled={busy.value} onClick={() => void revoke(true)}>关闭自动续期</Button>}
                    {!state.value.renewal.enabled && state.value.renewal.available && <span class="text-xs text-muted">授权时可勾选自动续期</span>}
                </div>}
                {state.value.status === 'authorized' && state.value.expires_at && <p class="mt-3 text-xs text-muted">授权有效至 {new Date(state.value.expires_at * 1000).toLocaleString('zh-CN')}；业务系统提前撤销登录时需重新授权。</p>}
                <div class="mt-4 flex flex-wrap gap-3"><Button disabled={!state.value.ready || busy.value} onClick={() => { formError.value = null; opened.value = true; }}>
                    {state.value.status === 'unauthorized' ? '授权业务系统' : '重新授权'}</Button>
                    {(state.value.status !== 'unauthorized' || state.value.renewal?.enabled) && <Button variant="secondary" busy={busy.value} onClick={() => void revoke()}>解除授权</Button>}</div>
            </>}
        </>}
        {opened.value && <Modal title="授权业务系统" busy={busy.value} error={formError.value} onClose={() => { opened.value = false; }}>
            <p class="mb-4 text-sm text-muted">请输入已绑定的 AMS 账号密码。未勾选自动续期时，密码仅用于本次登录。</p>
            <form autocomplete="on" onSubmit={event => void authorize(event)}><fieldset disabled={busy.value} class="space-y-4">
                <Field label="已绑定业务账号" name="username" value={state.value?.account?.username ?? ''} readonly autocomplete="username" />
                <PasswordField label="业务账号密码" name="password" required minlength={2} maxlength={50} autocomplete="current-password" />
                {state.value?.renewal?.available === false && <p class="text-xs text-muted">本环境暂未配置自动续期，仅支持本次授权。</p>}
                {state.value?.renewal?.available && <div class="space-y-2 text-sm">
                    <label class="flex items-center gap-2"><input type="checkbox" name="autoRenew" checked={state.value.renewal.enabled} />开启自动续期</label>
                    <p class="text-xs text-muted">勾选即同意中台加密保存 AMS 密码并自动重新登录，可能影响同账号的其他会话。连续 7 天未使用将暂停，关闭或解除授权会删除托管密码。</p>
                </div>}
                <Button type="submit" busy={busy.value}>确认授权</Button>
            </fieldset></form>
        </Modal>}
    </Panel>;
}, { name: 'BusinessAuthorization', inheritAttrs: false });

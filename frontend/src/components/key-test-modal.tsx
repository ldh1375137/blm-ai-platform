import { formatMoney } from '../lib/money';
import { computed, defineComponent, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue';
import { api, type KeyTestContext, type KeyTestResult, type ModelGrant } from '../lib/api';
import { requestKey } from '../lib/request-key';
import { shanghaiTime } from './model-access';
import { FeishuQrLogin } from './feishu-qr-login';
import { Badge, Button, ErrorNotice, Modal } from './ui';

export const KeyTestModal = defineComponent((props: { onClose: () => void }) => {
    const grants = shallowRef<ModelGrant[]>([]);
    const selectedCode = ref('');
    const selected = computed(() => grants.value.find(item => item.product_code === selectedCode.value));
    const context = shallowRef<KeyTestContext | null>(null);
    const result = shallowRef<KeyTestResult | null>(null);
    const error = ref<unknown>(null);
    const loading = ref(true);
    const contextLoading = ref(false);
    const verifying = ref(false);
    const running = ref(false);
    const qrOpen = ref(false);
    const confirmed = ref(false);
    const secret = ref<string | null>(null);
    const elapsed = ref(0);
    const invocationKey = ref('');
    const controller = new AbortController();
    const insufficient = computed(() => !!context.value && Number(context.value.remaining_amount) < Number(context.value.reserve_per_call));

    onMounted(async () => {
        try {
            const items: ModelGrant[] = [];
            for (let page = 1; ; page++) {
                const data = await api.modelGrants(false, page, controller.signal);
                if (controller.signal.aborted) return;
                items.push(...data.items);
                if (items.length >= data.total || !data.items.length) break;
            }
            grants.value = items.filter(item => item.status === 'active' && item.invocation_available);
            selectedCode.value = grants.value[0]?.product_code ?? '';
        } catch (failure) { if (!controller.signal.aborted) error.value = failure; }
        finally { if (!controller.signal.aborted) loading.value = false; }
    });
    onBeforeUnmount(() => { controller.abort(); secret.value = null; result.value = null; });

    watch(selectedCode, (code, _previous, onCleanup) => {
        secret.value = null; confirmed.value = false; context.value = null;
        result.value = null; error.value = null; invocationKey.value = '';
        if (!code) return;
        const request = new AbortController();
        contextLoading.value = true;
        api.keyTestContext(code, request.signal).then(value => {
            if (!request.signal.aborted) context.value = value;
        }).catch(failure => { if (!request.signal.aborted) error.value = failure; })
            .finally(() => { if (!request.signal.aborted) contextLoading.value = false; });
        onCleanup(() => request.abort());
    });

    async function verify(proof: string) {
        verifying.value = true; error.value = null;
        try {
            const value = await api.revealVirtualKey(proof, controller.signal);
            if (!controller.signal.aborted) secret.value = value.secret;
        } catch (failure) { if (!controller.signal.aborted) error.value = failure; }
        finally { verifying.value = false; qrOpen.value = false; }
    }

    async function run(event: SubmitEvent) {
        event.preventDefault();
        if (running.value || !secret.value || !selected.value || !context.value || !confirmed.value || insufficient.value) return;
        running.value = true; error.value = null; result.value = null;
        const started = performance.now();
        try {
            invocationKey.value = requestKey();
            const response = await api.testVirtualKey(secret.value, selectedCode.value, context.value.max_tokens, invocationKey.value, controller.signal);
            if (!controller.signal.aborted) result.value = response;
        } catch (failure) { if (!controller.signal.aborted) error.value = failure; }
        finally {
            secret.value = null; confirmed.value = false;
            elapsed.value = Math.round(performance.now() - started);
            if (!controller.signal.aborted) {
                context.value = null; contextLoading.value = true;
                try { context.value = await api.keyTestContext(selectedCode.value, controller.signal); }
                catch (failure) { if (!controller.signal.aborted && !error.value) error.value = failure; }
                finally { if (!controller.signal.aborted) contextLoading.value = false; }
            }
            running.value = false;
        }
    }

    return () => <Modal title="个人 Key 测试调用" busy={running.value || verifying.value} onClose={props.onClose}>
        <div class="space-y-4">
            <p class="text-sm">使用本人当前 Key 发起一次真实模型调用，经过正式鉴权、预算预占及用量结算。</p>
            <ErrorNotice error={error.value} />
            {loading.value ? <p role="status">正在读取本人模型授权…</p> : !grants.value.length ? <p>暂无有效模型授权，请先前往“模型目录”申请并获批。</p> : <>
                {!qrOpen.value && <form onSubmit={event => void run(event)} class="space-y-4">
                    <fieldset disabled={running.value || verifying.value || qrOpen.value} class="space-y-4">
                        <label class="block"><span class="ui-field-label">测试模型</span><select class="ui-select" value={selectedCode.value} onChange={event => selectedCode.value = (event.target as HTMLSelectElement).value}>
                            {grants.value.map(item => <option key={item.id} value={item.product_code}>{item.product_name} · {item.product_code}</option>)}
                        </select></label>
                        {selected.value && <dl class="grid gap-3 text-sm md:grid-cols-2">
                            <div><dt class="text-muted">API 地址</dt><dd class="break-all">{window.location.origin}/v1/chat/completions</dd></div>
                            <div><dt class="text-muted">授权有效期至</dt><dd>{shanghaiTime(selected.value.valid_until)}</dd></div>
                            <div><dt class="text-muted">数据发送至</dt><dd class="break-all">{selected.value.route.provider} / {selected.value.route.model} · {selected.value.route.destination}</dd></div>
                            <div><dt class="text-muted">测试文本</dt><dd>请回复 OK</dd></div>
                        </dl>}
                        {contextLoading.value && <p role="status">正在读取预算与费率…</p>}
                        {context.value && <div class="space-y-2 text-sm">
                            <p>当月可用预算：{formatMoney(context.value.remaining_amount)} {context.value.currency}；本次自动冻结估算：{formatMoney(context.value.reserve_per_call)} {context.value.currency}；最多输出 {context.value.max_tokens} Token。</p>
                            <p class="text-muted">可用预算为四层预算扣除已用及预占后的最小值，仅供参考；实际发送时重新校验。预占金额是管理员配置的保守值，费用按实际 Token 估算，不等于厂商账单。</p>
                            {insufficient.value && <p role="alert">当月可用预算不足以预占本次调用，请联系管理员调整预算或核对未决用量。</p>}
                        </div>}
                        <div class="flex items-center gap-3"><Button type="button" variant="secondary" disabled={!context.value || contextLoading.value || insufficient.value} onClick={() => { secret.value = null; confirmed.value = false; qrOpen.value = true; }}>飞书扫码验证测试 Key</Button>{secret.value && <Badge tone="success">本人 Key 已验证</Badge>}</div>
                        <label class="flex items-start gap-2 text-sm"><input type="checkbox" checked={confirmed.value} onChange={event => confirmed.value = (event.target as HTMLInputElement).checked} required />我确认发送上述测试文本，会产生真实调用、计入用量及费用；失败或超时也可能保留预占。</label>
                        <Button type="submit" busy={running.value} disabled={!secret.value || !context.value || contextLoading.value || insufficient.value || !confirmed.value}>发送测试请求</Button>
                    </fieldset>
                </form>}
                {qrOpen.value && <FeishuQrLogin returnTo="/api-keys" purpose="key_reveal" onVerified={proof => void verify(proof)} />}
            </>}
            {running.value && <p role="status">正在调用模型，请勿离开页面或重复发送…</p>}
            {invocationKey.value && <div class="space-y-2 text-sm"><p>本次幂等编号：<code>{invocationKey.value}</code>；耗时：{running.value ? '进行中' : `${elapsed.value} ms`}。</p><p>失败不代表未产生费用。请在“用量记录”核对结果，再决定是否发起新测试；本页面不会自动重试。每次新测试均需重新扫码验证。</p><a href="/usage" class="ui-button ui-button--secondary" aria-disabled={running.value} onClick={event => { if (running.value) event.preventDefault(); }}>查看用量记录</a></div>}
            {result.value && <section class="space-y-3 border border-line p-3" aria-label="测试调用结果">
                <Badge tone="success">调用成功</Badge><p class="whitespace-pre-wrap break-words text-sm">{result.value.choices[0]?.message.content}</p>
                <p class="text-sm">输入 / 输出 / 总 Token：{result.value.usage.prompt_tokens} / {result.value.usage.completion_tokens} / {result.value.usage.total_tokens}</p>
                <p class="text-sm">估算费用：{result.value.estimated_cost && result.value.currency ? `${result.value.estimated_cost} ${result.value.currency}` : '请在用量记录查看'}；结束原因：{result.value.choices[0]?.finish_reason}</p>
                <p class="text-xs text-muted">调用编号：{result.value.id}</p>
            </section>}
        </div>
    </Modal>;
}, { name: 'KeyTestModal', props: ['onClose'] });

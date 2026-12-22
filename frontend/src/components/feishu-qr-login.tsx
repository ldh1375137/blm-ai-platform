import { defineComponent, onBeforeUnmount, onMounted, ref } from 'vue';
import QRCode from 'qrcode';
import { api } from '../lib/api';
import { Button, ErrorNotice } from './ui';

export const FeishuQrLogin = defineComponent((props: { returnTo: string }) => {
    const busy = ref(false);
    const image = ref('');
    const userCode = ref('');
    const error = ref<unknown>(null);
    let controller: AbortController | undefined;
    let challengeId = '';
    let timer: number | undefined;
    let expiry: number | undefined;

    function stop() {
        controller?.abort();
        window.clearTimeout(timer);
        window.clearTimeout(expiry);
        image.value = '';
        userCode.value = '';
        if (challengeId) void api.feishuQrCancel(challengeId).catch(() => {});
        challengeId = '';
    }

    async function poll(request: AbortController) {
        try {
            const result = await api.feishuQrPoll(challengeId, request.signal);
            if (request.signal.aborted) return;
            if (result.status === 'complete') {
                challengeId = '';
                window.clearTimeout(expiry);
                window.location.assign(props.returnTo);
                return;
            }
            timer = window.setTimeout(() => void poll(request), (result.interval ?? 5) * 1000);
        } catch (failure) {
            if (!request.signal.aborted) { stop(); error.value = failure; }
        }
    }

    async function refresh() {
        stop();
        const request = new AbortController();
        controller = request;
        busy.value = true;
        error.value = null;
        try {
            const result = await api.feishuQrStart(props.returnTo, request.signal);
            if (request.signal.aborted) return;
            challengeId = result.challenge_id;
            expiry = window.setTimeout(() => {
                stop(); busy.value = false;
                error.value = '二维码已过期，请刷新后重新扫码。';
            }, result.expires_in * 1000);
            const data = await QRCode.toDataURL(result.verification_url, { width: 256, margin: 2, errorCorrectionLevel: 'M' });
            if (request.signal.aborted) return;
            image.value = data;
            userCode.value = result.user_code;
            timer = window.setTimeout(() => void poll(request), result.interval * 1000);
        } catch (failure) {
            if (!request.signal.aborted) { stop(); busy.value = false; error.value = failure; }
        } finally {
            if (!request.signal.aborted) busy.value = false;
        }
    }

    onMounted(() => void refresh());
    onBeforeUnmount(stop);
    return () => <section class="space-y-3 text-center" aria-label="飞书扫码登录">
        <p class="text-sm text-muted">使用手机飞书扫一扫，在手机上确认授权</p>
        <div class="feishu-qr-image" aria-live="polite" aria-busy={busy.value}>
            {image.value ? <img src={image.value} alt="飞书登录二维码" width="256" height="256" />
                : <span class="text-muted">{busy.value ? '正在生成二维码…' : '二维码暂不可用'}</span>}
        </div>
        {userCode.value && <p class="text-xs text-muted">请核对手机授权页面验证码：<strong>{userCode.value}</strong></p>}
        <ErrorNotice error={error.value} />
        <Button type="button" variant="secondary" busy={busy.value} onClick={() => void refresh()}>刷新二维码</Button>
        <p class="text-xs leading-6 text-muted">请使用本企业员工身份授权，确认后将自动进入中台。</p>
    </section>;
}, { name: 'FeishuQrLogin', props: ['returnTo'] });

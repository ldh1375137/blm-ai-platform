import { defineComponent, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import QRCode from 'qrcode';
import { LoaderCircle } from '@lucide/vue';
import { api } from '../lib/api';
import { notifySuccess } from './tips';
import { Button, ErrorNotice } from './ui';

export const FeishuQrLogin = defineComponent((props: { returnTo: string; purpose?: 'login' | 'key_reveal'; onVerified?: (proof: string) => void }) => {
    const busy = ref(false);
    const image = ref('');
    const userCode = ref('');
    const error = ref<unknown>(null);
    const verified = ref(false);
    const polling = ref(false);
    const loadingDialog = ref<HTMLDialogElement | null>(null);
    const qrArea = ref<HTMLDivElement | null>(null);
    let controller: AbortController | undefined;
    let challengeId = '';
    let timer: number | undefined;
    let expiry: number | undefined;

    watch([busy, polling, verified], () => {
        const dialog = loadingDialog.value;
        if (!dialog || !qrArea.value) return;
        if (busy.value || polling.value || verified.value) {
            if (!dialog.open) dialog.show();
            positionLoading();
        } else dialog.close();
    }, { flush: 'post' });

    function stop() {
        controller?.abort();
        window.clearTimeout(timer);
        window.clearTimeout(expiry);
        image.value = '';
        userCode.value = '';
        verified.value = false;
        polling.value = false;
        if (challengeId) void api.feishuQrCancel(challengeId).catch(() => {});
        challengeId = '';
    }

    async function poll(request: AbortController) {
        polling.value = true;
        try {
            const result = await api.feishuQrPoll(challengeId, request.signal);
            if (request.signal.aborted) return;
            if (result.status === 'complete') {
                verified.value = true;
                challengeId = '';
                window.clearTimeout(expiry);
                try { sessionStorage.setItem('blm:feishu-login', '1'); }
                catch { notifySuccess('登录成功'); }
                window.location.assign(props.returnTo);
                return;
            }
            if (result.status === 'verified' && result.proof) {
                verified.value = true;
                challengeId = '';
                window.clearTimeout(expiry);
                notifySuccess('身份验证成功');
                props.onVerified?.(result.proof);
                return;
            }
            timer = window.setTimeout(() => void poll(request), (result.interval ?? 5) * 1000);
        } catch (failure) {
            if (!request.signal.aborted) { stop(); error.value = failure; }
        } finally {
            if (!request.signal.aborted) polling.value = false;
        }
    }

    async function refresh() {
        stop();
        const request = new AbortController();
        controller = request;
        busy.value = true;
        error.value = null;
        try {
            const result = await api.feishuQrStart(props.returnTo, request.signal, props.purpose);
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

    function positionLoading() {
        if (!loadingDialog.value?.open || !qrArea.value) return;
        const bounds = qrArea.value.getBoundingClientRect();
        Object.assign(loadingDialog.value.style, { left: `${bounds.left}px`, top: `${bounds.top}px`, width: `${bounds.width}px`, height: `${bounds.height}px` });
    }

    onMounted(() => { window.addEventListener('resize', positionLoading); void refresh(); });
    onBeforeUnmount(() => { window.removeEventListener('resize', positionLoading); stop(); });
    return () => <section class="space-y-3 text-center" aria-label={props.purpose === 'key_reveal' ? '飞书扫码验证身份' : '飞书扫码登录'}>
        <dialog ref={loadingDialog} class={['feishu-qr-loading', { 'feishu-qr-loading--active': busy.value || polling.value || verified.value }]} aria-label="飞书授权处理中" tabindex={-1} onCancel={event => event.preventDefault()}>
            {(busy.value || polling.value || verified.value) && <div role="status" aria-live="polite" class="flex flex-col items-center gap-4">
                <LoaderCircle size={48} strokeWidth={1.5} class="animate-spin" aria-hidden="true" />
                <p>{busy.value ? '正在生成二维码…' : verified.value ? (props.purpose === 'key_reveal' ? '身份验证成功，正在读取个人 Key…' : '授权成功，正在进入中台…') : '正在等待飞书授权回调…'}</p>
            </div>}
        </dialog>
        <p class="text-sm text-muted">使用飞书扫码授权</p>
        <div ref={qrArea} class="feishu-qr-image" aria-live="polite" aria-busy={busy.value || polling.value || verified.value}>
            {image.value && !verified.value ? <img src={image.value} alt="飞书登录二维码" width="256" height="256" />
                : verified.value ? null
                : <span class="text-muted">{busy.value ? '正在生成二维码…' : '二维码暂不可用'}</span>}
        </div>
        {image.value && !verified.value && <p role="status" class="text-sm text-muted">请在飞书确认授权…</p>}
        {userCode.value && <p class="text-xs text-muted">请核对手机授权页面验证码：<strong>{userCode.value}</strong></p>}
        <ErrorNotice error={error.value} />
        <Button type="button" variant="secondary" busy={busy.value} disabled={verified.value} onClick={() => void refresh()}>刷新二维码</Button>
        <p class="text-xs leading-6 text-muted">{props.purpose === 'key_reveal' ? '请使用当前登录员工的飞书账号授权；验证后显示本人当前 Key。' : '请使用本企业员工身份授权，确认后将自动进入中台。'}</p>
    </section>;
}, { name: 'FeishuQrLogin', props: ['returnTo', 'purpose', 'onVerified'] });

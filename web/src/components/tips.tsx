import { CircleCheck, CircleX, X } from '@lucide/vue';
import { render } from 'vue';

type Tip = { text: string; failed: boolean; timer: number };
const tips: Tip[] = [];
let host: HTMLElement | undefined;

// Native modal dialogs make the rest of the document inert.
export function positionTips() {
    if (!host) return;
    const parent = Array.from(document.querySelectorAll('dialog.ui-modal[open]')).pop() ?? document.body;
    if (host.parentElement !== parent) parent.append(host);
    if (typeof host.showPopover === 'function' && !host.matches(':popover-open')) host.showPopover();
}

function dismiss(tip: Tip) {
    clearTimeout(tip.timer);
    const index = tips.indexOf(tip);
    if (index < 0) return;
    tips.splice(index, 1);
    draw();
}

function draw() {
    if (!tips.length) {
        if (host) {
            render(null, host);
            host.remove();
            host = undefined;
        }
        return;
    }
    if (!host) {
        host = document.createElement('div');
        host.className = 'ui-tips';
        host.setAttribute('popover', 'manual');
    }
    render(<>{tips.map(tip => {
        const Icon = tip.failed ? CircleX : CircleCheck;
        return <div key={tip.timer} class="ui-tip" role={tip.failed ? 'alert' : 'status'}>
            <Icon size={18} aria-hidden="true" />
            <span>{tip.text}</span>
            <button type="button" aria-label="关闭提示" onClick={() => dismiss(tip)}><X size={14} /></button>
        </div>;
    })}</>, host);
    positionTips();
}

function show(text: string, failed: boolean) {
    const existing = tips.find(item => item.text === text && item.failed === failed);
    if (existing) dismiss(existing);
    if (tips.length >= 3) dismiss(tips[0]);
    const tip = { text, failed, timer: 0 };
    tip.timer = window.setTimeout(() => dismiss(tip), failed ? 5000 : 3000);
    tips.push(tip);
    draw();
    return () => dismiss(tip);
}

export const notifySuccess = (text: string) => show(text, false);
export const notifyError = (text: string) => show(text, true);

import { RouterLink, type RouteLocationRaw } from 'vue-router';
import { EditorPage } from './editor-page';
import { Eye, EyeOff, LoaderCircle, X } from '@lucide/vue';
import { defineComponent, h, onBeforeUnmount, onMounted, ref, shallowRef, useId, watch, withDirectives } from 'vue';
import type { ButtonHTMLAttributes, InputHTMLAttributes, VNodeChild } from 'vue';
import { notifyError, positionTips } from './tips';
import { ApiError, errorMessage } from '../lib/api';
import { initialValue } from '../lib/forms';

export const Button = defineComponent((props: ButtonHTMLAttributes & {
    variant?: 'primary' | 'secondary' | 'ghost'; busy?: boolean;
}, { attrs, slots }) => () => <button {...attrs} disabled={props.disabled || props.busy} aria-busy={props.busy}
    class={['ui-button', `ui-button--${props.variant ?? 'primary'}`, attrs.class]}>
    {props.busy && <LoaderCircle size={16} class="animate-spin" aria-hidden="true" />}{slots.default?.()}
</button>, { name: 'Button', inheritAttrs: false, props: ['variant', 'busy', 'disabled'] });

export const DetailLink = defineComponent((props: ButtonHTMLAttributes & { to?: RouteLocationRaw }, { slots }) => () =>
    props.to && !props.disabled
        ? <RouterLink class="detail-link text-brand no-underline" to={props.to}>{slots.default?.()}</RouterLink>
        : <button type="button" class="cursor-pointer text-brand no-underline disabled:cursor-default disabled:text-muted"
            aria-haspopup={props.to ? undefined : 'dialog'} disabled={props.disabled}>{slots.default?.()}</button>,
{ name: 'DetailLink', props: ['disabled', 'to'] });

export const FilterActions = defineComponent((props: { disabled?: boolean }) => () =>
    <div class="system-filter-actions">
        <Button type="submit" disabled={props.disabled}>查询</Button>
        <Button type="reset" variant="secondary" disabled={props.disabled}>重置</Button>
    </div>,
{ name: 'FilterActions', props: ['disabled'] });

type FieldProps = InputHTMLAttributes & { label: string; hint?: string; defaultValue?: string | number };

export const Field = defineComponent((props: FieldProps, { attrs }) => {
    const generatedId = useId();
    return () => {
        const id = String(attrs.id || generatedId);
        const { class: className, ...inputAttrs } = attrs;
        return <div class={className}>
            <label for={id} class="ui-field-label">{props.label}</label>
            {withDirectives(<input {...inputAttrs} id={id} aria-describedby={props.hint ? `${id}-hint` : undefined}
                class="ui-input" />, [[initialValue, props.defaultValue]])}
            {props.hint && <p id={`${id}-hint`} class="ui-field-hint">{props.hint}</p>}
        </div>;
    };
}, { name: 'Field', inheritAttrs: false, props: ['label', 'hint', 'defaultValue'] });

export const PasswordField = defineComponent((props: Omit<FieldProps, 'type'>, { attrs }) => {
    const id = useId();
    const visible = ref(false);
    return () => <div class={attrs.class}>
        <label for={id} class="ui-field-label">{props.label}</label>
        <div class="ui-password">
            {withDirectives(<input {...attrs} id={id} type={visible.value ? 'text' : 'password'}
                aria-describedby={props.hint ? `${id}-hint` : undefined} class="ui-input" />,
                [[initialValue, props.defaultValue]])}
            <button type="button" onClick={() => { visible.value = !visible.value; }}
                aria-label={visible.value ? '隐藏密码' : '显示密码'} aria-pressed={visible.value}
                disabled={attrs.disabled as boolean | undefined} class="ui-password-toggle">
                {visible.value ? <EyeOff size={17} aria-hidden="true" /> : <Eye size={17} aria-hidden="true" />}
            </button>
        </div>
        {props.hint && <p id={`${id}-hint`} class="ui-field-hint">{props.hint}</p>}
    </div>;
}, { name: 'PasswordField', inheritAttrs: false, props: ['label', 'hint', 'defaultValue'] });

export const Modal = defineComponent((props: {
    title: string; onClose: () => void; busy?: boolean; error?: unknown; hideHeaderClose?: boolean; page?: boolean;
}, { slots, attrs }) => {
    if (props.page) return () => <EditorPage title={props.title} busy={props.busy} onClose={props.onClose}
        v-slots={{ default: () => <><ErrorNotice error={props.error} />{slots.default?.()}</>, footer: slots.footer }} />;
    const dialog = shallowRef<HTMLDialogElement | null>(null);
    const titleId = useId();
    onMounted(() => { dialog.value?.showModal(); positionTips(); });
    onBeforeUnmount(() => { dialog.value?.close(); positionTips(); });
    return () => <dialog ref={dialog} class={['ui-modal', attrs.class]} aria-labelledby={titleId} aria-busy={props.busy}
        onCancel={event => { event.preventDefault(); if (!props.busy) props.onClose(); }}>
        <header class="ui-modal-header"><h2 id={titleId}>{props.title}</h2>
            {!props.hideHeaderClose && <Button type="button" variant="ghost" disabled={props.busy} onClick={props.onClose} aria-label="关闭弹窗"><X size={16} /></Button>}
        </header>
        <div class="ui-modal-body"><ErrorNotice error={props.error} />{slots.default?.()}</div>
        <footer class="ui-modal-footer">{slots.footer?.() ?? <Button type="button" variant="secondary" disabled={props.busy} onClick={props.onClose}>关闭</Button>}</footer>
    </dialog>;
}, { name: 'Modal', inheritAttrs: false, props: ['title', 'onClose', 'busy', 'error', 'hideHeaderClose', 'page'] });

export const Badge = defineComponent((props: { tone?: 'neutral' | 'success' | 'warning' | 'info' | 'danger' }, { slots }) =>
    () => <span class={`ui-tag ui-tag--${props.tone ?? 'neutral'}`}>{slots.default?.()}</span>,
{ name: 'Badge', props: ['tone'] });

export const ErrorNotice = defineComponent((props: { error: unknown }) => {
    let clearError: (() => void) | undefined;
    watch(() => props.error, error => {
        clearError?.();
        if (!error) return;
        const text = typeof error === 'string' ? error : errorMessage(error);
        clearError = notifyError(error instanceof ApiError && error.requestId ? text + ' 请求标识：' + error.requestId : text);
    }, { immediate: true });
    return () => null;
}, { name: 'ErrorNotice', props: ['error'] });

export const PageHeader = defineComponent((props: {
    eyebrow: string; title: string; description?: string; action?: VNodeChild;
}) => () => <>
    <h1 class="sr-only">{props.title}</h1>
    {props.action && <div class="page-actions mb-3 flex flex-wrap items-center gap-3">{props.action}</div>}
</>, { name: 'PageHeader', props: ['eyebrow', 'title', 'description', 'action'] });

export const Panel = defineComponent((_props, { attrs, slots }) =>
    () => <section {...attrs} class={['ui-panel', attrs.class]}>{slots.default?.()}</section>,
{ name: 'Panel', inheritAttrs: false });

// 原生增强下拉框通过独立选中值容器省略长文本，普通下拉框忽略此按钮
export const SelectValue = defineComponent(() => () => <button type="button">{h('selectedcontent')}</button>,
{ name: 'SelectValue' });

import { Eye, EyeOff, LoaderCircle, TriangleAlert, X } from 'lucide-react';
import { useEffect, useId, useRef, useState } from 'react';
import type { ButtonHTMLAttributes, InputHTMLAttributes, ReactNode } from 'react';

import { ApiError, errorMessage } from '../lib/api';

export function Button({ variant = 'primary', busy = false, className = '', children, disabled, ...props }:
    ButtonHTMLAttributes<HTMLButtonElement> & { variant?: 'primary' | 'secondary' | 'ghost'; busy?: boolean }) {
    return <button {...props} disabled={disabled || busy} aria-busy={busy}
        className={`ui-button ui-button--${variant} ${className}`}>
        {busy && <LoaderCircle size={16} className="animate-spin" aria-hidden="true" />}{children}
    </button>;
}

export function Field({ label, hint, className = '', ...props }:
    InputHTMLAttributes<HTMLInputElement> & { label: string; hint?: string }) {
    const generatedId = useId();
    const id = props.id || generatedId;
    return <div className={className}>
        <label htmlFor={id} className="ui-field-label">{label}</label>
        <input {...props} id={id} aria-describedby={hint ? `${id}-hint` : undefined}
            className="ui-input" />
        {hint && <p id={`${id}-hint`} className="ui-field-hint">{hint}</p>}
    </div>;
}

export function PasswordField({ label, hint, ...props }: Omit<InputHTMLAttributes<HTMLInputElement>, 'type'> & {
    label: string; hint?: string;
}) {
    const id = useId();
    const [visible, setVisible] = useState(false);
    return <div>
        <label htmlFor={id} className="ui-field-label">{label}</label>
        <div className="ui-password">
            <input {...props} id={id} type={visible ? 'text' : 'password'}
                aria-describedby={hint ? `${id}-hint` : undefined}
                className="ui-input" />
            <button type="button" onClick={() => setVisible(!visible)} aria-label={visible ? '隐藏密码' : '显示密码'}
                aria-pressed={visible} disabled={props.disabled} className="ui-password-toggle">
                {visible ? <EyeOff size={17} aria-hidden="true" /> : <Eye size={17} aria-hidden="true" />}
            </button>
        </div>
        {hint && <p id={`${id}-hint`} className="ui-field-hint">{hint}</p>}
    </div>;
}

export function Modal({ title, children, onClose, busy = false, error }: {
    title: string; children: ReactNode; onClose: () => void; busy?: boolean; error?: unknown;
}) {
    const dialog = useRef<HTMLDialogElement>(null);
    const titleId = useId();
    useEffect(() => {
        const element = dialog.current;
        element?.showModal();
        return () => element?.close();
    }, []);
    return <dialog ref={dialog} className="ui-modal" aria-labelledby={titleId} aria-busy={busy}
        onCancel={event => { event.preventDefault(); if (!busy) onClose(); }}>
        <header className="ui-modal-header"><h2 id={titleId}>{title}</h2>
            <Button type="button" variant="ghost" disabled={busy} onClick={onClose} aria-label="关闭弹窗"><X size={16} /></Button>
        </header>
        <div className="ui-modal-body"><ErrorNotice error={error} />{children}</div>
        <footer className="ui-modal-footer"><Button type="button" variant="secondary" disabled={busy} onClick={onClose}>关闭</Button></footer>
    </dialog>;
}

export function Badge({ children, tone = 'neutral' }: { children: ReactNode; tone?: 'neutral' | 'success' | 'warning' }) {
    return <span className={`ui-tag ui-tag--${tone}`}>{children}</span>;
}

export function ErrorNotice({ error }: { error: unknown }) {
    if (!error) return null;
    return <div role="alert" className="ui-error">
        <TriangleAlert size={17} className="mt-0.5 shrink-0" aria-hidden="true" />
        <div className="min-w-0"><p>{typeof error === 'string' ? error : errorMessage(error)}</p>
            {error instanceof ApiError && error.requestId && <p className="mt-1 break-all font-mono text-xs opacity-70">请求标识：{error.requestId}</p>}
        </div>
    </div>;
}

export function PageHeader({ title, description, action }: {
    eyebrow: string; title: string; description: string; action?: ReactNode;
}) {
    return <div className="page-header">
        <div><h1>{title}</h1>
            <p>{description}</p>
        </div>{action}
    </div>;
}

export function Panel({ children, className = '' }: { children: ReactNode; className?: string }) {
    return <section className={`ui-panel ${className}`}>{children}</section>;
}

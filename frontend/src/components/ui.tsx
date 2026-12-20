import { Eye, EyeOff, LoaderCircle, TriangleAlert } from 'lucide-react';
import { useId, useState } from 'react';
import type { ButtonHTMLAttributes, InputHTMLAttributes, ReactNode } from 'react';

import { ApiError, errorMessage } from '../lib/api';

export function Button({ variant = 'primary', busy = false, className = '', children, disabled, ...props }:
    ButtonHTMLAttributes<HTMLButtonElement> & { variant?: 'primary' | 'secondary' | 'ghost'; busy?: boolean }) {
    const variants = {
        primary: 'border-brand bg-brand text-white hover:bg-brand-dark shadow-sm',
        secondary: 'border-line bg-white text-ink hover:bg-surface',
        ghost: 'border-transparent bg-transparent text-muted hover:bg-surface hover:text-ink',
    };
    return <button {...props} disabled={disabled || busy} aria-busy={busy}
        className={`inline-flex min-h-10 items-center justify-center gap-2 rounded-lg border px-4 py-2 text-sm font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-50 ${variants[variant]} ${className}`}>
        {busy && <LoaderCircle size={16} className="animate-spin" aria-hidden="true" />}{children}
    </button>;
}

export function Field({ label, hint, className = '', ...props }:
    InputHTMLAttributes<HTMLInputElement> & { label: string; hint?: string }) {
    const generatedId = useId();
    const id = props.id || generatedId;
    return <div className={className}>
        <label htmlFor={id} className="mb-2 block text-sm font-medium text-ink">{label}</label>
        <input {...props} id={id} aria-describedby={hint ? `${id}-hint` : undefined}
            className="min-h-11 w-full rounded-lg border border-line bg-white px-3.5 py-2.5 text-sm text-ink outline-none transition focus:border-brand focus:ring-3 focus:ring-brand/10 disabled:bg-surface" />
        {hint && <p id={`${id}-hint`} className="mt-2 text-xs leading-5 text-muted">{hint}</p>}
    </div>;
}

export function PasswordField({ label, hint, ...props }: Omit<InputHTMLAttributes<HTMLInputElement>, 'type'> & {
    label: string; hint?: string;
}) {
    const id = useId();
    const [visible, setVisible] = useState(false);
    return <div>
        <label htmlFor={id} className="mb-2 block text-sm font-medium text-ink">{label}</label>
        <div className="relative">
            <input {...props} id={id} type={visible ? 'text' : 'password'}
                aria-describedby={hint ? `${id}-hint` : undefined}
                className="min-h-11 w-full rounded-lg border border-line bg-white py-2.5 pr-12 pl-3.5 text-sm outline-none transition focus:border-brand focus:ring-3 focus:ring-brand/10 disabled:bg-surface" />
            <button type="button" onClick={() => setVisible(!visible)} aria-label={visible ? '隐藏密码' : '显示密码'}
                aria-pressed={visible} className="absolute top-0 right-0 flex h-full w-11 items-center justify-center rounded-r-lg text-muted hover:text-ink">
                {visible ? <EyeOff size={17} aria-hidden="true" /> : <Eye size={17} aria-hidden="true" />}
            </button>
        </div>
        {hint && <p id={`${id}-hint`} className="mt-2 text-xs leading-5 text-muted">{hint}</p>}
    </div>;
}

export function Badge({ children, tone = 'neutral' }: { children: ReactNode; tone?: 'neutral' | 'success' | 'warning' }) {
    const tones = { neutral: 'bg-surface text-muted', success: 'bg-brand-soft text-brand', warning: 'bg-amber-50 text-amber-700' };
    return <span className={`inline-flex items-center gap-1.5 rounded-md px-2 py-1 text-xs font-medium ${tones[tone]}`}>{children}</span>;
}

export function ErrorNotice({ error }: { error: unknown }) {
    if (!error) return null;
    return <div role="alert" className="flex gap-3 rounded-lg border border-red-100 bg-red-50 p-3.5 text-sm text-red-800">
        <TriangleAlert size={17} className="mt-0.5 shrink-0" aria-hidden="true" />
        <div className="min-w-0"><p>{typeof error === 'string' ? error : errorMessage(error)}</p>
            {error instanceof ApiError && error.requestId && <p className="mt-1 break-all font-mono text-xs opacity-70">请求标识：{error.requestId}</p>}
        </div>
    </div>;
}

export function PageHeader({ eyebrow, title, description, action }: {
    eyebrow: string; title: string; description: string; action?: ReactNode;
}) {
    return <div className="mb-8 flex flex-wrap items-end justify-between gap-4">
        <div><p className="mb-2 text-xs font-medium tracking-[0.14em] text-muted uppercase">{eyebrow}</p>
            <h1 className="text-2xl font-semibold tracking-tight text-ink sm:text-[28px]">{title}</h1>
            <p className="mt-2 text-sm leading-6 text-muted">{description}</p>
        </div>{action}
    </div>;
}

export function Panel({ children, className = '' }: { children: ReactNode; className?: string }) {
    return <section className={`rounded-xl border border-line bg-white ${className}`}>{children}</section>;
}

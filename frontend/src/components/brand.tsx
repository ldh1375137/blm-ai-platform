export function Brand({ inverted = false }: { inverted?: boolean }) {
    return <div className={`flex items-center gap-3 ${inverted ? 'text-white' : 'text-ink'}`}>
        <div className={`relative flex h-9 w-9 items-center justify-center rounded-[11px] text-xl font-bold ${inverted ? 'bg-white/12' : 'bg-ink text-white'}`}>
            B<span className="absolute top-1 right-1 h-1.5 w-1.5 rounded-full bg-lime" />
        </div>
        <span className="text-[19px] font-semibold tracking-tight">BLM <span className={inverted ? 'text-white/50' : 'text-muted'}>AI</span></span>
    </div>;
}

export function Orbit({ className = '' }: { className?: string }) {
    return <svg viewBox="0 0 480 480" fill="none" aria-hidden="true" className={className}>
        <circle cx="240" cy="240" r="196" stroke="currentColor" strokeOpacity=".1" />
        <circle cx="240" cy="240" r="148" stroke="currentColor" strokeOpacity=".16" />
        <circle cx="240" cy="240" r="98" stroke="currentColor" strokeOpacity=".22" />
        <ellipse cx="240" cy="240" rx="220" ry="76" stroke="currentColor" strokeOpacity=".3" transform="rotate(-38 240 240)" />
        <path d="M240 157v166m-83-83h166" stroke="currentColor" strokeOpacity=".16" />
        <path d="m240 194 38 23v46l-38 23-38-23v-46l38-23Z" fill="currentColor" fillOpacity=".07" stroke="currentColor" strokeOpacity=".6" />
        <path d="m202 217 38 23 38-23m-38 23v46" stroke="currentColor" strokeOpacity=".6" />
        <circle cx="80" cy="323" r="6" fill="#b6e3b0" />
        <circle cx="369" cy="94" r="4" fill="#b6e3b0" />
        <circle cx="330" cy="278" r="5" fill="currentColor" fillOpacity=".7" />
        <circle cx="122" cy="152" r="3" fill="currentColor" fillOpacity=".4" />
    </svg>;
}

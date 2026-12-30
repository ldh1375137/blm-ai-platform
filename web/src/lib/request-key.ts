export function requestKey(): string {
    if (typeof crypto.randomUUID === 'function') return crypto.randomUUID();
    // HTTP 局域网页面使用同样的安全随机源生成 UUID，兼容不提供 randomUUID 的浏览器上下文
    const bytes = crypto.getRandomValues(new Uint8Array(16));
    bytes[6] = (bytes[6] & 0x0f) | 0x40;
    bytes[8] = (bytes[8] & 0x3f) | 0x80;
    const hex = Array.from(bytes, value => value.toString(16).padStart(2, '0')).join('');
    return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}

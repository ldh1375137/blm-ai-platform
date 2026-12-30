import assert from 'node:assert/strict';
import { randomFillSync } from 'node:crypto';
import { test } from 'node:test';
import { requestKey } from '../src/lib/request-key.ts';

test('native UUID generation keeps the browser behavior', () => {
    const descriptor = Object.getOwnPropertyDescriptor(globalThis, 'crypto');
    const expected = '03881ffd-8551-43f8-b50b-913f82b96749';
    try {
        Object.defineProperty(globalThis, 'crypto', { configurable: true, value: { randomUUID: () => expected } });
        assert.equal(requestKey(), expected);
    } finally { Object.defineProperty(globalThis, 'crypto', descriptor); }
});

test('HTTP contexts without randomUUID produce distinct valid UUID v4 command identifiers', () => {
    const descriptor = Object.getOwnPropertyDescriptor(globalThis, 'crypto');
    try {
        Object.defineProperty(globalThis, 'crypto', { configurable: true,
            value: { getRandomValues: bytes => randomFillSync(bytes) } });
        const keys = Array.from({ length: 100 }, () => requestKey());
        for (const key of keys) assert.match(key, /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/);
        assert.equal(new Set(keys).size, keys.length);
    } finally { Object.defineProperty(globalThis, 'crypto', descriptor); }
});

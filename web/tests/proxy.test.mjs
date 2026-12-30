import assert from 'node:assert/strict';
import { createServer as createHttpServer } from 'node:http';
import { after, before, test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { createServer } from 'vite';

const upstreams = [];
const previousEnvironment = {};
let vite;
let origin;

before(async () => {
    for (const name of ['auth', 'platform', 'mcp', 'business']) {
        const server = createHttpServer(async (request, response) => {
            const chunks = [];
            for await (const chunk of request) chunks.push(chunk);
            response.setHeader('Content-Type', 'application/json');
            response.end(JSON.stringify({
                service: name, url: request.url, method: request.method,
                host: request.headers.host, origin: request.headers.origin,
                authorization: request.headers.authorization, idempotency: request.headers['idempotency-key'],
                requestedWith: request.headers['x-requested-with'],
                body: Buffer.concat(chunks).toString(),
            }));
        });
        await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
        upstreams.push(server);
        const key = `BLM_${name.toUpperCase()}_TARGET`;
        previousEnvironment[key] = process.env[key];
        process.env[key] = `http://127.0.0.1:${server.address().port}`;
    }
    vite = await createServer({
        configFile: fileURLToPath(new URL('../vite.config.ts', import.meta.url)),
        logLevel: 'silent',
        server: { host: '127.0.0.1', port: 0, strictPort: false, watch: null },
    });
    await vite.listen();
    origin = `http://127.0.0.1:${vite.httpServer.address().port}`;
});

after(async () => {
    await vite?.close();
    await Promise.all(upstreams.map((server) => new Promise((resolve) => server.close(resolve))));
    for (const [key, value] of Object.entries(previousEnvironment)) {
        if (value === undefined) delete process.env[key];
        else process.env[key] = value;
    }
});

for (const path of [
    '/api/v1/agents?page=1',
    '/api/v1/agents/options',
    '/api/v1/agents/123/versions',
    '/v1/models',
    '/v1/chat/completions',
    '/v1/responses',
    '/api/v1/virtual-key',
    '/api/v1/virtual-key/revoke',
    '/api/v1/virtual-key/reveal',
    '/api/v1/budget-currency',
    '/api/v1/chat/models',
    '/api/v1/chat/conversations',
    '/api/v1/chat/conversations/123/runs',
    '/api/v1/chat/runs/456/events',
    '/api/v1/mcp/servers',
    '/api/v1/mcp/servers/10/delete-preview',
    '/api/v1/mcp/tools',
    '/api/v1/mcp/calls?page=2',
    '/api/v1/mcp/audits?page=1',
    '/api/v1/mcp/tools/11/calls/11111111-1111-4111-8111-111111111111',
    '/api/v1/department/model-usage?page=1',
    '/api/v1/department/model-usage/trend?days=30&currency=USD',
    '/api/v1/admin/virtual-keys?page=1&status=active&user_id=201&public_id=abc',
    '/api/v1/model-usage?page=1',
    '/api/v1/admin/virtual-keys?page=1',
    '/api/v1/admin/virtual-keys/123/revoke',
    '/api/v1/admin/invocation-budgets?page=1',
    '/api/v1/admin/invocation-prices?page=1',
    '/api/v1/admin/invocation-prices/123',
    '/api/v1/admin/model-usage?page=1',
    '/api/v1/admin/model-usage/trend?days=7&currency=CNY',
    '/api/v1/admin/model-usage/123/reconcile',
    '/api/v1/model-catalog?page=1&page_size=20',
    '/api/v1/model-applications?page=1',
    '/api/v1/model-grants?status=active',
    '/api/v1/admin/model-products?page=1',
    '/api/v1/admin/model-deployments?page=1',
    '/api/v1/admin/company-model-budgets?page=1',
    '/api/v1/admin/model-applications?page=1',
    '/api/v1/admin/model-grants?page=1',
    '/api/v1/model-applications/123',
    '/api/v1/admin/model-applications/123',
]) {
    test(`platform proxy preserves ${path}`, async () => {
        const response = await fetch(origin + path);
        assert.equal(response.status, 200);
        const data = await response.json();
        assert.equal(data.service, 'platform');
        assert.equal(data.url, path);
    });
}

test('identity APIs still use auth service', async () => {
    const data = await (await fetch(`${origin}/api/v1/me`)).json();
    assert.equal(data.service, 'auth');
});

test('MCP call uses platform proxy and preserves same-origin payload', async () => {
    const body = JSON.stringify({ request_key: '11111111-1111-4111-8111-111111111111', arguments: { query: 'fixture' } });
    const response = await fetch(origin + '/api/v1/mcp/tools/11/call', { method: 'POST', body,
        headers: { Origin: origin, 'Content-Type': 'application/json', 'X-Requested-With': 'XMLHttpRequest' } });
    const data = await response.json();
    assert.equal(data.service, 'platform');
    assert.equal(data.url, '/api/v1/mcp/tools/11/call');
    assert.equal(data.body, body);
    assert.equal(data.requestedWith, 'XMLHttpRequest');
});

for (const service of ['auth', 'platform', 'mcp', 'business']) {
    test(`${service} readiness proxy rewrites path`, async () => {
        const data = await (await fetch(`${origin}/services/${service}/readyz`)).json();
        assert.equal(data.service, service);
        assert.equal(data.url, '/readyz');
    });
}

test('application POST preserves same-origin headers and JSON payload', async () => {
    const body = JSON.stringify({ reason: 'proxy regression fixture' });
    const response = await fetch(`${origin}/api/v1/model-applications`, {
        method: 'POST', body,
        headers: { Origin: origin, 'Content-Type': 'application/json', 'X-Requested-With': 'XMLHttpRequest' },
    });
    const data = await response.json();
    assert.equal(data.service, 'platform');
    assert.equal(data.method, 'POST');
    assert.equal(data.host, new URL(origin).host);
    assert.equal(data.origin, origin);
    assert.equal(data.requestedWith, 'XMLHttpRequest');
    assert.equal(data.body, body);
});

test('employee model proxy preserves bearer, idempotency and JSON without browser session', async () => {
    const payload = JSON.stringify({ model: 'fixture-chat', messages: [{ role: 'user', content: 'synthetic text' }], max_tokens: 16 });
    const response = await fetch(origin + '/v1/chat/completions', {
        method: 'POST', body: payload,
        headers: { Authorization: 'Bearer fixture-only', 'Idempotency-Key': '11111111-1111-4111-8111-111111111111', 'Content-Type': 'application/json' },
    });
    const data = await response.json();
    assert.equal(data.service, 'platform');
    assert.equal(data.url, '/v1/chat/completions');
    assert.equal(data.authorization, 'Bearer fixture-only');
    assert.equal(data.idempotency, '11111111-1111-4111-8111-111111111111');
    assert.equal(data.body, payload);
});

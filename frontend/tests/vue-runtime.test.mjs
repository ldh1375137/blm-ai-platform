import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { existsSync } from 'node:fs';
import { mkdtemp, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { after, before, test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { createServer } from 'vite';

const user = { id: '101', username: 'vue_fixture', display_name: '测试员工', admin: true,
    department_id: '10', role_ids: [4], managed_department_ids: [],
    permissions: ['department:read', 'role:assign', 'system:role:manage', 'system:menu:manage', 'system:dict:manage'] };
const menus = [['1', '/', '工作台'], ['2', '/organization', '部门管理'], ['3', '/roles', '角色管理'], ['4', '/menus', '菜单管理'], ['5', '/accounts', '用户管理']]
    .map(([id, path, name]) => ({ id, parent_id: '0', path, name, kind: 2, icon: 'menu', sort_order: 0, visible: 1, status: 1, version: 1 }));
const role = { id: 5, name: '测试角色', code: 'fixture', remark: '', status: 0, version: 1,
    builtin: false, permissions: ['department:read'], menu_ids: ['2'] };
let signedIn = false;
let department = { id: '10', name: '测试部门', status: 0, version: 3, parent_id: '0', parent_outside_scope: false };
let directorySynced = false;
let directorySyncFailed = false;
let syncRequests = 0;
let savedMenu;
let loginReturnTo;
let authorizeFailed = false;
let qrExpires = 30;
let qrComplete = false;
let qrReturnTo;
let qrStarts = 0;
let qrCancels = 0;
let qrPurpose = 'login';
let applicationFailure = false;
const businessRequests = [];
const fixtureKey = { id: '700', public_id: 'a'.repeat(32), status: 'active', valid_until: '2027-01-01T00:00:00Z', scope: 'models:invoke', retrievable: true };
const unknownRequests = [];
const runtimeErrors = [];
let vite, browser, socket, profile, origin;
let sequence = 0;
const pending = new Map();

function command(method, params = {}) {
    return new Promise((resolve, reject) => {
        const id = ++sequence;
        const timeout = setTimeout(() => { pending.delete(id); reject(new Error(`CDP timeout: ${method}`)); }, 15000);
        pending.set(id, { resolve, reject, timeout });
        socket.send(JSON.stringify({ id, method, params }));
    });
}

async function evaluate(expression) {
    const result = await command('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true });
    if (result.exceptionDetails) throw new Error(result.exceptionDetails.exception?.description ?? result.exceptionDetails.text);
    return result.result.value;
}

async function waitFor(expression) {
    const deadline = Date.now() + 12000;
    while (Date.now() < deadline) {
        if (await evaluate(expression)) return;
        await new Promise(resolve => setTimeout(resolve, 50));
    }
    throw new Error(`Browser condition timed out: ${expression}\n${await evaluate('document.body.innerText')}`);
}

async function navigate(path, text) {
    await command('Page.navigate', { url: origin + path });
    await waitFor(`location.pathname === ${JSON.stringify(path)} && document.body.innerText.includes(${JSON.stringify(text)})`);
}

async function click(text, scope = 'document') {
    await evaluate(`(() => { const button = [...${scope}.querySelectorAll('button')].find(el => el.textContent.trim() === ${JSON.stringify(text)}); if (!button || button.disabled) throw new Error('Button unavailable: ' + ${JSON.stringify(text)}); button.click(); })()`);
}

async function fill(selector, value) {
    await evaluate(`(() => { const input = document.querySelector(${JSON.stringify(selector)}); input.value = ${JSON.stringify(value)}; input.dispatchEvent(new Event('input', { bubbles: true })); })()`);
}

before(async () => {
    profile = await mkdtemp(join(tmpdir(), 'blm-vue-test-'));
    vite = await createServer({
        configFile: fileURLToPath(new URL('../vite.config.ts', import.meta.url)), logLevel: 'silent',
        cacheDir: join(profile, 'vite-cache'),
        server: { host: '127.0.0.1', port: 0, strictPort: false, watch: null },
        plugins: [{ name: 'isolated-vue-runtime-fixtures', enforce: 'pre', configureServer(server) {
            server.middlewares.use(async (request, response, next) => {
                if (!/^\/(api|v1|services)\//.test(request.url)) return next();
                const path = new URL(request.url, 'http://fixture').pathname;
                const chunks = [];
                for await (const chunk of request) chunks.push(chunk);
                const body = chunks.length ? JSON.parse(Buffer.concat(chunks).toString()) : undefined;
                let status = 200, data;
                if (/model-|virtual-key/.test(path)) businessRequests.push({ path, method: request.method, search: new URL(request.url, 'http://fixture').search, body });
                if (path === '/api/v1/me') { status = signedIn ? 200 : 401; data = signedIn ? user : { error: { code: 'login_required', message: '请登录' } }; }
                else if (path === '/api/v1/auth/local/login') { signedIn = true; data = user; }
                else if (path === '/api/v1/auth/feishu/qr/start') {
                    qrStarts++;
                    qrReturnTo = body.return_to;
                    qrPurpose = body.purpose ?? 'login';
                    if (authorizeFailed) { status = 503; data = { error: { code: 'feishu_unavailable', message: '飞书授权暂不可用，请重试' } }; }
                    else data = { challenge_id: 'fixture-qr-' + qrStarts, verification_url: 'https://accounts.feishu.cn/oauth/verify?user_code=TEST-CODE',
                        user_code: 'TEST-CODE', expires_in: qrExpires, interval: 1 };
                }
                else if (path === '/api/v1/auth/feishu/qr/poll') {
                    if (qrComplete && qrPurpose === 'key_reveal') data = { status: 'verified', proof: 'fixture-proof-'.padEnd(43, 'a') };
                    else if (qrComplete) { signedIn = true; data = { status: 'complete', return_to: qrReturnTo }; }
                    else data = { status: 'pending', interval: 1 };
                }
                else if (path === '/api/v1/auth/feishu/qr/cancel') { qrCancels++; data = { status: 'cancelled' }; }
                else if (path === '/api/v1/auth/feishu/authorize') {
                    if (authorizeFailed) { status = 503; data = { error: { code: 'feishu_unavailable', message: '飞书授权暂不可用，请重试' } }; }
                    else { signedIn = true; loginReturnTo = body.return_to; data = { url: origin + body.return_to }; }
                }
                else if (path === '/api/v1/users') data = { items: [{ ...user, status: 2, version: 0, department_ids: ['10', '11'] }], total: 1, page: 1, page_size: 20 };
                else if (path === '/api/v1/roles') data = [{ ...role, data_scope: 'self' }];
                else if (path === '/api/v1/system/navigation' || path === '/api/v1/system/menus' && request.method === 'GET') data = menus;
                else if (path === '/api/v1/system/catalog') data = { routes: Object.fromEntries(menus.map(menu => [menu.path, menu.name])), icons: ['menu'], permissions: [{ code: 'department:read', name: '部门管理', admin_only: false }] };
                else if (path === '/api/v1/system/roles') data = [role];
                else if (path === '/api/v1/departments') data = [department, ...(directorySynced ? [
                    { id: '11', name: '测试下级部门', status: 1, version: 1, parent_id: '10', parent_outside_scope: false },
                ] : [])];
                else if (path === '/api/v1/auth/feishu/directory/sync' && request.method === 'POST') {
                    syncRequests++;
                    if (directorySyncFailed) { status = 502; data = { error: { code: 'feishu_department_permission_denied', message: '请开通部门组织架构读取权限' } }; }
                    else { directorySynced = true; data = { departments: 2, users: 3, created_users: 1, updated_users: 1,
                        disabled_users: 0, skipped_users: 1, missing_users: 1, missing_departments: 0, outside_parent_departments: 0 }; }
                }
                else if (path === '/api/v1/system/menus' && request.method === 'POST') { savedMenu = body; data = { id: '99' }; }
                else if (path === '/api/v1/model-catalog') data = { items: [{ id: '501', code: 'fixture-chat', name: '隔离模型', available: true, route: { id: '601', version: 1, provider: 'fixture', model: 'fixture-chat', destination: 'https://fixture.invalid', data_policy: '合成文本', fallback: '无' } }], total: 1 };
                else if (path === '/api/v1/model-applications' && request.method === 'POST') {
                    status = applicationFailure ? 401 : 201;
                    data = applicationFailure ? { error: { code: 'request_validation_failed', message: '合成申请校验错误' } } : { id: '701' };
                }
                else if (/^\/api\/v1\/(admin\/|department\/)?(model-applications|model-grants|model-usage)$/.test(path)) data = { items: [], total: 0 };
                else if (path === '/api/v1/virtual-key') data = { version: 1, key: fixtureKey };
                else if (path === '/api/v1/virtual-key/reveal') data = { secret: 'synthetic-revealed-key' };
                else if (path === '/api/v1/admin/virtual-keys') data = { items: [{ user_id: '201', version: 1, key: fixtureKey, employee: { display_name: '合成员工', username: 'employee201', status: 1, department_name: '合成部门' }, created_at: '2026-12-22T01:00:00Z', last_used_at: null }], total: 1 };
                else if (path === '/api/v1/admin/virtual-keys/201/revoke') { fixtureKey.status = 'revoked'; data = { status: 'revoked' }; }
                else { unknownRequests.push(`${request.method} ${path}`); status = 501; data = { error: { code: 'unexpected_test_request', message: '未配置的测试接口' } }; }
                response.writeHead(status, { 'Content-Type': 'application/json' });
                response.end(status === 204 ? undefined : JSON.stringify(data));
            });
        } }],
    });
    await vite.listen();
    origin = `http://127.0.0.1:${vite.httpServer.address().port}`;
    const executable = [process.env.BLM_TEST_BROWSER, 'C:/Program Files/Google/Chrome/Application/chrome.exe',
        'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe', '/usr/bin/google-chrome', '/usr/bin/chromium'].find(path => path && existsSync(path));
    assert.ok(executable, 'Install Chrome/Edge or set BLM_TEST_BROWSER to its executable');
    browser = spawn(executable, ['--headless=new', '--remote-debugging-port=0', '--remote-debugging-address=127.0.0.1',
        '--no-first-run', '--no-default-browser-check', '--disable-gpu', `--user-data-dir=${profile}`, 'about:blank'], { windowsHide: true, stdio: ['ignore', 'ignore', 'pipe'] });
    const debugOrigin = await new Promise((resolve, reject) => {
        let output = '';
        const timeout = setTimeout(() => reject(new Error('Browser startup timeout')), 15000);
        browser.once('error', error => { clearTimeout(timeout); reject(error); });
        browser.stderr.on('data', chunk => {
            output += chunk;
            const match = output.match(/DevTools listening on ws:\/\/(127\.0\.0\.1:\d+)/);
            if (match) { clearTimeout(timeout); resolve(`http://${match[1]}`); }
        });
    });
    const pages = await fetch(debugOrigin + '/json/list').then(response => response.json());
    socket = new WebSocket(pages.find(page => page.type === 'page').webSocketDebuggerUrl);
    await new Promise((resolve, reject) => { socket.addEventListener('open', resolve, { once: true }); socket.addEventListener('error', reject, { once: true }); });
    socket.addEventListener('message', event => {
        const message = JSON.parse(event.data);
        if (message.method === 'Runtime.exceptionThrown') runtimeErrors.push(message.params.exceptionDetails.exception?.description ?? message.params.exceptionDetails.text);
        const work = pending.get(message.id);
        if (!work) return;
        pending.delete(message.id); clearTimeout(work.timeout);
        if (message.error) work.reject(new Error(message.error.message)); else work.resolve(message.result);
    });
    await command('Page.enable');
    await command('Runtime.enable');
}, { timeout: 45000 });

after(async () => {
    socket?.close();
    if (browser && browser.exitCode === null) {
        const exited = new Promise(resolve => browser.once('exit', resolve));
        browser.kill();
        await exited;
    }
    await vite?.close();
    if (profile?.startsWith(join(tmpdir(), 'blm-vue-test-'))) await rm(profile, { recursive: true, force: true, maxRetries: 10, retryDelay: 100 });
});

test('Feishu permission errors explain the action and unknown errors stay sanitized', async () => {
    await command('Page.navigate', { url: origin + '/login?feishu_error=feishu_permission_denied' });
    await waitFor("document.body.innerText.includes('飞书应用尚未开通通讯录读取权限')");
    assert.equal(await evaluate('document.querySelectorAll("input[type=password], input[name=username]").length'), 2);
    await command('Page.navigate', { url: origin + '/login?feishu_error=synthetic-private-body' });
    await waitFor("document.body.innerText.includes('飞书登录未完成')");
    assert.equal(await evaluate("document.body.innerText.includes('synthetic-private-body')"), false);
    await command('Page.navigate', { url: origin + '/login?feishu_error=__proto__' });
    await waitFor("document.body.innerText.includes('飞书登录未完成')");
});

test('Inline Feishu QR is rendered locally and switching to password cancels the challenge', async () => {
    await navigate('/login', '飞书扫码登录');
    const cancelled = qrCancels;
    await click('飞书扫码登录');
    await waitFor("!!document.querySelector('img[alt=\"飞书登录二维码\"]')");
    assert.equal(await evaluate("location.pathname === '/login' && document.querySelector('img[alt=\"飞书登录二维码\"]').src.startsWith('data:image/png')"), true);
    assert.equal(await evaluate("document.body.innerText.includes('TEST-CODE')"), true);
    assert.equal(await evaluate("document.querySelectorAll('iframe').length"), 0);
    await click('返回账号密码登录');
    await waitFor("!!document.querySelector('input[type=password]') && !document.querySelector('img[alt=\"飞书登录二维码\"]')");
    const deadline = Date.now() + 5000;
    while (qrCancels === cancelled && Date.now() < deadline) await new Promise(resolve => setTimeout(resolve, 20));
    assert.ok(qrCancels > cancelled, 'Switching login mode must cancel the server challenge');
});

test('Expired inline QR stops displaying the code and supports manual refresh', async () => {
    qrExpires = 1;
    const starts = qrStarts;
    try {
        await click('飞书扫码登录');
        await waitFor("document.body.innerText.includes('二维码已过期')");
        assert.equal(await evaluate("!!document.querySelector('img[alt=\"飞书登录二维码\"]')"), false);
        qrExpires = 30;
        await click('刷新二维码');
        await waitFor("!!document.querySelector('img[alt=\"飞书登录二维码\"]')");
        assert.equal(qrStarts, starts + 2);
        await click('返回账号密码登录');
    } finally { qrExpires = 30; }
});

test('Failed Feishu authorization allows retry and keeps local password login available', async () => {
    await navigate('/login', '飞书扫码登录');
    authorizeFailed = true;
    try {
        assert.equal(await evaluate("document.querySelector('[aria-label=\"选择登录方式\"]') === null"), true);
        await click('飞书扫码登录');
        await waitFor("document.querySelector('[role=alert]')?.textContent.includes('飞书授权暂不可用')");
        await click('返回账号密码登录');
        assert.equal(await evaluate("location.pathname === '/login' && !document.querySelector('input[name=username]').disabled && !document.querySelector('input[type=password]').disabled"), true);
        assert.equal(await evaluate("[...document.querySelectorAll('button')].filter(button => ['飞书扫码登录', '账号密码登录'].includes(button.textContent.trim())).every(button => !button.disabled)"), true);
        assert.equal(signedIn, false);
    } finally { authorizeFailed = false; }
});

test('Vue login preserves the protected destination and mounts dynamic navigation', async () => {
    await command('Page.navigate', { url: origin + '/organization' });
    await waitFor("location.pathname === '/login' && document.body.innerText.includes('飞书扫码登录')");
    assert.equal(await evaluate('document.querySelectorAll("input[type=password], input[name=username]").length'), 2);
    qrComplete = true;
    await click('飞书扫码登录');
    await waitFor("location.pathname === '/organization' && document.body.innerText.includes('测试部门') && !!document.querySelector('.app-menu a[href=\"/roles\"]')");
    assert.equal(qrReturnTo, '/organization');
    qrComplete = false;
    assert.equal(await evaluate("document.querySelector('.app-user').textContent.includes('测试员工')"), true);
});

test('Feishu departments are read only even for a platform administrator', async () => {
    assert.equal(await evaluate('document.body.innerText.includes("部门资料请在飞书维护")'), true);
    assert.equal(await evaluate('[...document.querySelectorAll("button")].some(el => /创建部门|编辑|保存/.test(el.textContent))'), false);
    assert.equal(await evaluate('document.querySelectorAll("dialog, input[name=name]").length'), 0);
});

test('Administrator sync refreshes the hierarchy and reports retained missing users', async () => {
    await click('同步飞书组织');
    await waitFor("!!document.querySelector('dialog[open]')");
    assert.equal(syncRequests, 0);
    await click('确认同步', 'document.querySelector("dialog")');
    await waitFor("document.body.innerText.includes('同步完成') && document.body.innerText.includes('测试下级部门')");
    assert.equal(syncRequests, 1);
    assert.equal(await evaluate("document.body.innerText.includes('已保留原记录')"), true);
    assert.equal(await evaluate("[...document.querySelectorAll('span')].some(el => el.textContent === '└ 测试下级部门')"), true);
});

test('Sync failure is shown without replacing the existing directory', async () => {
    directorySyncFailed = true;
    await click('同步飞书组织');
    await waitFor("!!document.querySelector('dialog[open]')");
    await click('确认同步', 'document.querySelector("dialog")');
    await waitFor("document.body.innerText.includes('请开通部门组织架构读取权限')");
    assert.equal(await evaluate("document.body.innerText.includes('测试下级部门')"), true);
    assert.equal(await evaluate("document.body.innerText.includes('同步完成')"), false);
    await click('关闭', 'document.querySelector("dialog")');
    directorySyncFailed = false;
});

test('Regular employee cannot see the organization sync action', async () => {
    user.role_ids = [1];
    await navigate('/organization', '部门目录');
    assert.equal(await evaluate('[...document.querySelectorAll("button")].some(el => el.textContent.includes("同步飞书组织"))'), false);
    user.role_ids = [4];
    await navigate('/organization', '部门目录');
});

test('Vue Router navigation opens and closes a page tab', async () => {
    await evaluate(`document.querySelector('.app-menu a[href="/roles"]').click()`);
    await waitFor('location.pathname === "/roles" && document.body.innerText.includes("测试角色")');
    assert.equal(await evaluate(`!!document.querySelector('.app-tab.is-active a[href="/roles"]')`), true);
    await evaluate(`document.querySelector('button[aria-label="关闭角色管理页签"]').click()`);
    await waitFor(`location.pathname !== '/roles' && !document.querySelector('.app-tab a[href="/roles"]')`);
});

test('Role form initializes and resets native checkbox and select defaults', async () => {
    await navigate('/roles', '测试角色');
    await click('编辑');
    await waitFor('!!document.querySelector("dialog[open]")');
    assert.equal(await evaluate('document.querySelector("dialog [name=status]").value'), '0');
    assert.equal(await evaluate('document.querySelector("dialog [name=permissions]").checked'), true);
    assert.equal(await evaluate(`document.querySelector('dialog [name=menu_ids][value="2"]').checked`), true);
    await evaluate('document.querySelector("dialog [name=permissions]").click(); document.querySelector("dialog form").reset()');
    assert.equal(await evaluate('document.querySelector("dialog [name=permissions]").checked'), true);
});

test('Menu type reactivity serializes a number and removes the directory route field', async () => {
    await navigate('/menus', '菜单管理');
    await waitFor('!!document.querySelector(".ui-table tbody tr")');
    await click('新增菜单');
    await waitFor('!!document.querySelector("dialog[open]")');
    await fill('dialog [name=name]', '测试目录');
    await evaluate('(() => { const select = [...document.querySelectorAll("dialog select")].find(el => !el.name); select.value = "1"; select.dispatchEvent(new Event("change", { bubbles: true })); })()');
    await waitFor('!document.querySelector("dialog [name=path]")');
    await click('保存菜单', 'document.querySelector("dialog")');
    await waitFor('!document.querySelector("dialog[open]")');
    assert.equal(savedMenu.kind, 1);
    assert.equal(savedMenu.path, '');
    assert.equal(savedMenu.name, '测试目录');
    assert.equal(savedMenu.sort_order, 0);
});

test('Expired session clears protected content and redirects to login', async () => {
    signedIn = false;
    await evaluate('window.dispatchEvent(new Event("blm:session-expired"))');
    await waitFor('location.pathname === "/login" && document.body.innerText.includes("飞书扫码登录")');
    assert.equal(await evaluate('!!document.querySelector(".app-sidebar")'), false);
});

test('Local password login remains available and returns to the protected page', async () => {
    await evaluate(`const username = document.querySelector('input[name=username]'); username.value = 'local_fixture'; username.dispatchEvent(new Event('input', { bubbles: true })); const password = document.querySelector('input[type=password]'); password.value = 'synthetic-password'; password.dispatchEvent(new Event('input', { bubbles: true }));`);
    await click('账号密码登录');
    await waitFor(`location.pathname !== '/login' && !!document.querySelector('.app-user')`);
    assert.equal(await evaluate(`document.querySelector('.app-user').textContent.includes('测试员工')`), true);
});

test('Confirmed inline QR establishes the browser session and restores the protected destination', async () => {
    signedIn = false;
    await command('Page.navigate', { url: origin + '/organization' });
    await waitFor("location.pathname === '/login' && document.body.innerText.includes('飞书扫码')");
    qrComplete = true;
    try {
        await click('飞书扫码登录');
        await waitFor("location.pathname === '/organization' && !!document.querySelector('.app-user')");
        assert.equal(qrReturnTo, '/organization');
    } finally { qrComplete = false; }
});

test('Unactivated employee appears in the account directory with a clear status', async () => {
    directorySynced = true;
    await navigate('/accounts', '用户管理');
    await waitFor("document.querySelector('.ui-table tbody')?.innerText.includes('未激活')");
    assert.equal(await evaluate("document.querySelector('.ui-table tbody').innerText.includes('测试员工')"), true);
    assert.equal(await evaluate("document.querySelector('.ui-table tbody').innerText.includes('、测试下级部门')"), true);
    assert.equal(await evaluate("document.querySelector('label[for=department-filter]').innerText"), '部门（含下级）');
});

test('Administrator personal authorization excludes application records and application requests', async () => {
    menus.push(...[['10', '0', '', '工作空间', 1], ['20', '0', '', '资源管理', 1], ['102', '10', '/model-catalog', '模型目录', 2], ['103', '10', '/applications', '我的授权', 2], ['206', '20', '/team-usage', '员工用量', 2], ['207', '20', '/employee-keys', '员工密钥', 2], ['401', '10', '/api-keys', '访问密钥', 2]].map(([id, parent_id, path, name, kind]) => ({ id, parent_id, path, name, kind, icon: 'menu', visible: 1, status: 1 })));
    businessRequests.length = 0;
    await navigate('/applications', '我的授权');
    await waitFor("document.querySelector('table')?.innerText.includes('模型')");
    assert.equal(await evaluate("document.body.innerText.includes('申请记录') || document.body.innerText.includes('申请模型')"), false);
    assert.ok(businessRequests.some(item => item.path === '/api/v1/model-grants'));
    assert.equal(businessRequests.some(item => item.path === '/api/v1/model-applications'), false);
});

test('Approval page defaults to all application statuses', async () => {
    menus.push({ id: '203', parent_id: '20', path: '/approvals', name: '使用审批', kind: 2, icon: 'menu', visible: 1, status: 1 });
    businessRequests.length = 0;
    await navigate('/approvals', '使用审批');
    await waitFor("!!document.querySelector('#application-status')");
    assert.equal(await evaluate("document.querySelector('#application-status').value"), '');
    assert.ok(businessRequests.some(item => item.path === '/api/v1/admin/model-applications' && new URLSearchParams(item.search).get('status') === ''));
});

test('Only the current menu group expands after navigation', async () => {
    await navigate('/model-catalog', '隔离模型');
    assert.deepEqual(await evaluate("[...document.querySelectorAll('.app-menu-group-title')].filter(el => el.getAttribute('aria-expanded') === 'true').map(el => el.textContent.trim())"), ['工作空间']);
});

test('Administrator old personal Key URL redirects to employee management and revocation requires a reason', async () => {
    await command('Page.navigate', { url: origin + '/api-keys' });
    await waitFor("location.pathname === '/employee-keys' && document.body.innerText.includes('合成员工')");
    assert.equal(await evaluate("document.body.innerText.includes('领取个人 Key')"), false);
    await fill('input[name=user_id]', '201');
    await fill('input[name=public_id]', 'aaa');
    await click('查询');
    await waitFor("!!document.querySelector('tbody button:not([disabled])')");
    assert.ok(businessRequests.some(item => item.path === '/api/v1/admin/virtual-keys' && new URLSearchParams(item.search).get('user_id') === '201'));
    await click('撤销');
    assert.equal(await evaluate("document.querySelector('dialog input[name=reason]').required"), true);
    await fill('dialog input[name=reason]', '合成泄露处置');
    await evaluate("document.querySelector('dialog input[type=checkbox]').click()");
    await click('确认撤销', "document.querySelector('dialog')");
    await waitFor("document.body.innerText.includes('密钥已撤销')");
    assert.ok(businessRequests.some(item => item.path.endsWith('/201/revoke') && item.body.reason === '合成泄露处置' && item.body.version === 1));
    fixtureKey.status = 'active';
});

test('Employee application success and business errors retain the logged-in session', async () => {
    user.admin = false; user.role_ids = [1];
    try {
        for (const fail of [true, false]) {
            applicationFailure = fail;
            await navigate('/model-catalog', '隔离模型');
            await click('申请使用');
            await fill('input[name=budget]', '1');
            await fill('input[name=until]', '2026-12-31');
            await fill('textarea[name=reason]', '合成申请用途');
            await fill('input[name=usage]', '每天一次');
            await evaluate("document.querySelector('dialog input[type=checkbox]').click()");
            await click('提交使用申请', "document.querySelector('dialog')");
            await waitFor(fail ? "document.body.innerText.includes('合成申请校验错误')" : "document.body.innerText.includes('使用申请已提交')");
            assert.equal(await evaluate("location.pathname"), '/model-catalog');
            const request = businessRequests.findLast(item => item.path === '/api/v1/model-applications' && item.method === 'POST');
            assert.match(request.body.request_key, /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/);
        }
    } finally { applicationFailure = false; user.admin = true; user.role_ids = [4]; }
});

test('Employee home redirects to catalog and team usage selects company or department scope', async () => {
    for (const [admin, roles, endpoint] of [[true, [4], '/api/v1/admin/model-usage'], [false, [2], '/api/v1/department/model-usage']]) {
        user.admin = admin; user.role_ids = roles; user.managed_department_ids = ['10'];
        businessRequests.length = 0;
        await navigate('/team-usage', '员工用量');
        await waitFor("document.body.innerText.includes('暂无调用记录')");
        assert.ok(businessRequests.some(item => item.path === endpoint));
    }
    await command('Page.navigate', { url: origin + '/' });
    await waitFor("location.pathname === '/model-catalog' && document.body.innerText.includes('隔离模型')");
    user.admin = true; user.role_ids = [4]; user.managed_department_ids = [];
});

test('Employee Key re-view requires QR verification and clears plaintext when closed', async () => {
    user.admin = false; user.role_ids = [1];
    try {
        await navigate('/api-keys', '访问密钥');
        await waitFor("document.body.innerText.includes('扫码查看当前 Key')");
        qrComplete = true;
        await click('飞书扫码查看当前 Key');
        await waitFor("!!document.querySelector('#one-time-key')");
        assert.equal(qrPurpose, 'key_reveal');
        assert.equal(await evaluate("document.querySelector('#one-time-key').value === 'synthetic-revealed-key'"), true);
        await click('我已保存，隐藏明文');
        assert.equal(await evaluate("!!document.querySelector('#one-time-key')"), false);
        assert.equal(await evaluate("JSON.stringify(localStorage).includes('synthetic-revealed-key') || JSON.stringify(sessionStorage).includes('synthetic-revealed-key')"), false);
    } finally { qrComplete = false; user.admin = true; user.role_ids = [4]; }
});

test('Browser run has no uncaught exceptions or requests outside the isolated fixtures', () => {
    assert.deepEqual(runtimeErrors, []);
    assert.deepEqual(unknownRequests, []);
});

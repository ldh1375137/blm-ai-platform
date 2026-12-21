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
    permissions: ['department:manage', 'system:role:manage', 'system:menu:manage', 'system:dict:manage'] };
const menus = [['1', '/', '工作台'], ['2', '/organization', '部门管理'], ['3', '/roles', '角色管理'], ['4', '/menus', '菜单管理']]
    .map(([id, path, name]) => ({ id, parent_id: '0', path, name, kind: 2, icon: 'menu', sort_order: 0, visible: 1, status: 1, version: 1 }));
const role = { id: 5, name: '测试角色', code: 'fixture', remark: '', status: 0, version: 1,
    builtin: false, permissions: ['department:manage'], menu_ids: ['2'] };
let signedIn = false;
let department = { id: '10', name: '测试部门', status: 0, version: 3 };
let savedMenu;
let savedDepartment;
let rejectDepartment = false;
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
                if (path === '/api/v1/me') { status = signedIn ? 200 : 401; data = signedIn ? user : { error: { code: 'login_required', message: '请登录' } }; }
                else if (path === '/api/v1/auth/local/login') { signedIn = true; data = user; }
                else if (path === '/api/v1/system/navigation' || path === '/api/v1/system/menus' && request.method === 'GET') data = menus;
                else if (path === '/api/v1/system/catalog') data = { routes: Object.fromEntries(menus.map(menu => [menu.path, menu.name])), icons: ['menu'], permissions: [{ code: 'department:manage', name: '部门管理', admin_only: false }] };
                else if (path === '/api/v1/system/roles') data = [role];
                else if (path === '/api/v1/departments') data = [department];
                else if (path === '/api/v1/departments/10' && request.method === 'PUT') {
                    savedDepartment = body;
                    await new Promise(resolve => setTimeout(resolve, 250));
                    if (rejectDepartment) { status = 409; data = { error: { code: 'fixture_conflict', message: '测试版本冲突' } }; }
                    else { department = { ...department, ...body, version: department.version + 1 }; status = 204; }
                }
                else if (path === '/api/v1/system/menus' && request.method === 'POST') { savedMenu = body; data = { id: '99' }; }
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

test('Vue login preserves the protected destination and mounts dynamic navigation', async () => {
    await command('Page.navigate', { url: origin + '/organization' });
    await waitFor("location.pathname === '/login' && !!document.querySelector('input[name=username]:not(:disabled)')");
    await fill('[name=username]', 'vue_fixture');
    await fill('[name=password]', 'fixture-password');
    await click('登录');
    await waitFor("location.pathname === '/organization' && document.body.innerText.includes('测试部门') && !!document.querySelector('.app-menu a[href=\"/roles\"]')");
    assert.equal(await evaluate("document.querySelector('.app-user').textContent.includes('测试员工')"), true);
});

test('Department modal initializes defaults, retains edits after an error and blocks close while busy', async () => {
    await click('编辑');
    await waitFor('!!document.querySelector("dialog[open]")');
    assert.equal(await evaluate('document.querySelector("dialog [name=status]").value'), '0');
    assert.equal(await evaluate('document.querySelector("dialog [name=name]").value'), '测试部门');
    await fill('dialog [name=name]', '修改后的部门');
    rejectDepartment = true;
    await click('保存', 'document.querySelector("dialog")');
    await waitFor('document.querySelector("dialog fieldset").disabled');
    assert.equal(await evaluate('document.querySelector("dialog").dispatchEvent(new Event("cancel", { cancelable: true }))'), false);
    await waitFor('document.querySelector("dialog").textContent.includes("测试版本冲突")');
    assert.equal(await evaluate('document.querySelector("dialog [name=name]").value'), '修改后的部门');
    assert.deepEqual(savedDepartment, { name: '修改后的部门', status: 0, version: 3 });
    rejectDepartment = false;
    await click('保存', 'document.querySelector("dialog")');
    await waitFor('document.body.innerText.includes("部门已更新")');
    await command('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Escape', code: 'Escape' });
    await command('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Escape', code: 'Escape' });
    await waitFor('!document.querySelector("dialog[open]")');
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
    await waitFor('location.pathname === "/login" && !!document.querySelector("input[name=username]")');
    assert.equal(await evaluate('!!document.querySelector(".app-sidebar")'), false);
});

test('Browser run has no uncaught exceptions or requests outside the isolated fixtures', () => {
    assert.deepEqual(runtimeErrors, []);
    assert.deepEqual(unknownRequests, []);
});

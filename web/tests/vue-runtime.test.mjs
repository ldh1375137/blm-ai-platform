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
    environment:1,resource_access:[{resource_type:'mcp_server',resource_id:'610',action:'edit',environment:1},{resource_type:'mcp_server',resource_id:'610',action:'publish',environment:1}],
    permissions: ['department:read', 'role:assign', 'system:role:manage', 'system:menu:manage', 'system:dict:manage',
        'model:read','model:publish','model:subscription:review','key:manage','budget:manage','cost:read',
        'mcp:edit','mcp:publish','skill:read','skill:edit','skill:publish','log:metadata:read'] };
const menus = [['1', '/', '欢迎页'], ['2', '/organization', '部门管理'], ['3', '/roles', '角色管理'], ['4', '/menus', '菜单管理'], ['5', '/accounts', '用户管理']]
    .map(([id, path, name]) => ({ id, parent_id: '0', path, name, kind: 2, icon: 'menu', sort_order: 0, visible: 1, status: 1, version: 1 }));
const role = { id: 5, name: '测试角色', code: 'fixture', remark: '', status: 0, version: 1,
    builtin: false, permissions: ['department:read'], menu_ids: ['2'] };
const fixtureRoute = { id: '601', version: 1, provider: 'deepseek', model: 'deepseek-flash', resource_id: '801', destination: 'https://fixture.invalid', data_policy: '合成文本', fallback: '无' };
const fixtureApproval = { id: '702', applicant_id: '201', applicant_name: '合成员工', product_name: '隔离模型', route: fixtureRoute,
    requested_monthly_budget: '2', currency: 'CNY', reason: '合成审批用途', status: 'pending', version: 1,
    created_at: '2026-12-22T01:00:00Z', valid_until: '2099-01-01T00:00:00Z' };
const providerFixture = Object.fromEntries(['deepseek', 'qwen'].map(provider => [provider, {
    provider, name: provider, base_url: 'https://fixture.invalid', configured: true, enabled: true, status: 'connected', timeout_seconds: 60, version: 1,
    models: [{ id: `${provider}-fixture`, name: `${provider} 合成型号`, status: 1, version: 1, max_output_tokens: 10, context_window: 100 }],
}]));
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
let passwordFailure = false;
let trendFailure = false;
let rateAvailable = true;
let chatConversation;
let chatRun;
let chatUncertain = false;
let chatStreaming = false;
const chatRequests = [];
const skillRequests = [];
let skillDraft;
let skillPublished;
const skillVersions = [];
const skillLogs = [];
const mcpRequests = [];
let mcpServer, mcpTool, mcpUncertain = false;
let mcpCall;
let qrPollDelay = 0;
let testGrantAvailable = false;
const modelTestRequests = [];
const passwordRequests = [];
const businessRequests = [];
let operation;
const fixtureKey = { id: '700', public_id: 'a'.repeat(32), status: 'active', valid_until: '2027-01-01T00:00:00Z', scope: 'models:invoke', retrievable: false };
const unknownRequests = [];
const runtimeErrors = [];
let agentDraft;
const agentRequests = [];
let agentSandboxEnabled = false, agentSubmissionFailed = false, agentSandboxRun;
let agentSuite, agentEvaluations=[], agentActions=[];
let agentFormalRun, agentCostPending=true,agentConversationCards=[];

test('Agent Chat cards restore results without dispatch and open the existing task', async () => {
    const previous={...user,permissions:[...user.permissions]},previousConversation=chatConversation;
    signedIn=true;Object.assign(user,{permissions:['agent:read','agent:run'],environment:1,
        resource_access:['view','run'].map(action=>({resource_type:'agent',resource_id:'9901',action,environment:1}))});
    menus.push({id:'9905',parent_id:'0',path:'/chat',name:'Chat 对话',kind:2,icon:'menu',visible:1,status:1});
    chatConversation={id:'901',title:'合成任务会话',version:0,active_run_id:null,has_more:false,messages:[]};
    agentFormalRun={id:'9930',agent_id:'9901',version_id:'9910',status:'succeeded',cancel_requested:false,error_code:'',
        created_at:'2026-12-28T06:00:00Z',deadline_at:'2026-12-28T06:10:00Z',input:{request:'合成问题'},steps:[],events:[],
        costs:[],answer:'合成Agent卡片回答<script>window.cardInjected=true</script>'};
    agentConversationCards=[agentFormalRun];agentRequests.length=0;
    try{
        await navigate('/chat/901','合成任务会话');
        await waitFor("document.querySelector('[aria-label=会话Agent任务]')?.innerText.includes('合成Agent卡片回答')");
        assert.equal(await evaluate("window.cardInjected===true||!!document.querySelector('[aria-label=会话Agent任务] script')"),false);
        const loadedAt=await evaluate('performance.timeOrigin');await command('Page.reload');
        await waitFor(`performance.timeOrigin!==${loadedAt}&&document.querySelector('[aria-label=会话Agent任务]')?.innerText.includes('合成Agent卡片回答')`);
        await fill('#chat-content','info@example.com');
        assert.equal(await evaluate("!!document.querySelector('.chat-agent-panel')"),false);
        await fill('#chat-content','@履约专员 分析库存');
        await waitFor("!!document.querySelector('.chat-agent-list [role=option]')");
        await evaluate("document.querySelector('#chat-content').dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true,cancelable:true}))");
        await waitFor("document.querySelector('#chat-content').value==='分析库存'&&!document.querySelector('#chat-model')");
        await evaluate("document.querySelector('.chat-agent-trigger .chat-icon').click()");
        await waitFor("!!document.querySelector('#chat-model')");
        await click('查看任务详情');
        await waitFor("document.querySelector('.editor-page')?.innerText.includes('任务：9930')");
        assert.equal(agentRequests.filter(v=>v.method==='POST').length,0);
        user.permissions=[];await command('Page.reload');
        await waitFor("document.body.innerText.includes('合成任务会话')&&!document.querySelector('[aria-label=会话Agent任务]')");
    }finally{
        for(const key of Object.keys(user))if(!(key in previous))delete user[key];Object.assign(user,previous);
        menus.splice(menus.findIndex(v=>v.id==='9905'),1);agentConversationCards=[];agentFormalRun=undefined;chatConversation=previousConversation;
    }
});

test('Agent formal task closure confirms and blocks while costs remain unknown', async () => {
    const previous={...user,permissions:[...user.permissions]};
    signedIn=true;
    Object.assign(user,{environment:1,permissions:['agent:read','agent:run'],
        resource_access:['view','run'].map(action=>({resource_type:'agent',resource_id:'9901',action,environment:1}))});
    menus.push({id:'9900',parent_id:'0',path:'/agents/tasks',name:'任务管理',kind:2,icon:'menu',visible:1,status:1});
    agentDraft={id:'9901',name:'正式合成Agent',code:'formal',status:1,published_version_id:'9910'};
    agentFormalRun={id:'9930',agent_id:'9901',version_id:'9910',status:'reconciling',cancel_requested:false,error_code:'agent_operation_unknown',
        created_at:'2026-12-28T06:00:00Z',deadline_at:'2026-12-28T06:10:00Z',input:{request:'合成问题'},steps:[],events:[],
        costs:[{attempt_id:'9931',status:1,currency:1,cost:'0',reserved:'1',tokens:0}]};
    agentCostPending=true;agentRequests.length=0;
    try {
        await navigate('/agents/tasks','任务管理');
        await waitFor("document.querySelector('tbody a.detail-link')?.textContent==='9930'");
        await click('9930','document.querySelector("tbody")');
        await waitFor("!!document.querySelector('.agent-tabs')");
        await click('费用明细','document.querySelector(".agent-tabs")');
        await waitFor("document.querySelector('.editor-page')?.innerText.includes('待核验，保留预占')");
        await click('关闭未知结果任务');
        assert.equal(agentRequests.filter(v=>v.path.endsWith('/reconcile')).length,0);
        await waitFor("[...document.querySelectorAll('.editor-page button')].some(v=>v.textContent.trim()==='确认关闭未知任务'&&!v.disabled)");
        await click('确认关闭未知任务');await waitFor("document.body.innerText.includes('仍有未知用量')");
        await waitFor("[...document.querySelectorAll('.editor-page button')].some(v=>v.textContent.trim()==='确认关闭未知任务'&&!v.disabled)");
        agentCostPending=false;await click('确认关闭未知任务');
        await waitFor("document.querySelector('.editor-page')?.innerText.includes('状态：失败')");
        assert.equal(agentRequests.filter(v=>v.path.endsWith('/runs')&&v.method==='POST').length,0);
        await returnFromDetail();
        await click('新增','document.querySelector(".page-actions")');
        await waitFor("document.querySelector('.editor-page')?.innerText.includes('正式合成Agent')");
        await click('正式合成Agent','document.querySelector(".editor-page")');
        await waitFor("!!document.querySelector('.editor-page textarea')");
        await fill('.editor-page textarea','合成问题');
        await click('下一步','document.querySelector(".editor-page")');
        assert.equal(agentRequests.filter(v=>v.path.endsWith('/runs')&&v.method==='POST').length,0);
        await click('提交Agent任务','document.querySelector(".editor-page")');
        await waitFor("document.querySelector('.editor-page h1')?.innerText.includes('任务详情')");
        assert.equal(agentRequests.filter(v=>v.path.endsWith('/runs')&&v.method==='POST').length,1);
    } finally {
        for(const key of Object.keys(user))if(!(key in previous))delete user[key];Object.assign(user,previous);
        menus.splice(menus.findIndex(v=>v.id==='9900'),1);agentFormalRun=undefined;
    }
});

test('Agent evaluation retry keeps one key and publishing rollback resolves evidence on server', async () => {
    const previous={...user,permissions:[...user.permissions]};
    signedIn=true;Object.assign(user,{environment:1,permissions:['agent:read','agent:edit','agent:publish'],
        resource_access:['view','edit','publish'].map(action=>({resource_type:'agent',resource_id:'9901',action,environment:1}))});
    menus.push({id:'9900',parent_id:'0',path:'/agents',name:'Agent配置',kind:2,icon:'menu',visible:1,status:1});
    agentDraft={id:'9901',name:'发布合成Agent',code:'release',status:0,lock_version:0,published_version_id:'0'};
    agentActions=[{id:'9950',run_id:'9920',status:5,parameters:{label:'合成核验证据'}}];
    agentSuite=undefined;agentEvaluations=[];agentRequests.length=0;agentSubmissionFailed=true;
    async function readyClick(text){
        await waitFor(`[...document.querySelectorAll('dialog button')].some(v=>v.textContent.trim()===${JSON.stringify(text)}&&!v.disabled)`);
        await click(text);
    }
    try {
        await navigate('/agents','发布合成Agent');
        await click('版本');
        await waitFor("[...document.querySelectorAll('button')].some(v=>v.textContent.trim()==='评测与发布')");
        await click('评测与发布');
        await waitFor("document.querySelector('dialog')?.innerText.includes('当前发布版本：未发布')");
        assert.equal(agentRequests.filter(v=>v.method==='POST').length,0);
        await evaluate("document.querySelector('dialog details').open=true");
        for(let index=0;index<2;index++){
            await fill(`dialog fieldset:nth-of-type(${index+1}) textarea`,'合成业务问题 '+index);
            await fill(`dialog fieldset:nth-of-type(${index+1}) input[maxlength="300"]`,'合成断言 '+index);
        }
        await readyClick('保存必测集');await waitFor("document.querySelector('dialog').innerText.includes('必测集已固化')");
        await readyClick('确认费用并开始评测');await waitFor("document.querySelector('dialog').innerText.includes('提交响应暂不可用')");
        agentSubmissionFailed=false;await readyClick('确认费用并开始评测');await waitFor("document.querySelector('dialog').innerText.includes('评测已排队')");
        const queued=agentRequests.filter(v=>v.path.endsWith('/evaluations')&&v.method==='POST');
        assert.equal(queued[0].body.approval_action_id,undefined);assert.equal(queued.length,2);assert.deepEqual(queued[0].body,queued[1].body);
        agentEvaluations=[{id:'9960',version_id:'9910',status:2,valid_until:'2027-01-01T00:00:00Z',results:{cases:[{name:'合成断言',passed:true,run_id:'9920'}]}}];
        await waitFor("[...document.querySelectorAll('dialog button')].some(v=>v.textContent.trim()==='刷新状态'&&!v.disabled)");
        await readyClick('刷新状态');await waitFor("document.querySelector('dialog').innerText.includes('评测 9960')");
        await evaluate("(()=>{const input=[...document.querySelectorAll('dialog form')].at(-1).querySelector('input');input.value='合成发布或回滚';input.dispatchEvent(new Event('input',{bubbles:true}));})()");
        await readyClick('确认发布或回滚');
        await waitFor("document.querySelector('dialog').innerText.includes('发布版本已切换')");
        const published=agentRequests.filter(v=>v.path.endsWith('/publish'));
        assert.equal(published.length,1);assert.equal(published[0].body.evaluation_id,undefined);assert.equal(published[0].body.version_id,'9910');
        assert.deepEqual(runtimeErrors,[]);
    } finally {
        for(const key of Object.keys(user))if(!(key in previous))delete user[key];Object.assign(user,previous);
        menus.splice(menus.findIndex(v=>v.id==='9900'),1);agentSubmissionFailed=false;agentActions=[];agentEvaluations=[];
    }
});

test('Task management lists only formal tasks and preserves filters when returning', async () => {
    const previous={...user};
    Object.assign(user,{admin:false,permissions:['agent:read'],environment:1,
        resource_access:[{resource_type:'agent',resource_id:'9901',action:'view',environment:1}]});
    menus.push({id:'9900',parent_id:'0',path:'/agents/tasks',name:'任务管理',kind:2,icon:'tasks',visible:1,status:1});
    agentSandboxEnabled=true;
    agentFormalRun={id:'9930',agent_id:'9901',version_id:'9910',status:'succeeded',created_at:'2026-12-28T06:00:00Z',
        input:{request:'合成问题'},steps:[],events:[],costs:[],answer:'合成任务结果'};
    agentRequests.length=0;
    try {
        await navigate('/agents/tasks','9930');
        assert.equal(await evaluate("document.body.innerText.includes('沙箱') || !!document.querySelector('.page-actions button')"),false);
        await fill('[name=run_id]','9930');
        await click('查询');
        await waitFor("document.querySelector('tbody a.detail-link')?.textContent==='9930'");
        await click('9930','document.querySelector("tbody")');
        await waitFor("document.querySelector('.editor-page')?.innerText.includes('合成任务结果')");
        await returnFromDetail();
        assert.equal(await evaluate("document.querySelector('[name=run_id]').value"),'9930');
        assert.ok(agentRequests.every(v=>!v.path.includes('sandbox') && v.method==='GET'));
    } finally {
        Object.assign(user,previous);menus.splice(menus.findIndex(v=>v.id==='9900'),1);
        agentFormalRun=undefined;agentSandboxEnabled=false;
    }
});

test('Agent canvas wires nodes, rejects cycles, simulates mappings and saves the graph', async () => {
    const previous=[...user.permissions];
    signedIn=true;
    user.permissions.push('agent:read','agent:create');
    menus.push({id:'9900',parent_id:'0',path:'/agents',name:'Agent管理',kind:2,icon:'menu',visible:1,status:1});
    agentDraft=undefined;
    agentRequests.length=0;
    try {
        await navigate('/agents','Agent管理');
        await click('新增','document.querySelector(".page-actions")');
        await waitFor("!!document.querySelector('.editor-page input[name=code]')");
        await fill('.editor-page input[name=code]','workflow-canvas');
        await fill('.editor-page input:not([name])','画布用例');
        for(const [selector,value] of [['select[required]','42'],['select[aria-label=执行模式]','graph']]){
            await evaluate(`(()=>{const el=document.querySelector('.editor-page ${selector}');el.value='${value}';el.dispatchEvent(new Event('change',{bubbles:true}));})()`);
        }
        await click('添加模型');
        await click('添加结果汇聚');
        const wire=async (a,b)=>{
            await evaluate(`document.querySelector('[data-node=${a}] .wf-port').click()`);
            await evaluate(`document.querySelector('[data-node=${b}] .wf-node-body').click()`);
        };
        await wire('n1','n2');
        await wire('n2','n1');
        await waitFor("document.body.innerText.includes('产生循环')");
        await fill('.wf-inspector textarea','汇总 {{n1}}');
        await click('节点调试');
        await fill('input[aria-label=模拟任务]','检查合成数据');
        await click('模拟运行');
        await waitFor("document.querySelector('.wf-inspector').innerText.includes('合成输出')");
        await click('保存','document.querySelector(".editor-page")');
        await waitFor("!document.querySelector('.editor-page') && document.body.innerText.includes('画布用例')");
        assert.deepEqual(agentDraft.draft.coordination.workflow.edges,[{source:'n1',target:'n2',branch:'always'}]);
        assert.equal(agentDraft.draft.coordination.workflow.nodes[1].mapping,'汇总 {{n1}}');
        assert.equal(agentRequests.some(v=>v.path.endsWith('/runs')),false);
    } finally {
        user.permissions=previous;
        menus.splice(menus.findIndex(v=>v.id==='9900'),1);
    }
});

test('Agent workflow preview, save and version comparison stay inside configuration', async () => {
    const previous = [...user.permissions];
    signedIn = true;
    user.permissions.push('agent:read','agent:create');
    menus.push({id:'9900',parent_id:'0',path:'/agents',name:'Agent管理',kind:2,icon:'menu',visible:1,status:1});
    agentDraft=undefined;
    agentRequests.length=0;
    try {
        await navigate('/agents','Agent管理');
        await click('新增','document.querySelector(".page-actions")');
        await waitFor("!!document.querySelector('.editor-page input[name=code]')");
        await fill('.editor-page input[name=code]','workflow-agent');
        await fill('.editor-page input:not([name])','合成工作流');
        for(const [selector,value] of [['select[required]','42'],['select[aria-label=执行模式]','flow'],['select[aria-label=添加成员]','9950']]){
            await evaluate(`(()=>{const el=document.querySelector('.editor-page ${selector}');el.value='${value}';el.dispatchEvent(new Event('change',{bubbles:true}));})()`);
        }
        await click('校验并预览');
        await waitFor("document.querySelector('.editor-page').innerText.includes('输入 → 库存专员')");
        await click('保存','document.querySelector(".editor-page")');
        await waitFor("!document.querySelector('.editor-page') && document.body.innerText.includes('合成工作流')");
        assert.equal(agentDraft.draft.coordination.nodes[0].goal,'检查库存');
        await click('合成工作流','document.querySelector("tbody")');
        await waitFor("document.querySelector('#agent-draft [aria-label=节点职责]:disabled')?.value==='检查库存'");
        await returnFromDetail();
        await click('版本','document.querySelector("tbody")');
        await waitFor("document.querySelector('.editor-page').innerText.includes('设为基准')");
        await click('设为基准');
        await click('与 v1 对比');
        await waitFor("document.querySelector('.editor-page').innerText.includes('新版说明')");
        assert.equal(await evaluate("document.querySelector('.editor-page').innerText.includes('旧版说明')"),true);
        assert.equal(agentRequests.some(v=>v.path.endsWith('/runs')),false);
        await returnFromDetail();
    } finally {
        user.permissions=previous;
        menus.splice(menus.findIndex(v=>v.id==='9900'),1);
    }
});

test('Agent creation saves one draft without individual permission registration', async () => {
    const previous = [...user.permissions];
    signedIn = true;
    user.permissions.push('agent:read', 'agent:create');
    menus.push({id:'9900',parent_id:'0',path:'/agents',name:'Agent管理',kind:2,icon:'menu',visible:1,status:1});
    agentDraft = undefined; agentRequests.length = 0;
    try {
        await navigate('/agents', 'Agent管理');
        await click('新增', 'document.querySelector(".page-actions")');
        await waitFor("!!document.querySelector('.editor-page input[name=code]')");
        await fill('.editor-page input[name=code]', 'browser-agent');
        await fill('.editor-page input:not([name])', '浏览器合成Agent');
        await evaluate("const select = document.querySelector('.editor-page select[required]'); select.value = '42'; select.dispatchEvent(new Event('change', { bubbles: true }));");
        await click('确认配置','document.querySelector(".agent-process")');
        await click('补充运行限制','document.querySelector(".editor-page")');
        assert.equal(await evaluate("document.querySelector('#agent-limits').open"), true);
        assert.equal(await evaluate("document.querySelector('#agent-draft').innerText.includes('审批有效期')"), true);
        await click('能力配置','document.querySelector(".agent-process")');
        const skills = "document.querySelectorAll('.agent-picker')[0]";
        const tools = "document.querySelectorAll('.agent-picker')[1]";
        assert.equal(await evaluate(skills + ".querySelectorAll('.agent-choice').length"), 10);
        await evaluate(skills + ".querySelector('input[type=checkbox]').click()");
        await click('下一页', skills);
        await evaluate(skills + ".querySelector('input[type=checkbox]').click()");
        await click('只看已选', skills);
        assert.equal(await evaluate(skills + ".querySelectorAll('input:checked').length"), 2);
        await fill('.agent-picker:last-child input[type=search]', 'WAREHOUSE_TOOL_24');
        assert.equal(await evaluate(tools + ".querySelectorAll('.agent-choice').length"), 1);
        await evaluate(tools + ".querySelector('input[type=checkbox]').click()");
        await fill('.agent-picker:last-child input[type=search]', '');
        assert.equal(agentRequests.filter(v=>v.method==='POST').length, 0);
        await click('保存', 'document.querySelector(".editor-page")');

        assert.equal(agentRequests.filter(v=>v.path==='/api/v1/agents'&&v.method==='POST').length, 1);
        assert.deepEqual(agentDraft.draft.skill_version_ids, ['100','110']);
        assert.deepEqual(agentDraft.draft.tools, ['warehouse_tool_24']);
        assert.equal(agentRequests.find(v=>v.path==='/api/v1/agents'&&v.method==='POST').body.draft.model_product_id, '42');
        await waitFor("!document.querySelector('.editor-page') && document.body.innerText.includes('Agent已新增')");
        assert.equal(agentRequests.filter(v=>v.path==='/api/v1/agents'&&v.method==='POST').length, 1);
        assert.equal(agentRequests.filter(v=>v.path==='/api/v1/permissions/resources/agent').length, 0);
        assert.equal(await evaluate("!!document.querySelector('tbody') && ![...document.querySelectorAll('tbody button')].some(v=>v.textContent.includes('编辑'))"), true);
        agentDraft.references = {models:[{id:'42',name:'合成模型'}],
            skills:[{id:'100',name:'技能0',version:1},{id:'110',name:'技能10',version:1}],
            tools:[{name:'warehouse_tool_24',title:'仓库查询24'}]};
        const beforeDetail = agentRequests.length;
        await click('浏览器合成Agent','document.querySelector("tbody")');
        await waitFor("!!document.querySelector('.agent-tabs')");
        await click('能力配置','document.querySelector(".agent-tabs")');
        await waitFor("document.querySelector('#agent-draft .agent-pickers')?.innerText.includes('仓库查询24')");
        assert.equal(agentRequests.slice(beforeDetail).some(v=>v.path==='/api/v1/agents/options'), false);
        assert.deepEqual(await evaluate("[...document.querySelectorAll('.agent-choice')].map(v=>v.textContent)"), ['技能0v1','技能10v1','仓库查询24']);
        assert.equal(await evaluate("document.querySelector('#agent-draft select:disabled').selectedOptions[0].textContent"), '合成模型');
        await returnFromDetail();
        assert.deepEqual(runtimeErrors, []);
    } finally {
        user.permissions = previous;
        menus.splice(menus.findIndex(v=>v.id==='9900'),1);
    }
});
test('Agent impact preview filters, paginates and opens the owner without writing', async () => {
    const previous={...user}, draft=agentDraft, login=signedIn, start=agentRequests.length;
    signedIn=true;
    user.permissions=['agent:read','agent:edit'];
    menus.push({id:'9900',parent_id:'0',path:'/agents',name:'Agent配置',kind:2,icon:'menu',visible:1,status:1});
    agentDraft={id:'9901',name:'合成主管',code:'impact',status:1,version_no:2,updated_at:'2026-12-28T06:00:00Z'};
    const dialog='document.querySelector("dialog")';
    try {
        await navigate('/agents','合成主管');
        await click('依赖影响');
        await waitFor("document.querySelector('dialog tbody')?.rows.length===10");
        await click('下一页',dialog);
        await waitFor("document.querySelector('dialog tbody')?.innerText.includes('模型 11')");
        await fill('dialog input[name=search]','模型 12');
        await fill('dialog select[name=changed_only]','false');
        await click('查询',dialog);
        await waitFor("document.querySelector('dialog tbody')?.innerText.includes('一致')");
        assert.equal(await evaluate("document.querySelector('dialog tbody').rows.length"),1);
        await click('重置',dialog);
        await waitFor("document.querySelector('dialog tbody')?.rows.length===10");
        await click('合成主管 v2',dialog);
        await waitFor("location.search.includes('form=edit')&&location.search.includes('record=9901')&&!document.querySelector('dialog')");
        assert.ok(agentRequests.slice(start).every(r=>r.method==='GET'));
    } finally {
        Object.assign(user,previous);agentDraft=draft;signedIn=login;menus.pop();
    }
});

test('Agent four menus route version and evaluation details without sandbox actions', async () => {
    const previous={...user,permissions:[...user.permissions]}; signedIn=true;
    Object.assign(user,{permissions:['agent:read','agent:create','agent:edit','agent:publish'],environment:1,
        resource_access:['view','edit','publish'].map(action=>({resource_type:'agent',resource_id:'9901',action,environment:1}))});
    menus.push({id:'9900',parent_id:'0',name:'Agent管理',kind:1,icon:'boxes',visible:1,status:1},
        ...[['9902','/agents','Agent配置'],['9903','/agents/tasks','任务管理'],['9904','/agents/versions','版本管理'],['9905','/agents/evaluations','评测管理']]
            .map(([id,path,name])=>({id,parent_id:'9900',path,name,kind:2,icon:'menu',visible:1,status:1})));
    agentDraft={id:'9901',name:'菜单拆分Agent',code:'menu',status:0,updated_at:'2026-12-28T06:00:00Z'};
    agentSandboxEnabled=true;
    try {
        const buttons=()=>evaluate("[...document.querySelectorAll('main button')].map(v=>v.textContent.trim())");
        await navigate('/agents','Agent配置');await waitFor("document.body.innerText.includes('菜单拆分Agent')");
        assert.ok((await buttons()).includes('编辑'));assert.ok(!(await buttons()).includes('生成候选'));assert.ok((await buttons()).includes('版本'));
        await click('版本','document.querySelector("main")');
        await waitFor("location.pathname==='/agents/versions'&&document.querySelector('tbody')?.innerText.includes('菜单拆分Agent')");
        await click('菜单拆分Agent','document.querySelector("tbody")');
        await waitFor("document.querySelectorAll('.agent-process li').length===5");
        await click('执行评测','document.querySelector(".agent-heading")');
        await waitFor("location.pathname==='/agents/evaluations'&&document.querySelector('.editor-page')?.innerText.includes('维护评测用例')");
        await click('维护评测用例','document.querySelector(".editor-page")');
        await waitFor("document.querySelector('.agent-process')?.innerText.includes('确认保存')");
        await click('测试问题','document.querySelector(".agent-process")');
        await waitFor("!!document.querySelector('.agent-suite textarea')?.offsetWidth");
        await navigate('/agents/evaluations','查看报告');
        await click('查看报告','document.querySelector("tbody")');
        await waitFor("document.querySelector('.editor-page')?.innerText.includes('前往发布')");
        assert.ok(!(await buttons()).includes('任务'));assert.ok(!(await buttons()).includes('评测与发布'));
        await evaluate("document.querySelector('.app-menu a[href=\"/agents/tasks\"]').click()");
        await waitFor("location.pathname==='/agents/tasks' && document.body.innerText.includes('暂无本人正式任务')");
        assert.ok(!(await buttons()).some(v=>v.includes('沙箱')));
        assert.ok(!(await buttons()).includes('新增'));
        await command('Page.navigate',{url:origin+'/agents/releases'});
        await waitFor("location.pathname==='/agents' && document.body.innerText.includes('菜单拆分Agent')");
        assert.ok(!(await buttons()).includes('评测与发布'));
        assert.deepEqual(runtimeErrors,[]);
    } finally {
        for(const key of Object.keys(user))if(!(key in previous))delete user[key];Object.assign(user,previous);
        for(const id of ['9900','9902','9903','9904','9905'])menus.splice(menus.findIndex(v=>v.id===id),1);
        agentSandboxEnabled=false;
    }
});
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
        try {
            if (await evaluate(expression)) return;
        } catch (error) {
            // Page.reload can replace the execution context during a read-only poll.
            if (error.message !== 'Inspected target navigated or closed') throw error;
        }
        await new Promise(resolve => setTimeout(resolve, 50));
    }
    throw new Error(`Browser condition timed out: ${expression}\n${await evaluate('document.body.innerText')}`);
}

async function closeChatDetails() {
    await click('关闭', 'document.querySelector("dialog[open]")');
    await waitFor("!document.querySelector('dialog[open]')");
}

async function returnFromDetail() {
    assert.equal(await evaluate("new URLSearchParams(location.search).get('form')"), 'detail');
    assert.equal(await evaluate("!!document.querySelector('.editor-actions,dialog[open],.editor-page button[type=submit]')"), false);
    await evaluate("document.querySelector('.editor-back').click()");
    await waitFor("!document.querySelector('.editor-page') && !new URLSearchParams(location.search).has('form')");
}

async function navigate(path, text) {
    await command('Page.navigate', { url: origin + path });
    await waitFor(`location.pathname === ${JSON.stringify(path)} && document.body?.innerText.includes(${JSON.stringify(text)})`);
}

async function click(text, scope = 'document') {
    await evaluate(`(() => { const button = [...${scope}.querySelectorAll('button, a.detail-link')].find(el => el.textContent.trim() === ${JSON.stringify(text)}); if (!button || button.disabled) throw new Error('Button unavailable: ' + ${JSON.stringify(text)}); button.click(); })()`);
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
                if (/model-|virtual-key|\/admin\/(deepseek|qwen)(?:\/|$)/.test(path)) businessRequests.push({ path, method: request.method, search: new URL(request.url, 'http://fixture').search, body });
                if (path.startsWith('/api/v1/chat/')) chatRequests.push({ path, method: request.method, body });
                if (/^\/services\/(auth|platform|mcp|business)\/(healthz|readyz)$/.test(path)) {
                    const service = {auth:'auth-service',platform:'platform-gateway',mcp:'mcp-gateway',business:'business-mcp'}[path.split('/')[2]];
                    data = { service, status: path.endsWith('healthz') ? 'ok' : 'ready',
                        checks: service === 'business-mcp' ? {} : {mysql:'ok',schema:'ok',redis:'ok'} };
                } else if (path === '/api/v1/system/host-metrics') {
                    data = { os: 'Linux', logical_cpus: 8, cpu_percent: 23.5, uptime_seconds: 90060,
                        memory: {total: 8589934592, available: 4294967296, percent: 50},
                        disk: {total: 107374182400, available: 10737418240, percent: 90} };
                }
                else if (path.startsWith('/api/v1/agents')) {
                    agentRequests.push({path, method: request.method, body});
                    if (path === '/api/v1/agents/impacts') {
                        const params=new URL(request.url,'http://fixture').searchParams;
                        const offset=(Number(params.get('page'))-1)*10;
                        const rows=Array.from({length:12},(_,i)=>({agent_id:'9901',name:'合成主管',version:2,
                            dependency:'模型 '+(i+1),fixed:'v1',current:i===11?'v1':'v2',reason:i===11?'':'发布路由变化'}))
                            .filter(r=>(params.get('changed_only')==='false'||r.reason)&&r.dependency.includes(params.get('search')||''));
                        data={items:rows.slice(offset,offset+10),total:rows.length,runtime_enabled:true};
                    } else if (path === '/api/v1/agents' && request.method === 'POST') {
                        status = 201; agentDraft = {id:'9901', ...body, status:0, lock_version:0, updated_at:'2026-12-28T06:00:00Z'};
                        data = {id:'9901', lock_version:0};
                    } else if (path === '/api/v1/agents') data = {items:agentDraft ? [agentDraft] : [], total:agentDraft ? 1 : 0,sandbox_enabled:agentSandboxEnabled};
                    else if(path==='/api/v1/agents/catalog') data={items:[{id:'9910',agent_id:'9901',name:'菜单拆分Agent',version_no:1,release:0,published_version_id:'0',created_at:'2026-12-28T06:00:00Z',evaluation_status:2,report_id:'9960',evaluated_at:'2026-12-28T06:00:00Z',valid_until:'2027-12-28T06:00:00Z',results:{cases:[{name:'正常回答',passed:true}]}}],total:1};
                    else if(path==='/api/v1/agents/chat-options') data={items:[{id:'9901',code:'demo',name:'履约专员',mode:'single',version_no:1}],total:1};
                    else if(path==='/api/v1/agents/tasks') data={items:agentFormalRun?[{...agentFormalRun,version_no:1,agent_name:'正式合成Agent',initiator:'本人',costs:[]}]:[],total:agentFormalRun?1:0};
                    else if(path==='/api/v1/agents/workflow-debug') data={trace:body.workflow.nodes.map(n=>({id:n.id,active:true,input:body.question,output:'合成输出'}))};
                    else if(path==='/api/v1/agents/preview') data={steps:['输入','库存专员','汇总回答']};
                    else if(path==='/api/v1/agents/options') data={members:[{id:'9950',model_id:'42',name:'库存专员',specialty:'检查库存',version:1}],models:[{id:'42',name:'合成模型'}],
                        skills:Array.from({length:25},(_,i)=>({id:String(100+i),name:'技能'+i,version:1})),
                        tools:Array.from({length:25},(_,i)=>({name:'warehouse_tool_'+i,title:'仓库查询'+i}))};
                    else if(path==='/api/v1/agents/9901') data=agentDraft;
                    else if(path==='/api/v1/agents/9901/actions') data={items:agentActions};
                    else if(path==='/api/v1/agents/9901/eval-suites/current') data=agentSuite??null;
                    else if(path==='/api/v1/agents/9901/eval-suites') {agentSuite={id:'9940',cases:body.cases};agentDraft.lock_version++;status=201;data={id:'9940'};}
                    else if(path==='/api/v1/agents/9901/evaluations') {
                        if(request.method==='POST'){status=agentSubmissionFailed?503:201;data=agentSubmissionFailed?{error:{code:'synthetic_response_lost',message:'提交响应暂不可用'}}:{id:'9960',status:'queued'};}
                        else data={items:agentEvaluations,total:agentEvaluations.length};
                    }
                    else if(path==='/api/v1/agents/9901/publish'){agentDraft.published_version_id=body.version_id;agentDraft.status=1;agentDraft.lock_version++;data={id:'9901'};}
                    else if(path==='/api/v1/agents/9901/versions') data={items:[{id:'9910',version_no:1},{id:'9911',version_no:2}],total:2};
                    else if(path.startsWith('/api/v1/agents/9901/versions/')) data={artifact:{instructions:path.endsWith('9910')?'旧版说明':'新版说明'}};
                    else if(path==='/api/v1/agents/9901/runs'&&request.method==='POST'){status=201;data={id:'9930'};}
                    else if(path==='/api/v1/agents/9901/runs') data={items:agentFormalRun?[agentFormalRun]:[],total:agentFormalRun?1:0};
                    else if(path==='/api/v1/agents/9901/runs/9930') data=agentFormalRun;
                    else if(path==='/api/v1/agents/9901/runs/9930/reconcile') {
                        if(agentCostPending){status=409;data={error:{code:'agent_cost_reconciliation_required',message:'仍有未知用量'}};}
                        else {agentFormalRun.status='failed';agentFormalRun.costs[0].status=2;data=agentFormalRun;}
                    }
                    else if(path==='/api/v1/agents/9901/sandbox-runs') {
                        if(request.method==='POST') {
                            agentSandboxRun??={id:'9920',version_id:body.version_id,status:'running',cancel_requested:false,
                                error_code:'',created_at:'2026-12-28T06:00:00Z',deadline_at:'2026-12-28T07:00:00Z',
                                input:{request:body.request},steps:[],events:[{sequence:1,type:'checkpoint.saved',payload:{},created_at:'2026-12-28T06:00:00Z'}]};
                            status=agentSubmissionFailed?503:201;
                            data=agentSubmissionFailed?{error:{code:'synthetic_response_lost',message:'提交响应暂不可用'}}:{id:agentSandboxRun.id};
                        }else data={items:agentSandboxRun?[agentSandboxRun]:[],total:agentSandboxRun?1:0};
                    }
                    else if(path==='/api/v1/agents/9901/sandbox-runs/9920/events') {
                        response.writeHead(200,{'Content-Type':'text/event-stream','Cache-Control':'no-store'});
                        response.end(`event: run.snapshot\ndata: ${JSON.stringify(agentSandboxRun)}\n\n`);return;
                    }
                    else if(path==='/api/v1/agents/9901/sandbox-runs/9920/cancel') {
                        agentSandboxRun={...agentSandboxRun,status:'cancelled',cancel_requested:true};data=agentSandboxRun;
                    }
                    else if(path==='/api/v1/agents/9901/sandbox-runs/9920') data=agentSandboxRun;
                    else { status = 404; data = {error:{code:'fixture_missing',message:'未配置'}}; }
                }
                else if (path === '/api/v1/me') { status = signedIn ? 200 : 401; data = signedIn ? user : { error: { code: 'login_required', message: '请登录' } }; }
                else if (path === '/api/v1/auth/local/login') { signedIn = true; data = user; }
                else if (path === '/api/v1/me/profile') data = { ...user, status: 1, login_methods: ['账号密码', '企业飞书'],
                    departments: [{ id: '10', name: '测试部门', primary: true, status: 1 }], roles: [{ id: 1, name: '测试角色' }] };
                else if (path === '/api/v1/auth/local/password') {
                    passwordRequests.push(body);
                    status = passwordFailure ? 400 : 204;
                    data = { error: { code: 'invalid_current_password', message: '原密码不正确或密码登录已停用' } };
                }
                else if (path === '/api/v1/auth/feishu/qr/start') {
                    qrStarts++;
                    qrReturnTo = body.return_to;
                    qrPurpose = body.purpose ?? 'login';
                    if (authorizeFailed) { status = 503; data = { error: { code: 'feishu_unavailable', message: '飞书授权暂不可用，请重试' } }; }
                    else data = { challenge_id: 'fixture-qr-' + qrStarts, verification_url: 'https://accounts.feishu.cn/oauth/verify?user_code=TEST-CODE',
                        user_code: 'TEST-CODE', expires_in: qrExpires, interval: 1 };
                }
                else if (path === '/api/v1/auth/feishu/qr/poll') {
                    if (qrPollDelay) await new Promise(resolve => setTimeout(resolve, qrPollDelay));
                    if (qrComplete && qrPurpose === 'key_reveal') data = { status: 'verified', proof: 'fixture-proof-'.padEnd(43, 'a') };
                    else if (qrComplete) { signedIn = true; data = { status: 'complete', return_to: qrReturnTo }; }
                    else data = { status: 'pending', interval: 1 };
                }
                else if (path === '/api/v1/auth/feishu/qr/cancel') { qrCancels++; data = { status: 'cancelled' }; }
                else if (path === '/api/v1/auth/feishu/authorize') {
                    if (authorizeFailed) { status = 503; data = { error: { code: 'feishu_unavailable', message: '飞书授权暂不可用，请重试' } }; }
                    else { signedIn = true; loginReturnTo = body.return_to; data = { url: origin + body.return_to }; }
                }
                else if (path === '/api/v1/users') data = { items: [{ ...user, status: 2, version: 0, department_ids: ['10', '11'] }], total: 1, page: 1, page_size: 10 };
                else if (path === '/api/v1/roles') data = [{ ...role, data_scope: 'self' }];
                else if (path === '/api/v1/system/navigation' || path === '/api/v1/system/menus' && request.method === 'GET') data = menus;
                else if (path === '/api/v1/system/catalog') data = { routes: Object.fromEntries(menus.map(menu => [menu.path, menu.name])), icons: ['menu'], ai_resources:[{key:'mcp_server:WMS',name:'WMS MCP'},{key:'tool:WMS:stock',name:'查询库存',parent:'mcp_server:WMS'}], permissions: [{ code: 'department:read', name: '部门管理', admin_only: false }] };
                else if (path === '/api/v1/system/resources' && request.method==='GET') {
                    const page = new URL(request.url, 'http://fixture').searchParams.get('page');
                    data={items:operation?[page==='3'?{...operation,name:'第三页操作'}:operation]:[],total:operation?21:0,menus:[{id:'3',name:'角色管理'}]};
                } else if (path === '/api/v1/system/resources' && request.method==='POST') {
                    operation={...body,id:'501',menu_name:'角色管理',builtin:0,protected:false};
                    data={id:operation.id};
                } else if (path === '/api/v1/system/resources/501') {
                    operation=request.method==='DELETE'?undefined:{...operation,...body,version:body.version+1};
                    data={id:'501'};
                }
                else if (path === '/api/v1/system/roles') data = [role];
                else if (path.startsWith('/api/v1/skills')) {
                    skillRequests.push({ path, method: request.method, body, publish: new URL(request.url, 'http://fixture').searchParams.get('publish_now') });
                    const paged = items => ({ items, total: items.length, page: 1, page_size: 10 });
                    if (path === '/api/v1/skills/options') data = { roles: [{ id: '1', name: '测试员工' }],
                        tools: new URL(request.url, 'http://fixture').searchParams.get('include_tools') === 'false' ? [] : Array.from({ length: 45 }, (_, index) => ({ name: `query_${index}`, title: `合成工具${index}` })) };
                    else if (path === '/api/v1/skills/available') data = paged(skillPublished && skillDraft.status === 1 ? [skillPublished] : []);
                    else if (path === '/api/v1/skills/available/801') data = skillPublished;
                    else if (path === '/api/v1/skills' && request.method === 'POST') {
                        skillDraft = { ...body, id: '801', status: 0, version: 0, published_version: 0, role_ids: [] };
                        data = { id: '801' };
                    } else if (path === '/api/v1/skills') data = paged(skillDraft ? [skillDraft] : []);
                    else if (path === '/api/v1/skills/801' && request.method === 'PUT') {
                        skillLogs.unshift({ id: 'log-edit', request_id: 'request-edit', skill_name: body.name, action: 'skill:edit', actor: '测试员工', created_at: '2026-12-24T08:00:00Z', details: { changes: { name: { before: skillDraft.name, after: body.name } } } });
                        Object.assign(skillDraft, body, { pending: true, version: body.version + 1 }); data = {};
                    } else if (path === '/api/v1/skills/801') data = skillDraft;
                    else if (path === '/api/v1/skills/801/roles') { skillDraft.role_ids = body.role_ids; skillDraft.version++; data = {}; }
                    else if (path === '/api/v1/skills/801/publish') {
                        skillDraft.pending = false; skillDraft.status = 1; skillDraft.version++; skillDraft.published_version++;
                        skillPublished = { ...skillDraft, version: skillDraft.published_version, version_id: String(810 + skillDraft.published_version) };
                        skillVersions.unshift(skillPublished); data = {};
                    } else if (path === '/api/v1/skills/801/disable') { skillDraft.status = 2; skillDraft.version++; data = {}; }
                    else if (path === '/api/v1/skills/801/versions') data = paged(skillVersions);
                    else if (path === '/api/v1/skills/audits') data = paged(skillLogs);
                    else { unknownRequests.push(path); status = 404; data = {}; }
                }
                else if (path === '/api/v1/system/dictionaries/skill_action') data = [
                    { value: 2, label: '修改技能草稿' }, { value: 99, label: '未绑定动作' }, { value: 1, label: '创建技能' }
                ];
                else if (path === '/api/v1/system/dictionaries/mcp_call_status') data = [{ value: 2, label: '调用完成' }];
                else if (path.startsWith('/api/v1/system/dictionaries/')) data = [];
                else if (path === '/api/v1/system/dictionary-types') data = [{ id: '901', name: '合成分类', code: 'fixture', status: 1, version: 1 }];
                else if (path === '/api/v1/system/dictionary-types/901/items') data = [{ id: '902', label: '合成选项', value: 3, status: 1, version: 1, sort_order: 1 }];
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
                else if (path.startsWith('/api/v1/mcp/')) {
                    mcpRequests.push({ path, method: request.method, body });
                    if (path === '/api/v1/mcp/business/bindings') data = { items: [] };
                    else if (path === '/api/v1/mcp/business/authorization') data = { status: 'unbound', account: null, expires_at: null, ready: true };
                    else if (path === '/api/v1/mcp/servers' && request.method === 'POST') {
                        mcpServer = { ...body, id: '610', status: 0, version: 0 }; data = { id: '610' };
                    } else if (path === '/api/v1/mcp/servers') data = { items: mcpServer ? [mcpServer] : [] };
                    else if (path === '/api/v1/mcp/servers/610/edit') {
                        Object.assign(mcpServer, body); data = { version: ++mcpServer.version };
                    }
                    else if (path === '/api/v1/mcp/servers/610/enable') { mcpServer.status = 1; mcpServer.version++; data = { status: 'enabled' }; }
                    else if (path === '/api/v1/mcp/servers/610/discover') {
                        mcpTool = { id: '611', server_id: '610', server_name: mcpServer.name, name: 'search_public', digest: 'fixture-digest',
                            status: 0, server_status: 1, version: 0, available: false, acl: { users: [], roles: [], departments: [] }, review_note: '',
                            snapshot: { name: 'search_public', inputSchema: { type: 'object', properties: { query: { type: 'string' } }, required: ['query'], additionalProperties: false }, annotations: { readOnlyHint: true } } };
                        data = { discovered: 1, added: 1 };
                    } else if (path === '/api/v1/mcp/tools') data = { items: mcpTool ? [mcpTool] : [] };
                    else if (path === '/api/v1/mcp/tools/611/publish') { Object.assign(mcpTool, { status: 1, version: 1, available: true, acl: body.acl, review_note: body.review_note }); data = { status: 'published' }; }
                    else if (path === '/api/v1/mcp/tools/611/call') {
                        mcpCall = { id: '612', tool_id: '611', source: 'manual', tool_name: 'search_public', user_name: '调用测试员', user_id: '101', status: 2, request_key: body.request_key, request_id: 'fixture-request', elapsed_ms: 1, result_bytes: 20, error_code: '', created_at: '2026-12-23T00:00:00Z' };
                        if (mcpUncertain) { status = 503; data = { error: { code: 'fixture_uncertain', message: '合成调用结果不明' } }; }
                        else data = { id: '612', status: 2, replayed: false, result: { content: [{ type: 'text', text: '<script>window.mcpInjected=true</script>合成工具结果' }] } };
                    } else if (path.startsWith('/api/v1/mcp/tools/611/calls/')) data = { id: '612', status: 2, replayed: true, result: null };
                    else if (path === '/api/v1/mcp/calls') data = { items: mcpCall ? [mcpCall] : [], total: mcpCall ? 1 : 0, page: 1 };
                    else if (path === '/api/v1/mcp/audits') data = { items: [{ id: '613', action: 'tool:publish', target_id: '611', request_id: 'fixture-audit', details: {}, created_at: '2026-12-23T00:00:00Z' }], total: 1, page: 1 };
                    else { unknownRequests.push(path); status = 404; data = {}; }
                }
                else if (path === '/api/v1/chat/route') data = { mode:'chat' };
                else if (path === '/api/v1/chat/knowledge-bases') data = {configured:false, items:[]};
                else if (path === '/api/v1/chat/models') data = { items: [{ code: 'fixture-chat', name: '隔离模型', actual_model: 'fixture', max_tokens: 16, currency: 'CNY' }] };
                else if (path === '/api/v1/chat/conversations' && request.method === 'POST') {
                    chatConversation = { id: '901', title: body.title, version: 0, active_run_id: null, updated_at: '2026-12-23T00:00:00Z', has_more: false, messages: [] };
                    data = { id: chatConversation.id };
                }
                else if (path === '/api/v1/chat/conversations') data = { items: chatConversation ? [chatConversation] : [], total: chatConversation ? 1 : 0, page: 1 };
                else if (path === '/api/v1/chat/conversations/901/agent-runs') data={items:agentConversationCards,total:agentConversationCards.length};
                else if (path === '/api/v1/chat/conversations/901/runs') {
                    if (chatUncertain) { status = 503; data = { error: { code: 'fixture_uncertain', message: '合成提交结果不明' } }; }
                    else {
                        const runId = String(902 + chatRequests.filter(item => item.path.endsWith('/runs')).length);
                        if (!body.regenerate) chatConversation.messages.push({ id: runId + '1', sequence: chatConversation.messages.length + 1, role: 'user', created_at: '2026-12-24T04:00:01Z', content: body.content, run_id: runId, in_context: true, model: body.model, actual_model: 'fixture', status: 'succeeded' });
                        chatRun = { id: runId, conversation_id: '901', message_id: runId + '2', status: chatStreaming ? 'running' : 'succeeded', content: chatStreaming ? '合成部分回答' : '合成回答<script>window.fixtureInjected=true</script>', model: body.model, actual_model: 'fixture', cancel_requested: false, attempt_id: runId, error_code: '', error_message: '', usage: { prompt_tokens: 10, completion_tokens: 2, cost_amount: chatStreaming ? null : '0.0001', currency: 'CNY', pending: chatStreaming } };
                        chatConversation.active_run_id = chatStreaming ? runId : null;
                        chatConversation.messages.push({ id: chatRun.message_id, sequence: chatConversation.messages.length + 1, role: 'assistant', created_at: '2026-12-24T04:00:02Z', content: chatRun.content, run_id: runId, in_context: !chatStreaming, model: body.model, actual_model: 'fixture', status: chatRun.status });
                        data = { id: runId, replayed: false };
                    }
                }
                else if (/^\/api\/v1\/chat\/runs\/\d+\/events$/.test(path)) {
                    response.writeHead(200, { 'Content-Type': 'text/event-stream' });
                    response.end(`event: message.delta\ndata: ${JSON.stringify(chatRun)}\n\n`);
                    return;
                }
                else if (/^\/api\/v1\/chat\/runs\/\d+\/stop$/.test(path)) {
                    chatRun.status = 'cancelled'; chatRun.cancel_requested = true;
                    chatConversation.active_run_id = null;
                    chatConversation.messages.at(-1).status = 'cancelled'; data = {};
                }
                else if (/^\/api\/v1\/chat\/runs\/\d+$/.test(path)) data = chatRun;
                else if (path === '/api/v1/chat/conversations/901' && request.method === 'DELETE') { chatConversation = undefined; data = {}; }
                else if (path === '/api/v1/chat/conversations/901') data = chatConversation;
                else if (path === '/api/v1/budget-currency') data = { currency: 'CNY', usd_cny: rateAvailable ? '7' : '0', rate_available: rateAvailable, source: '隔离ECB参考汇率', rate_date: rateAvailable ? '2026-12-23' : null, version: 1 };
                else if (path === '/api/v1/admin/company-model-budgets') data = [{ currency: 'CNY', monthly_limit: '70.00', status: 1, version: 1 }];
                else if (/^\/api\/v1\/admin\/(deepseek|qwen)$/.test(path)) data = providerFixture[path.split('/').at(-1)];
                else if (path === '/api/v1/admin/deepseek/models' && request.method === 'POST') {
                    providerFixture.deepseek.models.push({ id: body.model_code, name: body.name, status: body.status, version: 1, max_output_tokens: body.debug_max_tokens });
                    data = providerFixture.deepseek;
                }
                else if (path === '/api/v1/admin/model-products') data = { items: [{ id: '501', code: 'fixture-chat', name: '隔离模型', available: true, status: 1, route: fixtureRoute }], total: 1 };
                else if (path === '/api/v1/admin/model-deployments') data = [
                    { id: '801', provider: 'deepseek', model: 'deepseek-flash', name: '合成主部署' },
                    { id: '802', provider: 'qwen', model: 'qwen-plus', name: '合成备用部署' },
                ];
                else if (path === '/api/v1/admin/model-products/publish') data = { id: '501', route_id: '601', route_version: 1 };
                else if (path === '/api/v1/model-catalog') data = { items: [{ id: '501', code: 'fixture-chat', name: '隔离模型', available: true, route: { id: '601', version: 1, provider: 'fixture', model: 'fixture-chat', destination: 'https://fixture.invalid', data_policy: '合成文本', fallback: '无' } }], total: 1 };
                else if (path === '/api/v1/model-applications' && request.method === 'POST') {
                    status = applicationFailure ? 401 : 201;
                    data = applicationFailure ? { error: { code: 'request_validation_failed', message: '合成申请校验错误' } } : { id: '701' };
                }
                else if (/^\/api\/v1\/(admin|department)\/model-usage\/trend$/.test(path)) {
                    const query = new URL(request.url, 'http://fixture').searchParams;
                    const days = Number(query.get('days'));
                    status = trendFailure ? 503 : 200;
                    data = trendFailure ? { error: { code: 'fixture_trend_unavailable', message: '合成趋势读取失败' } } : {
                        days, currency: query.get('currency'), points: Array.from({ length: days }, (_, i) => ({
                            date: `2026-12-${String(i + 1).padStart(2, '0')}`, calls: i === days - 1 ? 2 : 0,
                            input_tokens: i === days - 1 ? 10 : 0, output_tokens: i === days - 1 ? 3 : 0,
                            cost: i === days - 1 ? '0.25' : '0', cumulative_cost: i === days - 1 ? '0.25' : '0',
                            pending: '0', pending_calls: 0,
                        })),
                    };
                }
                else if (/^\/api\/v1\/admin\/invocation-(budgets|prices)$/.test(path)) data = { items: [], total: 0 };
                else if (path === '/api/v1/model-grants' && testGrantAvailable) data = { total: 1, items: [{
                    id: '900', product_code: 'fixture-chat', product_name: '合成测试模型', status: 'active', invocation_available: true,
                    valid_until: '2027-01-01T00:00:00Z', route: { provider: 'fixture', model: 'fixture-chat', destination: 'https://fixture.invalid' },
                }] };
                else if (path === '/api/v1/virtual-key/test-context') data = { remaining_amount: '1', reserve_per_call: '0.1', currency: 'CNY', max_tokens: 8 };
                else if (path === '/v1/chat/completions') {
                    modelTestRequests.push({ body, bearerMatches: request.headers.authorization === 'Bearer synthetic-revealed-key', idempotency: request.headers['idempotency-key'] });
                    data = { id: 'synthetic-completion', choices: [{ message: { content: 'OK' }, finish_reason: 'stop' }], usage: { prompt_tokens: 3, completion_tokens: 1, total_tokens: 4 } };
                }
                else if (path === '/api/v1/admin/model-applications') data = { items: [fixtureApproval], total: 1 };
                else if (path === '/api/v1/admin/model-applications/702/decisions') {
                    fixtureApproval.status = 'rejected'; data = fixtureApproval;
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
    signedIn=false;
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

test('Login validation shows one centered, dismissible tip without moving the form', async () => {
    signedIn = false;
    await navigate('/login', '账号密码登录');
    await waitFor("!!document.querySelector('input[name=username]:enabled')");
    await fill('input[name=username]', '');
    await fill('input[name=password]', '');
    const top = await evaluate("document.querySelector('form').getBoundingClientRect().top");
    await click('账号密码登录');
    await waitFor("!!document.querySelector('.ui-tip[role=alert]')");
    await click('账号密码登录');
    assert.equal(await evaluate("document.querySelectorAll('.ui-tip').length"), 1);
    assert.equal(await evaluate("document.activeElement.name"), 'username');
    assert.equal(await evaluate("document.querySelector('form').getBoundingClientRect().top"), top);
    assert.equal(await evaluate(`(() => {
        const rect = document.querySelector('.ui-tip').getBoundingClientRect();
        return Math.abs(rect.top - 40) <= 1 && Math.abs(rect.left + rect.width / 2 - document.documentElement.clientWidth / 2) <= 1;
    })()`), true);
    await evaluate("document.querySelector('.ui-tip button').click()");
    assert.equal(await evaluate("document.querySelector('.ui-tips')"), null);
    await click('账号密码登录');
    const start = Date.now();
    await waitFor("!!document.querySelector('.ui-tip[role=alert]')");
    await waitFor("!document.querySelector('.ui-tips')");
    assert.ok(Date.now() - start >= 4700);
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

test('Vue login lands on the fixed welcome page and mounts dynamic navigation', async () => {
    await command('Page.navigate', { url: origin + '/organization' });
    await waitFor("location.pathname === '/login' && document.body.innerText.includes('飞书扫码登录')");
    assert.equal(await evaluate('document.querySelectorAll("input[type=password], input[name=username]").length'), 2);
    qrComplete = true;
    await click('飞书扫码登录');
    await waitFor("location.pathname === '/' && document.body.innerText.includes('欢迎回来，测试员工') && !!document.querySelector('.app-menu a[href=\"/roles\"]')");
    assert.equal(qrReturnTo, '/');
    qrComplete = false;
    assert.equal(await evaluate("document.querySelector('.app-user').textContent.includes('测试员工')"), true);
    await navigate('/organization', '测试部门');
});

test('Service monitor shows four services, resource metrics and stateless checks', async () => {
    menus.push({ id: '307', parent_id: '0', name: '服务监控', path: '/services', kind: 2, icon: 'activity', visible: 1, status: 1 });
    try {
        await navigate('/', '业务 MCP 服务');
        await waitFor("document.body.innerText.split('已就绪').length === 5");
        assert.equal(await evaluate("document.body.innerText.includes('CPU 使用率')"), false);
        await navigate('/services', '部署服务器');
        await waitFor("document.body.innerText.includes('23.5%') && document.body.innerText.includes('最近检查')");
        const text = await evaluate("document.body.innerText");
        assert.match(text, /可用 4.0 GiB/);
        assert.match(text, /90.0%/);
        assert.equal(text.split('不适用').length, 4);
        await click('刷新');
        await waitFor("document.querySelector('[aria-live=polite][aria-busy=false]') !== null");
    } finally { menus.pop(); }
});

test('Feishu departments are read only even for a platform administrator', async () => {
    await navigate('/organization', '部门目录');
    assert.deepEqual(await evaluate('[...document.querySelectorAll("table[aria-label=部门目录] th")].map(item => item.textContent.trim())'), ['部门名称', '状态']);
    assert.equal(await evaluate('[...document.querySelectorAll("button")].some(el => /创建部门|编辑|保存/.test(el.textContent))'), false);
    assert.equal(await evaluate('document.querySelectorAll("dialog, input[name=name]").length'), 0);
});

test('Administrator sync refreshes the hierarchy and reports retained missing users', async () => {
    await click('同步飞书组织');
    await waitFor("!!document.querySelector('dialog[open]')");
    assert.equal(syncRequests, 0);
    await click('确认同步', 'document.querySelector("dialog")');
    await waitFor("document.body.innerText.includes('同步完成') && !!document.querySelector('[aria-label=展开测试部门]')");
    await evaluate("document.querySelector('[aria-label=展开测试部门]').click()");
    assert.equal(syncRequests, 1);
    assert.equal(await evaluate("document.body.innerText.includes('已保留原记录')"), true);
    assert.equal(await evaluate("document.body.innerText.includes('测试下级部门')"), true);
});

test('Sync failure is shown without replacing the existing directory', async () => {
    directorySyncFailed = true;
    await click('同步飞书组织');
    await waitFor("!!document.querySelector('dialog[open]')");
    await click('确认同步', 'document.querySelector("dialog")');
    await waitFor("document.body.innerText.includes('请开通部门组织架构读取权限')");
    assert.equal(await evaluate("document.body.innerText.includes('测试下级部门')"), true);
    assert.equal(await evaluate("document.body.innerText.includes('同步完成')"), false);
    assert.equal(await evaluate(`(() => {
        const button = document.querySelector('dialog[open] .ui-tip[role=alert] button');
        if (!button) return false;
        const rect = button.getBoundingClientRect();
        return button.contains(document.elementFromPoint(rect.left + rect.width / 2, rect.top + rect.height / 2));
    })()`), true);
    await click('关闭', 'document.querySelector("dialog")');
    await waitFor("!!document.querySelector('body > .ui-tips .ui-tip[role=alert]')");
    await evaluate("document.querySelector('.ui-tip button').click()");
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
    await waitFor('!!document.querySelector(".editor-page")');
    assert.equal(await evaluate('document.querySelector(".editor-page [name=status]").value'), '0');
    assert.equal(await evaluate('document.querySelector(".editor-page [name=permissions]").checked'), true);
    assert.equal(await evaluate(`document.querySelector('.editor-page [name=menu_ids][value="2"]').checked`), true);
    await evaluate('document.querySelector(".editor-page [name=permissions]").click(); document.querySelector(".editor-page form").reset()');
    assert.equal(await evaluate('document.querySelector(".editor-page [name=permissions]").checked'), true);
});

test('Operation resource create, detail, edit, disable, enable and delete', async () => {
    menus.push({id:'313',parent_id:'0',name:'资源管理',path:'/resources',kind:2,visible:1,status:1,icon:'boxes'});
    try {
        await navigate('/resources','暂无匹配的资源');
        await click('新增','document.querySelector(".page-actions")');
        await waitFor("!!document.querySelector('dialog input[name=name]')");
        await fill('dialog input[name=name]','测试操作');
        await fill('dialog input[name=code]','report:read');
        await evaluate("document.querySelector('dialog select[name=menu_id]').value='3'");
        const modal='document.querySelector("dialog")';
        await click('保存',modal);
        await waitFor("document.querySelector('tbody')?.innerText.includes('report:read')");
        assert.equal(operation.menu_id,'3');
        await fill('.table-pagination input[aria-label=跳转页码]','3');
        await click('跳转');
        await waitFor("document.querySelector('tbody')?.innerText.includes('第三页操作')");
        assert.equal(await evaluate("document.querySelector('tbody td').textContent"),'21');
        await fill('.table-pagination input[aria-label=跳转页码]','1');
        await evaluate("document.querySelector('.table-pagination input').dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true}))");
        await waitFor("document.querySelector('tbody')?.innerText.includes('测试操作')");
        await click('测试操作');
        await waitFor("document.querySelector('.editor-page')?.innerText.includes('资源详情')");
        await returnFromDetail();
        await click('编辑');
        await waitFor("document.querySelector('dialog input[name=code]')?.readOnly");
        await fill('dialog input[name=name]','新操作');
        await click('保存',modal);
        await waitFor("document.querySelector('tbody')?.innerText.includes('新操作')");
        for(const action of ['停用','启用','删除']){
            await click(action,'document.querySelector("tbody")');
            await waitFor("!!document.querySelector('dialog[open]')");
            await click('确认'+action,modal);
            await waitFor("!document.querySelector('dialog') && !document.body.innerText.includes('正在加载')");
            assert.equal(operation?.status,action==='删除'?undefined:action==='启用'?1:0);
        }
    } finally { menus.pop(); operation=undefined; }
});

test('Role MCP tool requires its server and clears with it', async () => {
    await navigate('/roles', '测试角色');
    await click('编辑');
    await waitFor("!!document.querySelector('.editor-page')");
    await click('MCP', 'document.querySelector(".editor-page")');
    await waitFor("document.querySelector('.editor-page').innerText.includes('查询库存')");
    const selector = "Array.from(document.querySelectorAll('.editor-page label')).filter(l=>['WMS MCP','查询库存'].includes(l.innerText.trim())).map(l=>l.querySelector('input'))";
    await evaluate(selector+'[1].click()');
    assert.deepEqual(await evaluate(selector+'.map(v=>v.checked)'), [true,true]);
    await evaluate(selector+'[0].click()');
    assert.deepEqual(await evaluate(selector+'.map(v=>v.checked)'), [false,false]);
});

test('Menu type reactivity serializes a number and removes the directory route field', async () => {
    await navigate('/menus', '菜单管理');
    await waitFor('!!document.querySelector(".ui-table tbody tr")');
    await click('新增', 'document.querySelector(".page-actions")');
    await waitFor('!!document.querySelector(".editor-page")');
    assert.equal(await evaluate("location.search.includes('form=new') && !document.querySelector('dialog') && !document.querySelector('.page-actions').getClientRects().length"), true);
    await evaluate('history.back()');
    await waitFor("!location.search && !document.querySelector('.editor-page') && !!document.querySelector('.page-actions').getClientRects().length");
    await evaluate('history.forward()');
    await waitFor("!!document.querySelector('.editor-page input[name=name]')");
    await fill('.editor-page [name=name]', '测试目录');
    await evaluate('(() => { const select = [...document.querySelectorAll(".editor-page select")].find(el => !el.name); select.value = "1"; select.dispatchEvent(new Event("change", { bubbles: true })); })()');
    await waitFor('!document.querySelector(".editor-page [name=path]")');
    await click('保存菜单', 'document.querySelector(".editor-page")');
    await waitFor('!document.querySelector(".editor-page")');
    await waitFor("document.querySelector('body > .ui-tips .ui-tip[role=status]')?.innerText.includes('保存成功')");
    const start = Date.now();
    await waitFor("!document.querySelector('.ui-tips')");
    assert.ok(Date.now() - start >= 2700);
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

test('Local password login remains available and opens welcome', async () => {
    await evaluate(`const username = document.querySelector('input[name=username]'); username.value = 'local_fixture'; username.dispatchEvent(new Event('input', { bubbles: true })); const password = document.querySelector('input[type=password]'); password.value = 'synthetic-password'; password.dispatchEvent(new Event('input', { bubbles: true }));`);
    await click('账号密码登录');
    await waitFor(`location.pathname === '/' && !!document.querySelector('.app-user')`);
    assert.equal(await evaluate(`document.querySelector('.app-user').textContent.includes('测试员工')`), true);
});

test('Confirmed inline QR establishes the browser session and opens welcome', async () => {
    signedIn = false;
    await command('Page.navigate', { url: origin + '/organization' });
    await waitFor("location.pathname === '/login' && document.body.innerText.includes('飞书扫码')");
    qrComplete = true;
    try {
        await click('飞书扫码登录');
        await waitFor("location.pathname === '/' && !!document.querySelector('.app-user')");
        assert.equal(qrReturnTo, '/');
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

test('Administrator legacy authorization URL redirects to catalog without employee application requests', async () => {
    menus.push(...[['10', '0', '', '工作空间', 1], ['20', '0', '', '资源管理', 1], ['102', '10', '/model-catalog', '模型目录', 2], ['103', '10', '/applications', '我的授权', 2], ['206', '20', '/team-usage', '员工用量', 2], ['207', '20', '/employee-keys', '员工密钥', 2], ['401', '10', '/api-keys', '访问密钥', 2]].map(([id, parent_id, path, name, kind]) => ({ id, parent_id, path, name, kind, icon: 'menu', visible: 1, status: 1 })));
    businessRequests.length = 0;
    await command('Page.navigate', { url: origin + '/applications' });
    await waitFor("location.pathname === '/model-catalog' && document.body.innerText.includes('隔离模型')");
    assert.equal(await evaluate("document.body.innerText.includes('申请记录') || document.body.innerText.includes('申请模型')"), false);
    assert.ok(businessRequests.some(item => item.path === '/api/v1/admin/model-products'));
    await click('隔离模型', 'document.querySelector("tbody")');
    await waitFor("document.querySelector('#publish-policy:disabled')?.value==='合成文本'");
    assert.equal(await evaluate("document.querySelector('.editor-page [name=code]:disabled').value"), 'fixture-chat');
    await returnFromDetail();
    assert.equal(businessRequests.some(item => item.path === '/api/v1/model-applications'), false);
});

test('Retired approval route does not request old approval records', async () => {
    businessRequests.length = 0;
    await command('Page.navigate', { url: origin + '/approvals' });
    await waitFor("document.readyState === 'complete' && !document.body.innerText.includes('申请审批')");
    assert.equal(businessRequests.some(item => item.path.includes('model-applications')), false);
});

test('Only the current menu group expands after navigation', async () => {
    await navigate('/model-catalog', '隔离模型');
    assert.deepEqual(await evaluate("[...document.querySelectorAll('.app-menu-group-title')].filter(el => el.getAttribute('aria-expanded') === 'true').map(el => el.textContent.trim())"), ['工作空间']);
});

test('Model connection combines providers, filters rows and creates a model through one form', async () => {
    const previousPermissions = user.permissions;
    user.permissions = [...previousPermissions, 'model:edit'];
    menus.push({ id: '201', parent_id: '20', path: '/models', name: '模型接入', kind: 2, icon: 'menu', visible: 1, status: 1 });
    try {
        await navigate('/models', 'qwen 合成型号');
        assert.equal(await evaluate("document.querySelectorAll('tbody tr').length"), 2);
        await fill('input[name=keyword]', 'qwen');
        await click('查询');
        assert.equal(await evaluate("document.querySelectorAll('tbody tr').length"), 1);
        await click('重置');
        await click('新增');
        await waitFor("!!document.querySelector('.editor-page input[name=model_code]')");
        await fill('input[name=model_code]', 'fixture-new');
        await fill('input[name=model_name]', '合成新增型号');
        await fill('input[name=limit]', '16');
        await click('保存', 'document.querySelector(".editor-page")');
        await waitFor("!document.querySelector('.editor-page') && document.querySelector('tbody').innerText.includes('合成新增型号')");
        assert.equal(businessRequests.findLast(item => item.path === '/api/v1/admin/deepseek/models').body.status, 0);
        await click('合成新增型号');
        await waitFor("document.querySelector('.editor-page')?.innerText.includes('模型详情')");
        assert.equal(await evaluate("document.querySelector('.editor-page [name=model_code]:disabled')?.value==='fixture-new' && !document.querySelector('.editor-page input[type=password]')"), true);
        await returnFromDetail();
        const models = providerFixture.deepseek.models;
        const originalCount = models.length;
        try {
            models.push(...Array.from({length: 11}, (_, i) => ({...models[0], id: 'extra-' + i, name: '分页型号' + i})));
            await navigate('/models', '分页型号0');
            assert.equal(await evaluate("document.querySelectorAll('tbody tr').length"), 10);
            await fill('.table-pagination input', '2');
            await click('跳转');
            await waitFor("document.querySelector('tbody tr td').textContent.trim()==='11'");
            await click('分页型号10', 'document.querySelector("tbody")');
            await waitFor("!!document.querySelector('.editor-page [name=model_code]:disabled')");
            await returnFromDetail();
            assert.equal(await evaluate("document.querySelector('.table-pagination input').value"), '2');
            await click('重置');
            assert.equal(await evaluate("document.querySelector('.table-pagination input').value"), '1');
        } finally { models.length = originalCount; }
    } finally { user.permissions = previousPermissions; }
});

test('Administrator personal Key stays separate and employee management supports revocation', async () => {
    await command('Page.navigate', { url: origin + '/api-keys' });
    await waitFor("location.pathname === '/api-keys' && document.body.innerText.includes('访问密钥')");
    await navigate('/employee-keys','员工密钥');
    await waitFor("location.pathname === '/employee-keys' && document.body.innerText.includes('合成员工')");
    assert.equal(await evaluate("document.body.innerText.includes('领取个人 Key')"), false);
    assert.equal(await evaluate("['user_id','public_id'].every(name => getComputedStyle(document.querySelector(`input[name=\"${name}\"]`).parentElement).display === 'flex')"), true);
    await fill('input[name=user_id]', '201');
    await fill('input[name=public_id]', 'aaa');
    await click('查询');
    await waitFor("!!document.querySelector('tbody button:not([disabled])')");
    await waitFor("document.querySelector('input[name=user_id]').value === '201'");
    assert.ok(businessRequests.some(item => item.path === '/api/v1/admin/virtual-keys' && new URLSearchParams(item.search).get('user_id') === '201'));
    await click('撤销');
    assert.equal(await evaluate("document.querySelector('dialog input[name=reason]').required"), false);
    await fill('dialog input[name=reason]', '合成泄露处置');
    await evaluate("document.querySelector('dialog input[type=checkbox]').click()");
    await click('确认撤销', "document.querySelector('dialog')");
    await waitFor("document.body.innerText.includes('密钥已撤销')");
    assert.ok(businessRequests.some(item => item.path.endsWith('/201/revoke') && item.body.reason === '合成泄露处置' && item.body.version === 1));
    fixtureKey.status = 'active';
});

test('Employee catalog shows role models without application actions', async () => {
    const previousPermissions = user.permissions;
    user.admin = false; user.role_ids = [1]; user.permissions = [];
    try {
        businessRequests.length = 0;
        await navigate('/model-catalog', '隔离模型');
        assert.equal(await evaluate("document.body.innerText.includes('申请使用')"), false);
        assert.ok(businessRequests.some(item => item.path === '/api/v1/model-catalog'));
        assert.equal(businessRequests.some(item => item.path.includes('model-applications')), false);
    } finally { user.admin = true; user.role_ids = [4]; user.permissions = previousPermissions; }
});

test('Employee home stays on welcome and team usage selects company or department scope', async () => {
    for (const [admin, roles, endpoint] of [[true, [4], '/api/v1/admin/model-usage'], [false, [2], '/api/v1/department/model-usage']]) {
        user.admin = admin; user.role_ids = roles; user.managed_department_ids = ['10'];
        businessRequests.length = 0;
        await navigate('/team-usage', '员工用量');
        await waitFor("document.body.innerText.includes('暂无调用记录')");
        assert.ok(businessRequests.some(item => item.path === endpoint));
    }
    await command('Page.navigate', { url: origin + '/' });
    await waitFor("location.pathname === '/' && document.body.innerText.includes('欢迎回来，测试员工')");
    user.admin = true; user.role_ids = [4]; user.managed_department_ids = [];
});

test('Employee Key never exposes a re-view action or stored plaintext', async () => {
    user.admin=false;user.role_ids=[1];
    try {
        const before=businessRequests.length;
        await navigate('/api-keys','明文不再提供回看');
        assert.equal(await evaluate("[...document.querySelectorAll('button')].some(v=>v.textContent.includes('扫码查看'))"),false);
        assert.equal(businessRequests.slice(before).some(v=>v.path.endsWith('/reveal')),false);
        assert.equal(await evaluate("!!document.querySelector('#one-time-key')"),false);
    } finally {user.admin=true;user.role_ids=[4];}
});

test('Expanded menu groups survive navigation to another parent and collapse only on request', async () => {
    await navigate('/model-catalog', '隔离模型');
    await click('资源管理');
    await evaluate("document.querySelector('.app-sidebar a[href=\"/employee-keys\"]').click()");
    await waitFor("location.pathname === '/employee-keys' && document.body.innerText.includes('合成员工')");
    assert.deepEqual(await evaluate("[...document.querySelectorAll('.app-menu-group-title[aria-expanded=true]')].map(el => el.textContent.trim())"), ['工作空间', '资源管理']);
    await click('工作空间');
    assert.equal(await evaluate("[...document.querySelectorAll('.app-menu-group-title')].find(el => el.textContent.trim() === '工作空间').getAttribute('aria-expanded')"), 'false');
});

test('Usage trends render charts, switch 7/30 days and keep the unified accounting currency', async () => {
    businessRequests.length = 0;
    await navigate('/team-usage', '员工用量');
    await waitFor("document.querySelectorAll('.usage-line-chart svg').length === 2");
    assert.equal(await evaluate("document.querySelectorAll('.usage-daily-table tbody tr').length"), 7);
    await click('近 30 天');
    await waitFor("document.querySelectorAll('.usage-daily-table tbody tr').length === 10 && document.querySelector('.usage-daily-table .table-pagination input')?.max==='3'");
    await evaluate("document.querySelector('.usage-daily-table summary').click()");
    const firstDay = await evaluate("document.querySelector('.usage-daily-table td').textContent");
    await fill('.usage-daily-table .table-pagination input', '3');
    await click('跳转', 'document.querySelector(".usage-daily-table")');
    assert.notEqual(await evaluate("document.querySelector('.usage-daily-table td').textContent"), firstDay);
    assert.deepEqual(await evaluate("[...document.querySelector('[aria-label=统计币种]').options].map(option => option.value)"), ['CNY']);
    for (const path of ['/api/v1/admin/model-usage', '/api/v1/admin/model-usage/trend']) {
        const request = businessRequests.findLast(item => item.path === path);
        assert.equal(new URLSearchParams(request.search).get('days'), '30');
        assert.equal(new URLSearchParams(request.search).get('currency'), 'CNY');
    }
    await command('Page.bringToFront');
    await evaluate("document.querySelector('.usage-line-chart rect[tabindex]').focus()");
    await waitFor("document.querySelector('.usage-chart-readout')?.innerText.includes('2026-12-01')");
    assert.equal(await evaluate("document.querySelector('.usage-chart-readout')?.innerText.includes('2026-12-01')"), true,
        JSON.stringify(await evaluate("({ focused: document.activeElement?.outerHTML, readout: document.querySelector('.usage-chart-readout')?.innerText })")));
    assert.equal(await evaluate("document.querySelectorAll('.app-timezone').length"), 0);
});

test('Trend failures display an error and refresh recovers the chart', async () => {
    trendFailure = true;
    await navigate('/team-usage', '员工用量');
    await waitFor("document.body.innerText.includes('合成趋势读取失败')");
    const before = businessRequests.filter(item => item.path.endsWith('/model-usage/trend'));
    trendFailure = false;
    await click('重试', 'document.querySelector(".usage-trends")');
    await waitFor("document.querySelectorAll('.usage-line-chart svg').length === 2");
    assert.equal(await evaluate("document.body.innerText.includes('合成趋势读取失败')"), false);
    const after = businessRequests.filter(item => item.path.endsWith('/model-usage/trend'));
    assert.equal(after.length, before.length + 1);
    assert.equal(after.at(-1).path + after.at(-1).search, before.at(-1).path + before.at(-1).search);
    assert.equal(await evaluate("!!document.querySelector('.usage-trends button') && [...document.querySelectorAll('.usage-trends button')].some(button => button.textContent.trim() === '重试')"), false);
});

test('Cost trends render daily and cumulative cost separately from budget configuration', async () => {
    menus.push({ id: '204', parent_id: '20', path: '/invocation-settings', name: '预算费率', kind: 2, icon: 'menu', visible: 1, status: 1 });
    await navigate('/invocation-settings', '预算费率');
    await waitFor("document.querySelectorAll('.usage-line-chart polyline').length === 2");
    assert.equal(await evaluate("document.body.innerText.includes('区间成本不等于月度预算消耗') && !document.body.innerText.includes('部门与员工预算')"), true);
    await click('近 30 天');
    await waitFor("document.querySelectorAll('.usage-daily-table tbody tr').length === 10 && document.querySelector('.usage-daily-table .table-pagination input')?.max==='3'");
    await evaluate("document.querySelector('.usage-daily-table summary').click()");
    const firstDay = await evaluate("document.querySelector('.usage-daily-table td').textContent");
    await fill('.usage-daily-table .table-pagination input', '3');
    await click('跳转', 'document.querySelector(".usage-daily-table")');
    assert.notEqual(await evaluate("document.querySelector('.usage-daily-table td').textContent"), firstDay);
});

test('Profile password form validates confirmation, retains login on errors and clears values after success', async () => {
    menus.push({ id: '402', parent_id: '10', path: '/security', name: '个人资料', kind: 2, icon: 'menu', visible: 1, status: 1 });
    for (const admin of [true, false]) {
        user.admin = admin; user.role_ids = admin ? [4] : [1];
        await navigate('/security', '部门与角色');
        assert.equal(await evaluate("document.body.innerText.includes('测试部门') && document.body.innerText.includes('测试角色')"), true);
        await click('修改密码');
        await fill('input[name=current_password]', 'synthetic-old');
        await fill('input[name=new_password]', 'synthetic-new');
        await fill('input[name=confirm_password]', 'synthetic-different');
        const before = passwordRequests.length;
        await click('保存新密码');
        await waitFor("document.body.innerText.includes('两次输入的新密码不一致')");
        assert.equal(passwordRequests.length, before);
        await fill('input[name=confirm_password]', 'synthetic-new');
        passwordFailure = true;
        await click('保存新密码');
        await waitFor("document.body.innerText.includes('原密码不正确')");
        assert.equal(await evaluate('location.pathname'), '/security');
        passwordFailure = false;
        await click('保存新密码');
        await waitFor("document.querySelector('.ui-tip[role=status]')?.innerText.includes('密码已修改') && !document.querySelector('dialog')");
        await waitFor("[...document.querySelectorAll('button')].some(button => button.textContent.trim() === '修改密码' && !button.disabled)");
        assert.deepEqual(passwordRequests.at(-1), { current_password: 'synthetic-old', new_password: 'synthetic-new' });
        await click('修改密码');
        assert.equal(await evaluate("[...document.querySelectorAll('dialog input')].every(input => input.value === '')"), true);
        await click('关闭', "document.querySelector('dialog')");
    }
    user.admin = true; user.role_ids = [4];
});

test('Key rotation requires explicit confirmation and closes without issuing', async () => {
    user.admin=false;user.role_ids=[1];
    try {
        await navigate('/api-keys','访问密钥');
        const before=businessRequests.filter(v=>v.method==='POST').length;
        await waitFor("[...document.querySelectorAll('button')].some(button=>button.textContent.trim()==='轮换个人 Key'&&!button.disabled)");
        await click('轮换个人 Key');
        await waitFor("!!document.querySelector('dialog input[name=valid_until]')");
        assert.equal(await evaluate("document.querySelector('dialog input[type=checkbox]').checked"),false);
        await evaluate("document.querySelector('dialog button[aria-label=关闭弹窗]').click()");
        assert.equal(businessRequests.filter(v=>v.method==='POST').length,before);
    } finally {user.admin=true;user.role_ids=[4];}
});

test('Key test can close by pointer before dispatch without retaining plaintext', async () => {
    user.admin=false;user.role_ids=[1];testGrantAvailable=true;
    const before=modelTestRequests.length;
    try {
        await navigate('/api-keys','访问密钥');await click('测试调用');
        await waitFor("!!document.querySelector('dialog input[type=password]')");
        await fill('dialog input[type=password]','synthetic-revealed-key');
        const point=await evaluate("(()=>{const b=document.querySelector('dialog button[aria-label=关闭弹窗]').getBoundingClientRect();return {x:b.x+b.width/2,y:b.y+b.height/2};})()");
        await command('Input.dispatchMouseEvent',{type:'mousePressed',...point,button:'left',clickCount:1});
        await command('Input.dispatchMouseEvent',{type:'mouseReleased',...point,button:'left',clickCount:1});
        await waitFor("!document.querySelector('dialog')");
        assert.equal(modelTestRequests.length,before);
        assert.equal(await evaluate("JSON.stringify(localStorage).includes('synthetic-revealed-key')||JSON.stringify(sessionStorage).includes('synthetic-revealed-key')"),false);
    } finally {user.admin=true;user.role_ids=[4];testGrantAvailable=false;}
});

test('Key test sends nothing on opening, requires saved Key and confirmation, then clears plaintext', async () => {
    user.admin = false; user.role_ids = [1]; testGrantAvailable = true;
    const before = modelTestRequests.length;
    try {
        await navigate('/api-keys', '访问密钥');
        await waitFor("[...document.querySelectorAll('button')].some(button => button.textContent.trim() === '测试调用' && !button.disabled)");
        await click('测试调用');
        await waitFor("document.body.innerText.includes('当月可用预算')");
        assert.equal(modelTestRequests.length, before);
        assert.equal(await evaluate("[...document.querySelectorAll('button')].find(button => button.textContent.trim() === '发送测试请求').disabled"), true);
        await fill('dialog input[type=password]','synthetic-revealed-key');
        assert.equal(modelTestRequests.length, before);
        assert.equal(await evaluate("[...document.querySelectorAll('button')].find(button => button.textContent.trim() === '发送测试请求').disabled"), true);
        await evaluate("document.querySelector('.ui-modal input[type=checkbox]').click()");
        await click('发送测试请求');
        await waitFor("document.body.innerText.includes('调用成功') && document.querySelector('dialog input[type=password]').value === ''");
        assert.equal(modelTestRequests.length, before + 1);
        const request = modelTestRequests.at(-1);
        assert.equal(request.bearerMatches, true);
        assert.match(request.idempotency, /^[0-9a-f-]{36}$/);
        assert.deepEqual(request.body, { model: 'fixture-chat', messages: [{ role: 'user', content: '请回复 OK' }], max_tokens: 8, stream: false });
        assert.equal(await evaluate("[...document.querySelectorAll('button')].find(button => button.textContent.trim() === '发送测试请求').disabled"), true);
        await click('关闭', "document.querySelector('.ui-modal')");
        assert.equal(await evaluate("JSON.stringify(localStorage).includes('synthetic-revealed-key') || JSON.stringify(sessionStorage).includes('synthetic-revealed-key')"), false);
    } finally { qrComplete = false; testGrantAvailable = false; user.admin = true; user.role_ids = [4]; }
});

test('Budget configuration shows one shared amount in two currencies and only edits the accounting currency', async () => {
    menus.push({ id: '208', parent_id: '20', path: '/budget-settings', name: '预算配置', kind: 2, icon: 'menu', visible: 1, status: 1 });
    await navigate('/budget-settings', '自动汇率');
    await waitFor("document.body.innerText.includes('CNY · 70.00') && document.body.innerText.includes('USD · 10.00')");
    assert.equal(await evaluate("document.body.innerText.includes('两种币种共用额度，按 CNY 记账') && document.body.innerText.includes('2026-12-23')"), true);
    assert.equal(await evaluate("[...document.querySelectorAll('button')].filter(button => button.textContent.trim() === '配置预算').length"), 1);
    await waitFor("[...document.querySelectorAll('button')].some(b=>b.textContent.trim()==='新增' && !b.disabled)");
    await click('新增');
    await waitFor("!!document.querySelector('.editor-page #invocation-budget')");
    assert.equal(await evaluate("document.querySelector('.editor-actions button[type=submit]').form.id"), 'invocation-budget');
    await click('取消', 'document.querySelector(".editor-page")');
    await waitFor("!document.querySelector('.editor-page')");
    await click('配置预算');
    await waitFor("!!document.querySelector('dialog[open] input[name=amount]')");
    assert.equal(await evaluate("document.querySelector('dialog input[name=amount]').value"), '70.00');
    await click('关闭', 'document.querySelector("dialog")');
});

test('Unavailable rate keeps the accounting amount and marks converted amount unavailable', async () => {
    rateAvailable = false;
    try {
        await navigate('/budget-settings', '汇率暂不可用');
        await waitFor("document.body.innerText.includes('CNY · 70.00') && document.body.innerText.includes('USD · 暂无法折算')");
        assert.equal(await evaluate("[...document.querySelectorAll('button')].filter(button => button.textContent.trim() === '配置预算').length"), 1);
    } finally { rateAvailable = true; }
});

test('Chat creates directly, sends with Enter, escapes HTML and refreshes without another model request', async () => {
    signedIn = true;
    if (!menus.some(item => item.id === '10')) menus.push({ id: '10', parent_id: '0', name: '工作空间', kind: 1, icon: 'menu', visible: 1, status: 1 });
    menus.push({ id: '105', parent_id: '10', path: '/chat', name: 'Chat 对话', kind: 2, icon: 'menu', visible: 1, status: 1 });
    chatRequests.length = 0;
    await navigate('/chat', '今天有什么可以帮你');
    await click('新对话', 'document.querySelector(".chat-stage-title")');
    await waitFor("location.pathname === '/chat/901' && !!document.querySelector('.chat-composer textarea')");
    assert.equal(await evaluate("!!document.querySelector('dialog[open]')"), false);
    await waitFor("document.querySelector('#chat-model')?.value === 'fixture-chat'");
    assert.equal(await evaluate("document.querySelector('#chat-mode').innerText.trim()"), '普通对话');
    assert.equal(await evaluate("document.querySelector('#chat-model option').textContent"), '隔离模型');
    await fill('.chat-composer textarea', '合成问题');
    for (const options of ["shiftKey: true", "isComposing: true"]) {
        await evaluate(`document.querySelector('.chat-composer textarea').dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', ${options}, bubbles: true }))`);
        assert.equal(chatRequests.filter(item => item.path.endsWith('/runs')).length, 0);
    }
    await evaluate("document.querySelector('.chat-composer textarea').dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true }))");
    await waitFor("document.querySelector('.chat-messages')?.innerText.includes('合成回答') && !document.querySelector('[aria-label=发送消息][aria-busy=true]')");
    assert.equal(chatRequests.filter(item => item.path.endsWith('/runs')).length, 1);
    assert.equal(await evaluate("window.fixtureInjected === true || !!document.querySelector('.chat-markdown script')"), false);
    // 从首页进入会话后立即打开详情，不能依赖刷新来重新绑定路由。
    const conversationUrl = await evaluate('location.href');
    for (const action of ['调用链路', '用量详情']) {
        await click(action);
        await waitFor("!!document.querySelector('dialog[open] button[aria-label=关闭弹窗]:enabled')");
        assert.equal(await evaluate('location.href'), conversationUrl);
        await closeChatDetails();
        assert.equal(await evaluate('location.href'), conversationUrl);
    }
    const previousLoad = await evaluate('performance.timeOrigin');
    await command('Page.reload');
    await waitFor(`performance.timeOrigin !== ${previousLoad} && document.querySelector('.chat-messages')?.innerText.includes('合成回答')`);
    assert.equal(chatRequests.filter(item => item.path.endsWith('/runs')).length, 1);
});

test('Chat question and answer show separate exact timestamps and a compact actual execution flow', async () => {
    assert.deepEqual(await evaluate('[...document.querySelectorAll(".chat-message-time")].map(el => el.dateTime)'),
        ['2026-12-24T04:00:01Z', '2026-12-24T04:00:02Z']);
    chatRun.execution_trace = [
        { id: '1', kind: 'discovery', name: 'tools/list', title: '发现可用 MCP 工具', status: 'succeeded', tool_count: 4, duration_ms: 10 },
        { id: '2', kind: 'model', name: 'deepseek-flash', title: '模型生成', status: 'succeeded', round: 1, tool_calls: 1, duration_ms: 100 },
        { id: '3', kind: 'mcp', name: 'list_owners', title: '查询货主', status: 'succeeded', business_system: 'AMS', server: 'AMS 业务查询服务', parent_id: '2', current: 2, total: 45, returned: 20, has_more: true, next_page: 3, duration_ms: 200 },
        { id: '4', kind: 'model', name: 'deepseek-flash', title: '模型生成', status: 'succeeded', round: 2, tool_calls: 0, duration_ms: 100 },
    ];
    const before = chatRequests.filter(item => item.path.endsWith('/runs')).length;
    await click('调用链路');
    await waitFor('document.querySelectorAll(".chat-trace-node").length === 4');
    assert.equal(await evaluate('document.querySelectorAll(".chat-trace-arrow").length'), 3);
    assert.equal(await evaluate('document.querySelector(".chat-trace-details").open'), false);
    assert.match(await evaluate('document.querySelector(".chat-trace-flow").innerText'), /查询货主/);
    assert.match(await evaluate('document.querySelector(".chat-trace-flow").innerText'), /45/);
    await evaluate('document.querySelector(".chat-trace-details summary").click()');
    assert.equal(await evaluate('document.querySelector(".chat-trace-details").open'), true);
    assert.equal(chatRequests.filter(item => item.path.endsWith('/runs')).length, before);
    await closeChatDetails();
});

test('Chat uncertain retry preserves the request key and regeneration makes a distinct request', async () => {
    chatUncertain = true;
    try {
        await fill('.chat-composer textarea', '合成重试问题');
        await evaluate("document.querySelector('.chat-composer').requestSubmit()");
        await waitFor("document.body.innerText.includes('合成提交结果不明')");
        const first = chatRequests.filter(item => item.path.endsWith('/runs')).at(-1).body;
        chatUncertain = false;
        await click('恢复本轮提交');
        await waitFor("!document.querySelector('[aria-label=发送消息][aria-busy=true]') && document.querySelector('.chat-messages')?.innerText.includes('合成重试问题')");
        assert.deepEqual(chatRequests.filter(item => item.path.endsWith('/runs')).at(-1).body, first);
        await evaluate("document.querySelector('[aria-label=重新生成回答]').click()");
        await waitFor("!!document.querySelector('dialog[open]')");
        const before = chatRequests.filter(item => item.path.endsWith('/runs')).length;
        await click('确认重新生成', 'document.querySelector("dialog")');
        await waitFor("!document.querySelector('dialog[open]')");
        const requests = chatRequests.filter(item => item.path.endsWith('/runs'));
        assert.equal(requests.length, before + 1);
        assert.equal(requests.at(-1).body.regenerate, true);
        assert.notEqual(requests.at(-1).body.request_key, first.request_key);
    } finally { chatUncertain = false; }
});

test('Chat restores backup identity and displays pending primary separately from settled backup', async () => {
    const before = chatRequests.filter(item => item.path.endsWith('/runs')).length;
    const primary = { id: 'primary-attempt', routing: { actual_deployment: { provider: 'deepseek', model: 'primary-model' }, fallback_reason: '', provider_request_id: 'primary-vendor' },
        pending: true, error_code: 'model_timeout', prompt_tokens: 0, completion_tokens: 0, reserved_amount: '0.20', currency: 'CNY', cost_amount: null };
    const backup = { id: 'backup-attempt', routing: { actual_deployment: { provider: 'qwen', model: 'backup-model' }, fallback_reason: 'model_timeout', provider_request_id: 'backup-vendor' },
        pending: false, error_code: '', prompt_tokens: 10, completion_tokens: 2, reserved_amount: '0.30', currency: 'CNY', cost_amount: '0.10' };
    Object.assign(chatRun, { fallback: true, fallback_reason: 'model_timeout', root_attempt_id: primary.id,
        actual_model: 'backup-model', attempt_id: backup.id, attempts: [primary, backup] });
    Object.assign(chatConversation.messages.at(-1), { actual_model: 'backup-model', fallback: true });
    await navigate('/chat/901', '已切换备用');
    assert.equal(await evaluate("document.querySelector('.chat-assistant-heading:last-of-type')?.innerText.includes('backup-model') || document.querySelector('.chat-messages').innerText.includes('backup-model')"), true);
    await evaluate("[...document.querySelectorAll('button')].filter(button => button.textContent.trim() === '用量详情').at(-1).click()");
    await waitFor("document.querySelector('dialog[open]')?.innerText.includes('备用尝试')");
    const text = await evaluate("document.querySelector('dialog[open]').innerText");
    for (const expected of ['主尝试：deepseek / primary-model', '备用尝试：qwen / backup-model', '费用待核对，保留预占 0.20 CNY', '估算成本：0.10 CNY', 'model_timeout', primary.id, backup.id]) {
        assert.ok(text.includes(expected), `Missing usage detail: ${expected}`);
    }
    assert.equal(await evaluate("document.querySelector('[title=backup-vendor]')?.textContent.includes('backup-attempt')"), true);
    assert.equal(chatRequests.filter(item => item.path.endsWith('/runs')).length, before);
    await closeChatDetails();
});

test('Chat smooths streamed text without splitting emoji and restores history immediately', async () => {
    const before = chatRequests.filter(item => item.path.endsWith('/runs')).length;
    const original = { ...chatRun };
    const message = chatConversation.messages.at(-1);
    const originalMessage = { ...message };
    const content = '逐字展示🙂' + '合成文本'.repeat(40) + '<script>window.fixtureInjected=true</script>';
    Object.assign(chatRun, { status: 'running', content });
    Object.assign(message, { status: 'running', content });
    chatConversation.active_run_id = chatRun.id;
    const text = "[...document.querySelectorAll('.chat-markdown')].at(-1)?.textContent.trimEnd()";
    try {
        await command('Page.reload');
        await waitFor(`(() => { const value = ${text}; return value && value.length < ${content.length} && ${JSON.stringify(content)}.startsWith(value); })()`);
        assert.equal(await evaluate(`/\\p{Surrogate}/u.test(${text})`), false);
        await waitFor(`${text} === ${JSON.stringify(content)}`);
        assert.equal(await evaluate('window.fixtureInjected === true'), false);
        Object.assign(chatRun, { status: 'succeeded' });
        Object.assign(message, { status: 'succeeded' });
        chatConversation.active_run_id = null;
        await command('Page.reload');
        await waitFor(`${text} === ${JSON.stringify(content)} && !document.querySelector('[aria-label=停止生成]')`);
        assert.equal(chatRequests.filter(item => item.path.endsWith('/runs')).length, before);
    } finally {
        Object.assign(chatRun, original);
        Object.assign(message, originalMessage);
        chatConversation.active_run_id = null;
    }
});

test('Chat stop requires confirmation and deletion removes the conversation through its own API', async () => {
    chatStreaming = true;
    try {
        await waitFor("!!document.querySelector('.chat-composer textarea:not([disabled])')");
        await fill('.chat-composer textarea', '合成停止问题');
        await waitFor("!!document.querySelector('[aria-label=发送消息]:not([disabled])')");
        await evaluate("document.querySelector('.chat-composer').requestSubmit()");
        await waitFor("!!document.querySelector('[aria-label=停止生成]')");
        await evaluate("document.querySelector('[aria-label=停止生成]').click()");
        await waitFor("document.querySelector('dialog')?.innerText.includes('确认停止')");
        assert.equal(chatRequests.some(item => item.path.endsWith('/stop')), false);
        await click('确认停止', 'document.querySelector("dialog")');
        await waitFor("!document.querySelector('dialog[open]') && !document.querySelector('[aria-label=停止生成]')");
        assert.equal(chatRequests.filter(item => item.path.endsWith('/stop')).length, 1);
        await evaluate("document.querySelector('[aria-label=删除会话]').click()");
        await waitFor("!!document.querySelector('dialog[open]')");
        await click('确认删除', 'document.querySelector("dialog")');
        await waitFor("location.pathname === '/chat' && document.body.innerText.includes('今天有什么可以帮你')");
        assert.equal(chatRequests.filter(item => item.method === 'DELETE').length, 1);
    } finally { chatStreaming = false; }
});

test('Publishing submits independent approved backup prices and resets backup on the next model', async () => {
    menus.push({ id: '202', parent_id: '20', path: '/model-publishing', name: '模型发布', kind: 2, icon: 'menu', visible: 1, status: 1 });
    await command('Page.navigate', { url: origin + '/model-publishing' });
    await waitFor("location.pathname === '/model-catalog' && document.body.innerText.includes('隔离模型')");
    assert.equal(await evaluate("!!document.querySelector('.app-sidebar a[href=\"/model-publishing\"]')"), false);
    await waitFor("[...document.querySelectorAll('button')].some(el => el.textContent.trim() === '新增' && !el.disabled)");
    await click('新增');
    await waitFor("!!document.querySelector('.editor-page')");
    await fill('input[name=code]', 'fixture-backup');
    await fill('input[name=name]', '合成主备模型');
    await evaluate("document.querySelector('[name=resource]').value = '801'; document.querySelector('.editor-page input[type=checkbox]').click()");
    await waitFor("!!document.querySelector('[name=fallback_resource]')");
    await evaluate("document.querySelector('[name=fallback_resource]').value = '802'; document.querySelector('[name=fallback_currency]').value = 'USD'");
    for (const [name, value] of Object.entries({ price_input: '2', price_output: '4', price_max_output: '16',
        fallback_input: '3', fallback_output: '5', fallback_max_output: '8' })) await fill(`[name=${name}]`, value);
    await fill('[name=policy]', '合成文本允许发送至DeepSeek与千问');
    await click('保存并发布');
    await waitFor("!document.querySelector('.editor-page') && document.body.innerText.includes('模型及费率已一并发布')");
    const submitted = businessRequests.filter(item => item.path.endsWith('/model-products/publish')).at(-1).body;
    assert.equal(submitted.resource_id, '801');
    assert.deepEqual(submitted.fallback, { resource_id: '802', price: { currency: 'USD', input_per_million: '3',
        output_per_million: '5', max_output_tokens: 8, source: '' } });
    assert.equal(submitted.price.max_output_tokens, 16);
    await waitFor("[...document.querySelectorAll('button')].some(el => el.textContent.trim() === '新增' && !el.disabled)");
    await click('新增');
    await waitFor("!!document.querySelector('.editor-page')");
    assert.equal(await evaluate("document.querySelector('.editor-page input[type=checkbox]').checked"), false);
    assert.equal(await evaluate("!!document.querySelector('[name=fallback_resource]')"), false);
    await click('取消', 'document.querySelector(".editor-page")');
    const previousPermissions = user.permissions;
    try {
        user.permissions = previousPermissions.filter(code => code !== 'model:publish');
        await navigate('/model-catalog', '隔离模型');
        assert.equal(await evaluate("[...document.querySelectorAll('main button')].some(button => ['新增','发布新版本','停用','删除'].includes(button.textContent.trim()))"), false);
        await click('编辑');
        await waitFor("document.querySelector('.editor-page')?.innerText.includes('当前版本费率')");
        assert.equal(await evaluate("!!document.querySelector('.editor-page [name=resource]:not(:disabled)')"), false);
        await click('取消', 'document.querySelector(".editor-page")');
    } finally { user.permissions = previousPermissions; }
});

test('MCP registration uses a page while short edits and publishing use dialogs', async () => {
    signedIn = true;
    if (!menus.some(item => item.id === '20')) menus.push({ id: '20', parent_id: '0', name: 'MCP 管理', kind: 1, icon: 'menu', visible: 1, status: 1 });
    for (const [index, section, name] of [[205, 'servers', 'MCP 服务'], [206, 'tools', 'MCP 工具'], [207, 'calls', '调用记录'], [208, 'audits', '管理审计']]) {
        menus.push({ id: String(index), parent_id: '20', path: '/mcp/' + section, name, kind: 2, icon: 'menu', visible: 1, status: 1 });
    }
    await navigate('/mcp/servers', 'MCP 服务');
    await click('新增', 'document.querySelector(".page-actions")');
    await waitFor('!!document.querySelector(".editor-page")');
    async function checkSaveButton(container) {
        const size = await evaluate(`(() => {
            const button = document.querySelector('${container} button[type=submit]');
            if (button.closest('.editor-page')) {
                const footer = button.closest('.editor-actions');
                if (!footer || footer.lastElementChild !== button || !button.form) throw new Error('Missing editor save action');
                const gap = footer.getBoundingClientRect().right - button.getBoundingClientRect().right;
                if (gap < 0 || gap > 24) throw new Error('Save action is not right aligned');
            }
            return [button.offsetWidth, button.offsetHeight, button.parentElement.clientWidth];
        })()`);
        assert.ok(size[0] >= 54 && size[0] <= 90 && size[0] < size[2], 'Save button should fit its label');
        assert.equal(size[1], 32);
    }
    await checkSaveButton('.editor-page');
    const fields = ['合成MCP服务', '测试负责人', 'https://mcp.test/rpc', 'fixture-ref'];
    for (let index = 0; index < fields.length; index++) {
        await evaluate(`(() => { const input = document.querySelectorAll('.editor-page input')[${index}]; input.value = ${JSON.stringify(fields[index])}; input.dispatchEvent(new Event('input', { bubbles: true })); })()`);
    }
    await click('保存', 'document.querySelector(".editor-page")');
    await waitFor('!document.querySelector(".editor-page") && document.body.innerText.includes("合成MCP服务")');
    assert.deepEqual(mcpRequests.find(item => item.method === 'POST').body, { name: fields[0], owner: fields[1], endpoint: fields[2], credential_ref: fields[3], environment: 1 });
    await click('合成MCP服务');
    await waitFor('document.querySelector(".editor-page input")?.readOnly');
    assert.equal(await evaluate('document.querySelector(".editor-page").innerText.includes("保存")'), false);
    await returnFromDetail();
    await click('编辑');
    await waitFor('document.querySelector("dialog[open] input")?.value === "合成MCP服务"');
    await checkSaveButton('dialog[open]');
    await evaluate(`(() => { const input = document.querySelector('dialog input'); input.value = '更新MCP服务'; input.dispatchEvent(new Event('input', { bubbles: true })); })()`);
    await click('保存', 'document.querySelector("dialog")');
    await waitFor('!document.querySelector("dialog[open]") && document.body.innerText.includes("更新MCP服务")');
    assert.deepEqual(mcpRequests.find(item => item.path.endsWith('/edit')).body, { name: '更新MCP服务', owner: fields[1], version: 0 });
    await click('启用'); await click('确认');
    await waitFor('!document.querySelector("dialog[open]") && document.body.innerText.includes("发现工具")');
    await click('发现工具'); await click('确认');
    await waitFor('!document.querySelector("dialog[open]")');
    await navigate('/mcp/tools', 'MCP 工具');
    await waitFor('document.body.innerText.includes("search_public")');
    assert.equal(await evaluate('[...document.querySelectorAll("button")].find(el => el.textContent.trim() === "调用").disabled'), true);
    await click('search_public', 'document.querySelector("tbody")');
    await waitFor('document.querySelector(".editor-page")?.innerText.includes("additionalProperties")');
    await returnFromDetail();
    await click('发布版本');
    await waitFor('!!document.querySelector("dialog[open]")');
    await fill('dialog input:not([type=checkbox])','已核查公司公共只读资源');
    await evaluate('document.querySelector("dialog input[type=checkbox]").click()');
    await click('确认发布版本');
    await waitFor('!document.querySelector("dialog[open]") && document.body.innerText.includes("已发布")');
    const published = mcpRequests.find(item => item.path.endsWith('/publish')).body;
    assert.deepEqual(published.acl, { users: [], roles: [], departments: [] });
    assert.equal(published.readonly_public_confirmed, true);
});

test('MCP manual call validates JSON locally and renders result as escaped text', async () => {
    await click('调用');
    await waitFor('!!document.querySelector("dialog textarea")');
    await fill('dialog textarea', '{broken'); await click('确认调用');
    await waitFor('document.querySelector("dialog").innerText.includes("JSON格式无效")');
    assert.equal(mcpRequests.filter(item => item.path.endsWith('/call')).length, 0);
    await fill('dialog textarea', '{"query":"synthetic"}'); await click('确认调用');
    await waitFor('document.querySelector("dialog").innerText.includes("合成工具结果")');
    assert.equal(await evaluate('window.mcpInjected === undefined && !document.querySelector("dialog script")'), true);
    assert.match(mcpCall.request_key, /^[0-9a-f-]{36}$/);
    assert.equal(await evaluate('document.querySelector("dialog textarea").readOnly'), true);
    await evaluate('document.querySelector("dialog button[aria-label=关闭弹窗]").click()');
    await navigate('/mcp/calls', '调用记录'); await waitFor('document.body.innerText.includes("fixture-request")');
    await waitFor("document.querySelector('main tbody')?.innerText.includes('调用完成')");
    assert.equal(await evaluate("document.querySelector('select[name=status] option[value=\"2\"]').textContent"), '调用完成');
    await click('fixture-request');
    await waitFor('document.querySelector(".editor-page")?.innerText.includes("调用详情")');
    const callText = await evaluate('document.querySelector(".editor-page").innerText');
    assert.match(callText, /外部手动调用/);
    assert.match(callText, /调用完成/);
    assert.match(callText, /search_public/);
    assert.match(callText, /08:00:00/);
    await returnFromDetail();
    await navigate('/mcp/audits', '管理审计'); await waitFor('document.body.innerText.includes("tool:publish")');
});

test('MCP uncertain call only queries same-key state and employee view hides management', async () => {
    mcpUncertain = true;
    try {
        await navigate('/mcp/tools', 'MCP 工具'); await waitFor('document.body.innerText.includes("search_public")');
        await click('调用'); await waitFor('!!document.querySelector("dialog textarea")');
        await fill('dialog textarea', '{"query":"uncertain"}'); await click('确认调用');
        await waitFor('document.querySelector("dialog").innerText.includes("合成调用结果不明")');
        const before = mcpRequests.filter(item => item.path.endsWith('/call')).length;
        await click('查询本次提交状态');
        await waitFor('document.querySelector("dialog").innerText.includes("replayed")');
        assert.equal(mcpRequests.filter(item => item.path.endsWith('/call')).length, before);
        assert.equal(mcpRequests.at(-1).path, '/api/v1/mcp/tools/611/calls/' + mcpCall.request_key);
        assert.equal(mcpRequests.at(-1).method, 'GET');
        await evaluate('document.querySelector("dialog button[aria-label=关闭弹窗]").click()');
        user.admin = false;
        const management=user.permissions;user.permissions=management.filter(v=>!v.startsWith('mcp:'));
        await navigate('/mcp/tools', 'MCP 工具');
        assert.equal(await evaluate('[...document.querySelectorAll("button")].some(el => ["服务登记", "管理审计", "发布版本"].includes(el.textContent.trim()))'), false);
        user.permissions=management;
    } finally { mcpUncertain = false; user.admin = true; }
});

test('Skill acceptance: compact edit, merged release, publish, logs and responsive dialogs', async () => {
    signedIn = true; user.admin = true;
    if (!menus.some(item => item.id === '10')) menus.push({ id: '10', parent_id: '0', name: '工作空间', kind: 1, icon: 'menu', visible: 1, status: 1 });
    if (!menus.some(item => item.id === '105')) menus.push({ id: '105', parent_id: '10', path: '/chat', name: 'Chat 对话', kind: 2, icon: 'menu', visible: 1, status: 1 });
    if (!menus.some(item => item.id === '90')) menus.push({ id:'90', parent_id:'0', name:'Skill管理',kind:1,icon:'book',visible:1,status:1 });
    if (!menus.some(item => item.id === '106')) menus.push({ id: '106', parent_id: '90', path: '/skills', name: 'Skill配置', kind: 2, icon: 'menu', visible: 1, status: 1 });
    menus.push({id:'902',parent_id:'90',path:'/skills/audits',name:'操作日志',kind:2,icon:'audit',visible:1,status:1});
    await navigate('/skills', '新增');
    assert.equal(await evaluate('document.title'), 'Skill配置 · BLM AI');
    await click('新增');
    await waitFor("!!document.querySelector('#skill-form input:not([disabled])')");
    assert.equal(await evaluate("document.querySelector('.skill-advanced').open"), false);
    for (const [index, value] of ['验收查询', 'acceptance-skill', '合成数据查询'].entries()) {
        await evaluate(`(() => { const input = document.querySelectorAll('#skill-form .ui-input')[${index}]; input.value = ${JSON.stringify(value)}; input.dispatchEvent(new Event('input', { bubbles: true })); })()`);
    }
    await fill('#skill-instructions', '仅根据本轮工具返回回答');
    await click('保存草稿', 'document.querySelector(".editor-page")');
    await waitFor("!document.querySelector('.editor-page') && document.body.innerText.includes('验收查询')");
    assert.deepEqual(skillRequests.find(item => item.method === 'POST' && item.path === '/api/v1/skills').body.tools, []);
    await command('Page.navigate', { url: origin + '/skills/releases' });
    await waitFor("location.pathname === '/skills' && document.body?.innerText.includes('验收查询')");
    await click('发布');
    await waitFor("!!document.querySelector('dialog[open] .skill-dialog-name')");
    assert.equal(await evaluate("document.querySelector('dialog').innerText.includes('继承用户可用工具')"), true);
    await click('确认发布', 'document.querySelector("dialog")');
    await waitFor("!document.querySelector('dialog[open]') && document.body.innerText.includes('已发布')");
    assert.equal(await evaluate("[...document.querySelectorAll('main button')].some(v=>v.textContent.trim()==='发布')"),false);
    await click('验收查询', 'document.querySelector("tbody")');
    await waitFor("document.querySelector('#skill-form input:disabled')?.value==='验收查询'");
    assert.equal(await evaluate("!!document.querySelector('#skill-instructions:disabled')"), true);
    await returnFromDetail();
    await click('v1');
    await waitFor("!!document.querySelector('dialog details')");
    await click('关闭', 'document.querySelector("dialog")');
    await click('编辑');
    await waitFor("document.querySelector('#skill-form .ui-input')?.value === '验收查询'");
    await fill('#skill-form .ui-input', '验收查询修改');
    await command('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true });
    const mobileLayout = await evaluate("({ right: document.querySelector('.editor-page').getBoundingClientRect().right, width: innerWidth, first: document.querySelectorAll('#skill-form .ui-input')[0].getBoundingClientRect().top, second: document.querySelectorAll('#skill-form .ui-input')[1].getBoundingClientRect().top })");
    assert.ok(mobileLayout.right <= mobileLayout.width && mobileLayout.second > mobileLayout.first, JSON.stringify(mobileLayout));
    await click('保存草稿', 'document.querySelector(".editor-page")');
    await waitFor("!document.querySelector('.editor-page')");
    await command('Emulation.clearDeviceMetricsOverride');
    await navigate('/skills/audits','操作日志');
    await waitFor("document.querySelector('main tbody')?.innerText.includes('修改技能草稿')");
    assert.deepEqual(await evaluate("[...document.querySelectorAll('select[name=action] option')].map(v=>v.value)"),
        ['', 'skill:edit', 'skill:create', 'skill:publish', 'skill:disable', 'skill:delete', 'skill:roles']);
    await click('request-edit');
    await waitFor("document.querySelector('.editor-page')?.innerText.includes('验收查询修改')");
    assert.equal(await evaluate("document.querySelector('.editor-page').innerText.includes('验收查询')"), true);
    await returnFromDetail();
});

test('Skill acceptance: tool search and pagination retain selections without submitting the draft', async () => {
    await navigate('/skills','Skill配置');
    await waitFor("[...document.querySelectorAll('tbody button:enabled')].some(b=>b.textContent.trim()==='编辑')");
    await click('编辑');
    await waitFor("!!document.querySelector('#skill-form input:not([disabled])')");
    await evaluate("document.querySelector('.skill-advanced summary').click(); const select = document.querySelector('#skill-tool-mode'); select.value = 'restricted'; select.dispatchEvent(new Event('change', { bubbles: true }));");
    await waitFor("document.querySelectorAll('.skill-tool-picker input[type=checkbox]').length === 10");
    const writes = skillRequests.filter(item => item.method === 'PUT').length;
    await evaluate("document.querySelector('.skill-tool-picker input[type=checkbox]').click()");
    await click('下一页', 'document.querySelector(".skill-tool-picker")');
    await waitFor("document.querySelector('.skill-tool-picker').innerText.includes('合成工具10')");
    await fill('#skill-tool-query', 'query_44');
    await waitFor("document.querySelectorAll('.skill-tool-picker input[type=checkbox]').length === 1");
    await evaluate("document.querySelector('.skill-tool-picker input[type=checkbox]').click()");
    await fill('#skill-tool-query', '');
    await waitFor("document.querySelectorAll('.skill-tool-picker input[type=checkbox]').length === 10");
    assert.equal(await evaluate("document.querySelector('.skill-tool-picker input[type=checkbox]').checked"), true);
    assert.equal(skillRequests.filter(item => item.method === 'PUT').length, writes);
    await click('保存草稿', 'document.querySelector(".editor-page")');
    await waitFor("!document.querySelector('.editor-page')");
    assert.deepEqual(skillDraft.tools, ['query_0', 'query_44']);
    await waitFor("document.querySelector('tbody')?.innerText.includes('验收查询修改')");
    await click('验收查询修改', 'document.querySelector("tbody")');
    await waitFor("document.querySelector('.skill-linked-tools')?.innerText.includes('合成工具44')");
    assert.deepEqual(await evaluate("[...document.querySelectorAll('.skill-linked-tools span')].map(el=>el.textContent)"), ['合成工具0','合成工具44']);
    assert.equal(await evaluate("[...document.querySelectorAll('.skill-linked-tools span')].every(el=>el.offsetWidth>60 && el.offsetHeight<=32)"), true);
    assert.equal(await evaluate("getComputedStyle(document.querySelector('#skill-instructions')).color===getComputedStyle(document.querySelector('.editor-page')).getPropertyValue('--color-text-1').trim() || getComputedStyle(document.querySelector('#skill-instructions')).color===getComputedStyle(document.querySelector('.editor-page')).color"), true);
    await returnFromDetail();
});

test('Skill acceptance: employee published view and Chat composer preserve version and layout', async () => {
    user.admin = false;
    const management=user.permissions;user.permissions=management.filter(v=>!v.startsWith('skill:'));
    await navigate('/skills', '验收查询');
    assert.equal(await evaluate("[...document.querySelectorAll('button')].some(item => item.textContent.trim() === '新增')"), false);
    await click('验收查询', 'document.querySelector("tbody")');
    await waitFor("document.querySelector('#skill-form')?.innerText.includes('当前发布：v1')");
    assert.equal(await evaluate("document.querySelector('#skill-form input:disabled').value"), '验收查询');
    await returnFromDetail();
    user.admin = true;user.permissions=management;
    await navigate('/chat', '今天有什么可以帮你');
    await waitFor("document.querySelector('#chat-content:not([disabled])') && document.querySelector('#chat-model')?.value === 'fixture-chat'");
    await evaluate("document.querySelector('#chat-mode').click()");
    await waitFor("document.querySelectorAll('.chat-mode-list button').length===5");
    await evaluate("document.querySelectorAll('.chat-mode-list button')[4].click()");
    await waitFor("document.body.innerText.includes('知识库服务暂未接入')&&document.querySelector('.chat-send').disabled");
    await evaluate("document.querySelector('#chat-mode').click()");
    await evaluate("document.querySelectorAll('.chat-mode-list button')[2].click()");
    await evaluate("document.querySelector('#chat-skill').click()");
    await waitFor("!!document.querySelector('#chat-skill-search') && !!document.querySelector('.chat-agent-list [role=option]')");
    await fill('#chat-skill-search','验收');
    await waitFor("!!document.querySelector('.chat-agent-list [role=option]')");
    await evaluate("document.querySelector('.chat-agent-list [role=option]').click()");
    await waitFor("document.querySelector('#chat-skill')?.innerText.includes('验收查询')");
    const skillSelection = await evaluate("({ title: document.querySelector('#chat-skill').title })");
    assert.ok(skillSelection.title.includes('验收查询 · v1：合成数据查询'), JSON.stringify(skillSelection));
    await fill('#chat-content', '合成Skill问题');
    await command('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true });
    assert.equal(await evaluate("[...document.querySelectorAll('.chat-composer select, .chat-send')].every(item => { const box = item.getBoundingClientRect(); return box.left >= 0 && box.right <= innerWidth; })"), true);
    await command('Emulation.clearDeviceMetricsOverride');
    await evaluate("document.querySelector('.chat-composer').requestSubmit()");
    await waitFor("document.body.innerText.includes('合成Skill问题')");
    assert.equal(chatRequests.filter(item => item.path.endsWith('/runs')).at(-1).body.skill_id, '801');
    assert.deepEqual(runtimeErrors, []);
    assert.deepEqual(unknownRequests, []);
});

test('Skill acceptance: read-only controls and combined save and publish', async () => {
    const permissions = user.permissions;
    try {
        user.admin = false;
        user.permissions = ['skill:read'];
        await navigate('/skills', '验收查询修改');
        assert.equal(await evaluate("[...document.querySelectorAll('main button')].some(v=>['新增','编辑','发布','停用','删除'].includes(v.textContent.trim()))"), false);
    } finally {
        user.permissions = permissions;
        user.admin = true;
    }
    await navigate('/skills', '待发布');
    await click('编辑');
    await waitFor("!!document.querySelector('#skill-form') && !document.querySelector('.editor-page button[value=publish]')?.disabled");
    await click('保存并发布', 'document.querySelector(".editor-page")');
    await waitFor("!document.querySelector('.editor-page')");
    assert.equal(skillRequests.filter(item => item.method === 'PUT').at(-1).publish, 'true');
});

test('Browser run has no uncaught exceptions or requests outside the isolated fixtures', () => {
    assert.deepEqual(runtimeErrors, []);
    assert.deepEqual(unknownRequests, []);
});

test('Management acceptance: role actions, explicit filters, reset and editor page at desktop and mobile widths', async () => {
    signedIn = true;
    for (const width of [1440, 390]) {
        await command('Emulation.setDeviceMetricsOverride', { width, height: 900, deviceScaleFactor: 1, mobile: false });
        await navigate('/roles', '测试角色');
        await waitFor("document.querySelector('.page-actions button')?.disabled === false");
        assert.equal(await evaluate("document.querySelector('.page-actions').firstElementChild.textContent.trim()"), '新增');
        assert.equal(await evaluate("document.querySelector('.page-actions').getBoundingClientRect().bottom <= document.querySelector('.system-filter-bar').getBoundingClientRect().top"), true);
        assert.equal(await evaluate("(() => { const form = document.querySelector('.system-filter-bar'); const a = form.firstElementChild.getBoundingClientRect(); const q = form.querySelector('.system-filter-actions').getBoundingClientRect(); return a.x < q.x || a.y < q.y; })()"), true);
        assert.equal(await evaluate("document.documentElement.scrollWidth <= innerWidth"), true);
        assert.equal(await evaluate("document.querySelector('h1').classList.contains('sr-only')"), true);
        assert.equal(await evaluate("[...document.querySelectorAll('main button')].some(el => el.textContent.trim() === '刷新')"), false);
        await fill('input[placeholder="请输入角色名称"]', '不存在');
        assert.equal(await evaluate("document.querySelector('tbody').innerText.includes('测试角色')"), true);
        await click('查询');
        await waitFor("document.querySelector('tbody').innerText.includes('暂无数据')");
        await click('重置');
        await waitFor("document.querySelector('tbody').innerText.includes('测试角色')");
        await fill('input[placeholder="请输入角色编码"]', 'FIXTURE');
        await click('查询');
        assert.equal(await evaluate("document.querySelector('tbody').innerText.includes('测试角色')"), true);
        await fill('input[placeholder="请输入角色名称"]', '回车查询无匹配');
        await evaluate("document.querySelector('input[placeholder=\"请输入角色名称\"]').focus()");
        await command('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Enter', code: 'Enter', text: '\r', windowsVirtualKeyCode: 13 });
        await command('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13 });
        await waitFor("document.querySelector('tbody').innerText.includes('暂无数据')");
        await click('重置');
        await evaluate("const select = document.querySelector('.system-filter-bar select'); select.value = '1'; select.dispatchEvent(new Event('change', { bubbles: true }));");
        await click('查询');
        await waitFor("document.querySelector('tbody').innerText.includes('暂无数据')");
        await click('重置');
        await click('新增', 'document.querySelector(".page-actions")');
        await waitFor("!!document.querySelector('.editor-page input[name=name]')");
        assert.equal(await evaluate("(() => { const r = document.querySelector('.editor-page').getBoundingClientRect(); return r.left >= 0 && r.right <= innerWidth; })()"), true);
        assert.equal(await evaluate("document.querySelector('.editor-back').innerText.trim() === '' && !!document.querySelector('.editor-back[aria-label=返回列表] svg')"), true);
        await evaluate("document.querySelector('.editor-back').click()");
        await waitFor("!document.querySelector('.editor-page')");
    }
});

test('Role membership and employee role management open as pages and return to the same list', async () => {
    const previous = role.status;
    try {
        role.status = 1;
        await navigate('/roles', '分配用户');
        await waitFor("!document.querySelector('.page-actions button').disabled");
        await click('分配用户');
        await waitFor("document.querySelector('.editor-page')?.innerText.includes('测试员工')");
        await evaluate("document.querySelector('.editor-back').click()");
        await waitFor("!document.querySelector('.editor-page') && !location.search");
        await navigate('/accounts', '测试员工');
        await waitFor("document.querySelector('tbody a.detail-link')?.textContent.trim()==='测试员工'");
        await click('测试员工', 'document.querySelector("tbody")');
        await waitFor("!!document.querySelector('#account-roles fieldset:disabled')");
        await returnFromDetail();
        await waitFor("!!document.querySelector('tbody .table-action button:enabled')");
        await click('管理');
        await waitFor("document.querySelector('.editor-page')?.innerText.includes('保存角色')");
        await evaluate("document.querySelector('.editor-back').click()");
        await waitFor("!document.querySelector('.editor-page') && !location.search");
    } finally { role.status = previous; }
});

test('Management acceptance: dictionary create follows search and opens a dismissible modal', async () => {
    signedIn = true;
    menus.push({ id: '6', parent_id: '0', path: '/dictionaries', name: '字典管理', kind: 2, icon: 'menu', sort_order: 0, visible: 1, status: 1, version: 1 });
    for (const width of [1440, 390]) {
        await command('Emulation.setDeviceMetricsOverride', { width, height: 900, deviceScaleFactor: 1, mobile: false });
        await navigate('/dictionaries', '合成选项');
        assert.equal(await evaluate("document.querySelector('.system-type-heading button').textContent.trim()"), '新增');
        assert.equal(await evaluate("(() => { const row = document.querySelector('.system-type-heading'); return row.querySelector('button').getBoundingClientRect().x > row.querySelector('input').getBoundingClientRect().x; })()"), true);
        assert.equal(await evaluate("document.documentElement.scrollWidth <= innerWidth"), true);
        await click('新增', 'document.querySelector(".system-type-heading")');
        await waitFor("!!document.querySelector('dialog[open] input[name=code]')");
        await click('关闭', 'document.querySelector("dialog")');
        await waitFor("!document.querySelector('dialog[open]')");
        await waitFor("document.body.innerText.includes('合成选项')");
        await click('编辑', 'document.querySelector(".system-dictionary-content")');
        await waitFor("document.querySelector('.editor-page input[name=label]')?.value === '合成选项'");
        assert.equal(await evaluate("new URLSearchParams(location.search).get('parent')"), '901');
        await click('取消', 'document.querySelector(".editor-page")');
        await waitFor("!location.search && !document.querySelector('.editor-page')");
    }
});

test('Management acceptance: department and menu queries retain parents and reset without real sync', async () => {
    signedIn = true;
    directorySynced = true;
    const requests = syncRequests;
    await command('Emulation.setDeviceMetricsOverride', { width: 1440, height: 900, deviceScaleFactor: 1, mobile: false });
    await navigate('/organization', '测试部门');
    await fill('input[placeholder="请输入部门名称"]', '下级');
    await click('查询');
    await waitFor("document.querySelector('tbody').innerText.includes('测试下级部门')");
    assert.equal(await evaluate("document.querySelector('tbody').innerText.includes('测试部门')"), true);
    await click('重置');
    await waitFor("!document.querySelector('tbody').innerText.includes('测试下级部门')");
    await navigate('/menus', '菜单管理');
    await fill('.system-filter-bar input', '角色');
    await click('查询');
    await waitFor("document.querySelector('tbody').innerText.includes('角色管理') && !document.querySelector('tbody').innerText.includes('用户管理')");
    await click('重置');
    await waitFor("document.querySelector('tbody').innerText.includes('用户管理')");
    assert.equal(await evaluate("document.querySelector('thead').innerText.includes('权限标识')"), false);
    assert.equal(syncRequests, requests);
    assert.deepEqual(runtimeErrors, []);
    assert.deepEqual(unknownRequests, []);
    directorySynced = false;
});

test('Workbench keeps shortcuts, shows its sidebar entry and tab icon, and preserves Skill for Chat', async () => {
    const previousMenus = [...menus], previousAdmin = user.admin;
    signedIn = true; user.admin = false;
    menus.splice(0, menus.length, previousMenus.find(item => item.path === '/'),
        ...[['30','系统管理','settings'],['80','集成管理','integration'],['100','Agent管理','agent'],['60','MCP 管理','plug'],['90','Skill管理','skill'],['20','模型管理','model']].map(([id,name,icon]) =>
            ({id,parent_id:'0',path:'',name,icon,kind:1,welcome_entry:true,visible:1,status:1})),
        ...[['301','30','/accounts','用户管理'],['311','80','/connections','业务连接'],['107','100','/agents','Agent配置'],['1001','100','/agents/tasks','任务管理'],['205','60','/mcp/tools','工具目录'],['106','90','/skills','Skill配置']].map(([id,parent_id,path,name]) =>
            ({id,parent_id,path,name,kind:2,icon:'menu',visible:1,status:1})),
        {id:'102',parent_id:'20',path:'/model-catalog',name:'内部模型',kind:2,icon:'boxes',welcome_entry:true,visible:1,status:1},
        {id:'105',parent_id:'0',path:'/chat',name:'Chat 对话',kind:2,icon:'book',welcome_entry:true,visible:1,status:1});
    try {
        await command('Page.navigate', {url:origin+'/?skill=801'});
        await waitFor("location.pathname==='/'&&document.body.innerText.includes('欢迎回来，测试员工')");
        assert.equal(await evaluate("document.querySelectorAll('.workspace-entry').length"),6);
        const groupIcons = await evaluate("[...document.querySelectorAll('.app-menu-group-title')].map(el=>el.querySelector('svg').innerHTML)");
        assert.equal(new Set(groupIcons).size, 6);
        assert.deepEqual(await evaluate("[...document.querySelectorAll('.workspace-entry h2')].map(el=>el.parentElement.querySelector('svg').innerHTML).sort()"), groupIcons.sort());
        assert.equal(await evaluate("document.querySelector('.app-sidebar a[href=\"/\"]').textContent.trim()"),'工作台');
        assert.equal(await evaluate("!!document.querySelector('.app-sidebar a[href=\"/chat\"]')"),false);
        assert.equal(await evaluate("!!document.querySelector('.app-tab a[href=\"/\"] svg.app-tab-icon')"),true);
        assert.deepEqual(await evaluate("[...document.querySelectorAll('.app-menu-group-title')].map(el=>el.textContent.trim())"),['系统管理','集成管理','Agent管理','MCP 管理','Skill管理','模型管理']);
        assert.equal(await evaluate("document.querySelector('.workspace-entry a[href=\"/model-catalog\"]').textContent.trim()"), '逻辑模型');
        assert.match(await evaluate("document.querySelector('.page-actions').innerText"), /\d{4}年.*星期/);
        await waitFor("/最近检查 \\d{4}年.*\\d{2}:\\d{2}:\\d{2}/.test(document.body.innerText)");
        assert.equal(await evaluate("document.querySelectorAll('.app-tab a[href=\"/\"]').length"),1);
        assert.equal(await evaluate("document.querySelector('.app-tab a[href=\"/\"]').parentElement.querySelector('button')===null"),true);
        await evaluate("document.querySelector('.app-tab a[href=\"/\"]').parentElement.dispatchEvent(new MouseEvent('contextmenu',{bubbles:true}))");
        assert.equal(await evaluate("[...document.querySelectorAll('.app-tab-actions-panel button')].find(el=>el.textContent.includes('关闭当前')).disabled"),true);
        assert.equal(await evaluate("!!document.querySelector('.workspace-entry a[href=\"/agents/tasks\"]')"),true);
        assert.equal(await evaluate("!!document.querySelector('.workspace-entry a[href=\"/accounts\"]')"),true);
        assert.equal(await evaluate("!!document.querySelector('.workspace-entry a[href=\"/connections\"]')"),true);
        await evaluate("document.querySelector('.workspace-welcome a[href^=\"/chat\"]').click()");
        await waitFor("location.pathname==='/chat'&&new URLSearchParams(location.search).get('skill')==='801'");
        menus.splice(menus.findIndex(item=>item.id==='30'),1);
        menus.splice(menus.findIndex(item=>item.id==='301'),1);
        await navigate('/', '欢迎回来，测试员工');
        assert.equal(await evaluate("document.querySelectorAll('.workspace-entry').length"),5);
        assert.equal(await evaluate("!!document.querySelector('.workspace-entry a[href=\"/accounts\"]')"),false);
        await navigate('/accounts', '当前角色未配置此页面菜单');
        assert.deepEqual(runtimeErrors, []);
        assert.deepEqual(unknownRequests, []);
    } finally { menus.splice(0,menus.length,...previousMenus); user.admin=previousAdmin; }
});

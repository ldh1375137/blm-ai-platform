# BLM AI Platform

BLM AI Platform 是一个独立于业务系统的企业 AI 中台项目，围绕模型接入、员工授权、访问密钥、预算与用量管理，提供统一的管理工作空间和模型网关。

项目采用前后端分离架构，通过受控接口连接外部模型与业务系统。当前重点是打通“模型发布 → 使用申请 → 审批授权 → 密钥领取 → 模型调用 → 用量核对”的业务流程，后续逐步扩展工具、知识库与企业应用集成。

> 项目持续开发中，当前实现范围见下文。使用许可为个人非商业学习与研究，企业内部业务使用也需事先取得书面授权，详见 [LICENSE](LICENSE)。

## 核心功能

| 模块 | 已实现能力 |
| --- | --- |
| 身份与账号 | 原有本地账号密码登录、登录页内嵌飞书扫码、首次登录自动加入、会话管理、指定首位管理员 |
| 组织与权限 | 历史本地账号与飞书员工目录、飞书部门只读目录、角色配置、操作权限、明确部门范围、身份操作审计 |
| 系统管理 | 数据库驱动的多级菜单、角色菜单授权、字典类型与字典项管理 |
| 模型接入 | DeepSeek、千问厂商与模型配置，服务端加密凭据托管，管理员单轮调试入口 |
| 模型发布 | 将模型资源发布为逻辑模型，维护版本、系统提示词、启停与公司预算配置 |
| 申请与审批 | 员工提交或撤回使用申请，管理员审批，生成授权及带原因撤权 |
| 访问密钥 | 个人 Key 领取、轮换与撤销，管理员查看公开元数据并撤销员工 Key |
| 模型网关 | 员工通过个人虚拟 Key 查询模型及发起流式或非流式文本调用，网关检查授权与幂等，并使用服务端托管的厂商真实 Key 调用模型 |
| Chat 对话 | 本人会话的新建、重命名、删除、历史、多轮文本、模型选择、流式回答、停止、重新生成及每轮用量；本机入口已启用，完整功能待验收 |
| 预算与用量 | 公司、部门、员工、员工模型四层月度预算，额度预占、估算费用结算、用量查询与未决调用人工核对 |
| 服务监控 | 三个后端服务的存活与就绪检查，查看存储及迁移就绪情况 |

本地飞书登录及首次组织同步已完成联调，业务库已升级0011。管理员可手动同步应用可见员工及部门层级，支持资料更新、全部所属部门同步、包含下级部门的员工筛选，以及在职状态核验和调岗后的会话失效；未激活员工也同步资料并显示“未激活”，禁止登录和模型调用，激活后再次同步启用；仅同步缺失时保留原记录并提示。部署需配置通讯录及部门组织架构读取权限，尚未接入定时同步或实时组织事件。

数据库采用逻辑关联设计，由业务代码维护关联校验、写入顺序和事务；保留主键、唯一约束及查询索引。0010迁移用于移除历史物理外键，本机业务库执行状态见后端README。

内嵌扫码采用飞书官方设备授权协议：登录页点击下方“飞书扫码登录”，使用手机飞书扫描本地生成的二维码、核对验证码并确认授权，中台查询授权结果后自动建立浏览器会话。设备码和飞书令牌不返回前端；企业及员工在职校验、首次加入和角色规则与原飞书登录共用。当前代码及86项隔离测试已完成；2026-12-22本机已备份、执行0010并重启前后端，登录页已展示真实二维码，手机扫码确认后的完整登录待验收。

## 核心业务流程

1. **配置与发布**：管理员维护模型厂商及资源，将可用资源发布到逻辑模型目录。
2. **申请与授权**：员工申请使用模型，由管理员审批并确定授权范围。
3. **领取密钥**：员工领取模型网关的个人虚拟 Key，用于访问已授权模型；明文仅在领取或轮换成功时显示。
4. **调用与结算**：模型网关校验身份、授权、预算与请求参数，预占额度后使用服务端托管的厂商真实 Key 调用模型并记录用量。
5. **查询与核对**：员工查看本人用量，管理员查看公司用量并处理未决调用。

管理员调试与员工模型调用采用独立的处理流程，管理员调试不计入员工 API 账本。调用费用按配置费率估算，不等同于厂商最终账单。

## 系统架构

前端提供统一管理工作空间，后端拆分为三个可独立运行的 FastAPI 服务。三个服务共用基础模块与依赖配置，各自持有数据库及缓存连接池，当前共用一个 MySQL 逻辑库。

| 服务 | 当前职责 | 后续方向 |
| --- | --- | --- |
| `platform-gateway` | 模型配置与发布、申请审批、授权、模型网关（个人 Key、模型调用、预算与用量）、私有文本 Chat | Skills、工具编排等平台能力 |
| `auth-service` | 登录与会话、员工、部门、角色、权限、菜单、字典及身份审计 | 完整通讯录同步与组织变更事件 |
| `mcp-gateway` | 工具网关基础服务与存储就绪检查 | MCP 目录、工具授权、执行与审计 |

业务系统集成通过平台侧受控接口扩展，保持中台与 WMS、OMS 等业务工程的职责边界。

## 技术栈

| 层次 | 技术 |
| --- | --- |
| 前端 | Vue 3、Composition API、Vue Router、TypeScript、Vue TSX |
| 前端构建与样式 | Vite、Tailwind CSS、复用 WMS Arco 样式及独立样式适配 |
| 后端 | Python 3.12、FastAPI、Uvicorn、Pydantic、HTTPX |
| 数据访问 | SQLAlchemy、asyncmy、MySQL、Redis |
| 数据库迁移 | Alembic |
| 依赖管理 | uv 与后端锁文件、npm 与前端锁文件 |

前端采用紧凑的后台管理布局，包含多级侧栏、面包屑、可关闭页签、列表查询及操作弹窗。菜单数据来自服务端，页面入口可见性与接口操作权限分别控制。

## 权限与数据边界

- 服务端强制校验身份、角色、数据范围及模型授权，前端按钮和菜单控制只负责交互展示。
- 厂商凭据保留在服务端；个人 Key 明文不写入浏览器持久存储。
- 内部服务调用使用独立认证与调用范围校验。
- 预算、费率、授权与密钥由明确的管理操作配置，不预置可用业务额度或模型调用权限。
- 身份变更、审批授权、模型调用及人工核对等流程按各自业务规则记录审计或操作信息。

## 当前边界与规划

当前模型网关实现以下接口子集：

- `GET /v1/models`：查询可用模型。
- `POST /v1/chat/completions`：流式或非流式文本及客户端函数工具调用，面向 WorkBuddy 的 OpenAI 兼容协议。
- `POST /v1/responses`：DeepSeek 原生无状态 Responses，面向 Codex；支持文本、function 与 apply_patch 自定义工具及工具结果，不转换成 Chat Completions。
- 两个兼容入口均支持可选 UUID `Idempotency-Key`；未提供时每次 HTTP 请求独立计费，服务端返回生成的键。省略输出上限时使用已批准主部署的上限，最多8192 Token。含工具定义和系统提示词的完整输入最多256000字节、128条上下文，并保守检查已登记上下文窗口。

流式调用收到完整结束标志与可信用量后结算，结算成功后才发送 `[DONE]`；断流、取消、超时或用量不确定时保留预占，供管理员核对。明确未建立厂商连接的失败按零费用释放预占。2026-12-23已有功能定向隔离回归发生在本轮兼容改动之前，不覆盖新兼容入口与主备切换；真实数据库与厂商验收边界见下文。

Chat 文本会话新增 `/chat` 页面与 `/api/v1/chat/*` 接口，使用浏览器登录身份，不要求领取个人 Key；普通员工复用当前模型授权和四层预算，超管共用公司预算。本机已备份数据库、执行0013迁移及最小授权并重启服务；历史前端构建及页面核对记录与2026-12-23定向隔离回归见交付记录及下文，尚不代表完整功能或生产验收。

### 2026-12-23 已有功能定向验收

后端93项、前端78项隔离用例全部通过，共171项、0失败、0跳过。覆盖公开汇率校验/缓存/失败、双向换算及六位精度、冻结汇率快照结算、重复结算拒绝、未知用量保留预占、流式协议/断流/客户端取消、Chat幂等/多轮/重新生成/停止/过期恢复，以及浏览器预算双币展示、输入法与Enter发送、恢复原提交、正文HTML转义、删除和登录相关回归。修复扫码等待层阻断外层关闭按钮的实际鼠标点击问题，原6个未提交文件的既有变更保留。

后端在`backend`目录设置`PYTHONPATH=tests;src`，执行`.venv/Scripts/python.exe -X utf8 -B -m unittest test_budget_currency test_model_stream test_chat test_model_invocation.InvocationInputTests test_model_invocation.KeyPrincipalTests test_feishu_qr test_feishu_auth -q`；前端在`frontend`目录使用现有Node24执行`node --test --test-concurrency=1 tests/proxy.test.mjs tests/vue-runtime.test.mjs tests/request-key.test.mjs`。

后端数据库会话及厂商/公开汇率HTTP使用受控替身；前端为真实无头浏览器加合成API，不连接业务服务。没有执行MySQL集成套件、真实事务回滚/行锁并发验证、收费调用、构建、数据库修改、重启或部署。数据库集成套件仍需同步0015及自动冻结用例并获隔离建库授权后执行；上述通过数不能当作完整环境验收通过。

### 2026-12-23 网关兼容与可靠性（隔离回归通过，环境验收待完成）

模型发布弹窗可显式批准一个备用资源、独立费率及数据发送范围，快照随发布版本固定；旧授权仍绑定旧路由，旧路由没有备用。仅兼容 API 在明确连接失败、429、5xx或输出前超时时尝试一次备用；重新复核员工、Key、同一授权版本、部署、能力、上下文、费率及全部预算，再独立预占。超时/拒绝的原请求保留未知费用预占，不能挪给备用；明确未建立连接可零费用释放。权限/配置/参数/策略错误不切换，开始输出后不拼接其他模型。厂商鉴权错误会标记仍匹配版本的部署鉴权失败并审计，不发送外部通知。

用量页展示真实部署及是否切换，可悬停查看根调用、路由版本、厂商请求ID及原因；每个 attempt 独立结算。非流式诊断头包含根/实际 attempt、路由ID及切换标识；SSE头提供根调用ID，实际切换以用量记录为准。Responses 的 completed/incomplete 事件、Chat 的最终 usage/DONE 均在结算提交后发送；失败、断流、取消保留预占，已取得的用量与请求ID写入元数据。

2026-12-23私有文本Chat主备补齐（已完成隔离回归，环境验收待执行）：沿用文本适配器，在连接未建立、429、5xx或超时且尚未收到正文时，最多切换一次发布版本中批准的备用；鉴权、权限、预算、参数及协议异常不触发切换。切换前重新校验同一浏览器身份及当前授权版本，备用独立校验资源、完整输入上下文和输出上限，并按原规则预占预算；未知主请求费用保留，不抵扣备用。备用必须登记有效上下文容量。收到正文后、显式停止或服务取消时不再切换，离页仍仅断开订阅。Chat历史显示切换标识，用量弹窗分别显示主备尝试、实际部署、待核对预占和已结算成本；厂商请求ID保存在调用元数据。未新增迁移，依赖既有0016备用快照；本轮未执行迁移、业务服务启动或收费调用，验证结果见下文。

部署前须审批执行 `20261223_0016` 迁移，再按正常流程重启；本轮未执行。迁移新增备用JSON快照，并登记默认停用、上下文未登记的 `deepseek-flash`、`deepseek-v4-pro`，不自动授权或发布。管理员须核实官方上下文、启用所需资源并发布费率；资源弹窗现在可维护上下文窗口。源码要求的 schema head 已同步，不能直接在旧库上重启新代码。

兼容边界：当前登记资源为关闭思考模式，Responses 请求应使用 `reasoning.effort=none`；不支持图片/附件、服务端工具、加密推理上下文、推理摘要、verbosity、结构化输出、previous_response_id、conversation、store=true、WebSocket及服务端压缩/正文查询，明确返回422或501。`prompt_cache_key` 是唯一显式接受的可选提示：仅在账本保存摘要，并通过 `X-BLM-Prompt-Cache` 明示不提供缓存保证，不传给厂商。客户端函数工具由客户端执行，平台不会运行本地命令或业务MCP。

Codex 优先核对配置示例（仅文档，不修改本机配置；逻辑编码/地址替换为实际值）：

```toml
model = "your-published-model"
model_provider = "blm"
model_reasoning_effort = "none"
model_reasoning_summary = "none"
web_search = "disabled"

[model_providers.blm]
name = "BLM AI"
base_url = "https://your-platform-host/v1"
wire_api = "responses"
env_key = "BLM_AI_VIRTUAL_KEY"
requires_openai_auth = false
supports_websockets = false
request_max_retries = 0
stream_max_retries = 0
```

使用本地 API 模式；个人虚拟Key只放用户本机环境变量。客户端模型目录须使用逻辑编码并关闭 verbosity、加密推理、多模态和服务端工具声明；各客户端版本实际请求字段仍待核对，不能据此宣称 Codex 实机已通过。自动重试应关闭，避免标准客户端无幂等扩展头时将重试计为新调用。

WorkBuddy 随后核对“设置→模型配置→自定义模型”：URL使用平台兼容地址、API Key使用个人虚拟Key、模型名称使用发布的逻辑编码；仅文本及function工具。实际版本的路径拼接、附加参数和重试行为尚未实机验收。未修改用户的 Codex / WorkBuddy 配置。

协议依据：[Codex配置](https://developers.openai.com/codex/config-reference/)、[DeepSeek原生Responses](https://api-docs.deepseek.com/guides/responses_api/)、[WorkBuddy模型配置](https://www.codebuddy.cn/docs/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/Model)、[千问函数工具](https://www.alibabacloud.com/help/en/model-studio/qwen-function-calling)。

本轮经授权完成隔离测试：后端126项、前端79项，共205项通过，失败0、跳过0。其中新增后端兼容回归33项、前端主备发布表单回归1项。覆盖原生Responses与function/apply_patch上下文、WorkBuddy对应的Chat函数协议、终态与用量顺序、受控厂商错误、主备最多两次调用、输出后禁止切换、独立四级预算预占及换汇、权限/部署变化、幂等、取消关闭连接、实际ASGI路由及不支持特性的422/501。测试发现并修复Literal参数接受数字等价值及异常choices/结束原因触发非受控异常；发布弹窗的旧“无自动降级”说明已同步。

复现命令（PowerShell，使用现有依赖）：

```powershell
# 在 backend 目录
$env:PYTHONPATH='tests;src'
./.venv/Scripts/python.exe -X utf8 -B -m unittest test_gateway_compatibility test_budget_currency test_model_stream test_chat test_model_invocation.InvocationInputTests test_model_invocation.KeyPrincipalTests test_feishu_qr test_feishu_auth -q
# 在 frontend 目录，使用现有Node运行时
& 'C:/Users/Administrator/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin/node.exe' --test --test-concurrency=1 tests/proxy.test.mjs tests/vue-runtime.test.mjs tests/request-key.test.mjs
```

后端使用受控HTTP、身份和数据库会话替身；预算用例执行实际预占/结算函数并核对生成的SQL及快照，不证明MySQL真实事务、回滚、行锁或并发行为。前端使用真实无头浏览器及本地Vite合成API。测试阶段未执行MySQL集成套件、0016迁移、收费调用、独立编译/全量构建、业务服务重启或部署；未修改客户端配置。上述205项是测试时完整工作区的结果，包含交接时保留的未提交验收改动；本轮提交按片段排除这些原有改动，没有独立检出提交重新测试。Codex和WorkBuddy实机联调仍待完成，不能把协议隔离回归当作客户端完整兼容验收。

2026-12-23私有Chat主备补齐后的授权验证：按上述后端命令与现有Node 24.24.0重跑，后端140项、前端80项，共220项通过，失败0、跳过0。新增后端14项、前端1项，覆盖实际文本HTTP适配器500后切换及连接关闭、四类允许切换故障、禁止第三次调用、正文后不切换、会话失效及员工变化、备用授权/部署/预算拒绝、停止与服务取消、独立备用费率与四层预算、上下文和输出上限，以及主备快照与弹窗费用展示。仅同步旧测试契约并补充用例，未因测试修改业务代码；Node 18首次启动失败，改用原有Node 24后全部通过，未安装依赖。该结果针对当前完整工作区，包含原有未提交改动，未独立检出提交复测；MySQL事务、迁移和真实厂商及客户端边界不变。

多模态、Skills、RAG及钉钉登录尚未实现。MCP通用最小闭环源码见下文；Chat自动工具编排、完整第三方客户端兼容及生产上线验收仍未完成。

## MCP 通用最小闭环（2026-12-23，已完成隔离回归）

MCP 管理为独立父菜单，下设工具目录 `/mcp/tools`、服务登记 `/mcp/servers`、管理审计 `/mcp/audits`、调用记录 `/mcp/calls`；旧 `/tools` 和 `/mcp` 重定向到工具目录。管理员登记固定Streamable HTTP服务（名称、负责人、测试/生产环境、固定地址、凭据引用），确认启用后执行 `initialize → notifications/initialized → tools/list` 发现工具。工具契约与服务地址生成不可变快照，新契约不自动替换旧发布。管理员核查真实只读副作用和公司公共资源范围、填写依据后，按用户/角色/直属部门任意命中的ACL发布；管理员管理权不自动授予执行权。服务与工具停用均阻止新调用，已发出的远端请求无法撤销。

员工只看当前已授权工具，并可在独立弹窗手动调用。平台仅转发固定业务路由，MCP接口只允许平台服务令牌；员工会话经 `MCP → 平台主体复核 → 认证服务` 实时验证。远程发现结束、`tools/call` 前再次复核同一员工、当前ACL及服务版本，并比对远端工具契约；变化时拒绝，不自动扩大已批准范围。下游仅接收公司公共工具参数和配置的服务凭据，不转交浏览器Cookie或员工身份头。私有业务数据必须以后接入有效用户委托，不能把ACL当成WMS数据权限。

传输按 [MCP Streamable HTTP](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports)、[生命周期](https://modelcontextprotocol.io/specification/2025-11-25/basic/lifecycle) 与 [Tools](https://modelcontextprotocol.io/specification/2025-11-25/server/tools) 规范实现受限客户端，接受2025-11-25/2025-06-18协商结果、JSON或SSE响应及会话头，退出时尽力DELETE会话。仅发现与同步调用，不支持旧HTTP+SSE、stdio、反向sampling/elicitation、异步任务、OAuth发现或外部 `/mcp` 门面；个人模型Key不新增MCP权限，Chat暂不自动调用工具。真实业务服务后续接入，没有虚构WMS订单接口，也没有默认连接真实服务。

运行前由运维在MCP服务配置 `BLM_MCP_GATEWAY_MCP_ALLOWED_ORIGINS`（JSON数组，仅协议、主机、端口，无末尾斜线）和按需配置 `BLM_MCP_GATEWAY_MCP_SERVER_TOKENS`（JSON对象：凭据引用到Bearer令牌）；空白名单默认拒绝所有远端地址，生产服务只允许HTTPS，固定地址禁止查询串、内嵌凭据和跳转。凭据不通过页面录入、不写数据库及审计。`start-local.ps1`已补齐平台→MCP的 `mcp:gateway` 和MCP→平台的 `mcp:principal:inspect` 最小调用范围；自定义部署需同步配置两个方向。

输入最多16KiB，结果最多64KiB，工具发现最多10页/100个且快照合计256KiB；单服务最多4个执行中调用，单次生命周期总超时20秒，不自动重试。首期JSON Schema子集支持显式单一类型、关闭额外属性的对象及required、数组items、长度/数量/数值边界和严格枚举；拒绝 `$ref`、组合、pattern、format等未实现约束。结构化输出声明了Schema时必须匹配，工具content仅接受文本，不加载图片、文件或链接。

调用开始前持久化幂等UUID、工具版本、参数摘要和身份元数据；相同员工同键同参数只返回原调用状态，不重发、不缓存正文，相同键不同参数返回冲突。弹窗首次提交结果不明后只执行GET状态查询，未登记时也不借查询触发执行。超时、断线和取消保留状态，超过60秒的执行中记录在后续同服务调用准入时标为中断未知，不恢复执行。调用记录只有状态、受控错误、耗时、结果大小和请求ID；管理员可见公司记录，员工仅本人，管理与拒绝审计不含参数、结果和凭据。结果仅显示在本次调用弹窗，关闭即清除。

新增 `0017_mcp_center` 迁移和 `backend/sql/20261223_0017_mcp_grants.sql`，仅MCP账号读写四张MCP表；平台与认证账号不新增MCP表权限。沿用菜单205和 `/tools` 路径，名称更新为“MCP 中心”；未扩大角色菜单授权。schema就绪目标已更新0017，必须经授权执行迁移及最小授权后再启动新版服务。

2026-12-23经授权完成本地隔离回归：后端183项、前端89项，共272项通过，失败0、跳过0；相对上次220项新增MCP后端43项、前端9项。覆盖JSON/SSE及分块CRLF、会话协商和清理、固定地址和凭据引用、禁止跳转与重试、工具发现去重及待审核快照、发布Schema和ACL、管理员无执行特权、幂等与并发准入、调用前契约/主体/授权/版本变化、超时及取消终态、元数据审计、HTTP服务范围、同源保护，以及真实无头浏览器中的登记→发现→发布→调用、结果转义和结果不明时只读查询。首轮修正了一处新测试对SQLAlchemy默认值对象的断言写法，最终全部通过，未因测试修改业务代码。

复现命令（现有依赖，PowerShell）：

```powershell
# 在 backend 目录
$env:PYTHONPATH='tests;src'
./.venv/Scripts/python.exe -X utf8 -B -m unittest test_mcp test_gateway_compatibility test_budget_currency test_model_stream test_chat test_model_invocation.InvocationInputTests test_model_invocation.KeyPrincipalTests test_feishu_qr test_feishu_auth -q
# 在 frontend 目录，使用现有Node 24运行时
& 'C:/Users/Administrator/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin/node.exe' --test --test-concurrency=1 tests/proxy.test.mjs tests/vue-runtime.test.mjs tests/request-key.test.mjs
```

验证针对当前完整工作区，包含保留的原有未提交改动。后端数据库会话、认证及远程HTTP使用替身，前端使用本地Vite合成API和真实无头浏览器；未证明MySQL真实事务、行锁、并发幂等及授权脚本可用性。未执行0017迁移、数据库授权、真实远程MCP/业务服务调用、收费模型调用、独立编译或全量构建、业务服务重启、部署或提交推送。通用闭环已通过上述隔离范围，真实业务服务仍待接入验收。

2026-12-23本机启动收口：经用户另行授权，已完整备份本机数据库（mysqldump文件235565字节，含完成标记；未执行恢复演练），将0015升级至0017并执行MCP最小授权。回读确认四张MCP表、主备fallback_snapshot字段及菜单205名称；MCP运行账号可读取四表，均无业务记录。前端5137及后端9000/9001/9002已重启，三个后端readyz的MySQL/schema/Redis均为ok，前端页面与三个服务代理均返回200，未登录MCP入口返回401。未登记或调用真实远程工具，未执行收费模型调用；本次仅执行迁移、授权和启动检查，未重跑测试用例，不代表真实业务联调、恢复能力或生产验收。

2026-12-23菜单拆分：新增父目录60，原菜单205迁为工具目录，保留其角色绑定；调用记录603复制205的角色范围，服务登记601和管理审计602仅管理员导航可见，后端管理权限和工具执行ACL保持原规则。已备份并执行本机菜单脚本 [MCP独立导航](backend/sql/20261223_mcp_navigation.sql)，不增加schema版本。四个页面各自拥有路由与页签，切换时清理页面状态，页面内不再显示四个切换按钮。本次未运行测试或构建，前述272项为拆分前的隔离结果，原MCP浏览器用例仍使用页内切换入口，后续授权测试时需同步。

长期方向是将模型、工具与知识访问纳入统一的权限和审计体系，并逐步接入企业业务场景。

MCP管理父菜单、工作台入口及菜单配置预览统一使用插头图标 `plug`，已加入前后端图标映射与白名单。本机已备份后执行 [MCP菜单图标](backend/sql/20261223_mcp_menu_icon.sql) 并回读确认，仅改变图标，不涉及业务流程；本次未执行测试用例。

菜单命名统一为“MCP 管理”和“Skill 管理”；Skill模块尚未实现，不新增空菜单。现有MCP父菜单更名脚本为 [MCP管理命名](backend/sql/20261223_mcp_management_menu.sql)，在独立导航脚本之后执行；本机已备份、执行并回读确认，不改变路由、角色范围或工具调用权限。本次仅调整名称，未执行测试用例。

## 项目结构

```text
blm-ai-platform/
├── frontend/                       # Vue 3 管理工作空间
├── backend/
│   ├── src/blm_ai_platform/
│   │   ├── platform_gateway/       # 模型管理与模型网关
│   │   ├── auth_service/           # 身份与系统管理
│   │   ├── mcp_gateway/            # 工具网关基础服务
│   │   ├── shared/                 # 配置、认证、客户端与存储
│   │   └── workers/                # 维护进程预留目录
│   ├── alembic/                    # 数据库迁移
│   ├── scripts/                    # 本地维护助手
│   └── tests/                      # 后端测试
├── 业务时序图.md                    # 已实现流程及事务边界
├── 技术方案-blm-ai-platform.html    # 总体技术方案
└── LICENSE                         # 使用许可
```

## 相关文档

- [总体技术方案](技术方案-blm-ai-platform.html)：项目整体设计与架构说明。
- [业务时序图](业务时序图.md)：已实现业务的调用顺序、权限、事务与异常处理。
- [前端说明](frontend/README.md)：页面能力、交互约定与接口边界。
- [后端说明](backend/README.md)：服务实现、接口、配置与数据库迁移说明。

## 使用许可

本项目源码公开，仅限个人非商业学习与研究，不采用 OSI 定义的开源许可证。商业使用及企业内部业务使用需事先取得书面授权；第三方依赖遵循各自许可。完整条款见 [LICENSE](LICENSE)。

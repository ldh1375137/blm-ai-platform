# BLM AI 中台后端

## 模型版本系统提示词（0014）

发布接口可选 `system_prompt`（默认空字符串，最多4000字），随不可变路由版本保存；只有管理员发布列表回显，员工目录与授权视图不返回。修改时发布新版本，旧授权继续使用旧版本；新版本需单独配置费率。0014迁移只增加可空TEXT字段，不回填旧路由，应用要求的迁移头更新为0014，部署时先迁移再重启服务。2026-12-22已获授权完成本机配置备份、0014迁移、三个服务重启及就绪检查，并为测试模型001发布v3，按原v2参数单独配置新版本费率；旧版本、授权及预算不变。已完成前端类型检查、构建、后端语法检查及发布保存/回显核对，未执行测试用例或收费模型调用，不代表模型输出效果已验收。

Chat及模型网关的流式/非流式调用在原客户端消息前增加一条system消息，不修改客户端正文、不替换客户端已有system消息，也不写入Chat可见消息。预占前按合并后的输入检查32条消息及32000 UTF-8字节上限，超限不预占、不调用厂商；提示词输入Token按厂商返回用量计费。管理员底层资源调试不经过发布路由，不注入该配置。提示词用于模型行为约定，接口鉴权与数据访问权限仍由服务端强制执行。

测试模型001 v3已配置：

```text
你是 BLM AI，面向企业内部员工的智能工作助手。默认使用简体中文，表达清晰、简洁，优先直接回答问题，再给出必要的步骤或示例。
协助用户梳理思路、起草文案、分析已提供的信息和解决工作问题。信息不足时先说明缺口，必要时提出简短问题；不编造事实、业务数据、查询结果或已完成的操作。
你当前仅支持文本对话，未接入企业业务查询、文件、MCP或Skills工具。不要声称已经访问内部系统、读取文件或执行操作；涉及实时信息时说明需要可靠来源核验。
尊重企业数据边界，不索取密码、API Key等凭据，不在回答中复述用户意外提供的秘密。对自身身份的介绍使用“BLM AI 企业工作助手”，被问及底层模型时如实说明。
```

独立于业务系统的 Python 后端工程，三个 FastAPI 服务共用一份依赖配置和锁文件

## 使用许可

**仅限个人非商业学习和研究，不可商用**，企业内部业务使用也需事先取得书面授权

个人学习用的 Fork 和修改版本须保留版权声明及原许可；第三方依赖仍适用各自的许可

完整条款见根目录 [LICENSE](../LICENSE)，本项目为“源码公开、限制使用”，不采用 OSI 定义的开源许可证

## 当前范围

菜单分组（2026-12-22）：新增“用量与成本”，包含“员工用量”和“预算费率”，保留原有路由及角色授权。已有环境在旧菜单同步脚本之后执行 `backend/sql/20261222_usage_cost_menu.sql`；只调整菜单配置，无需结构迁移。导航在刷新后读取新层级。

当前源码包含飞书登录与身份管理、系统菜单字典、模型接入发布、申请审批、个人Key及四层预算用量。本机业务库已于2026-12-22按用户授权迁移至0012（个人Key密文），前后端已重启，三个后端服务的存储及版本就绪检查正常。原有本地账号密码登录与飞书登录并存；下文旧版本的运行和测试记录只对应其记录时点。

| 包目录 | 后续职责 | 计划端口 |
| --- | --- | --- |
| `platform_gateway` | 模型网关、模型管理、审批、虚拟 Key、预算、Chat、Skills | 9000 |
| `auth_service` | 登录、员工、部门、角色与数据权限 | 9001 |
| `mcp_gateway` | MCP 目录、发布、权限、工具执行与审计 | 9002 |
| `shared` | 应用工厂、配置、内部契约、错误与日志 | — |
| `workers` | 普通 Python 维护进程，通过内部 API 调度 | — |

## 环境与依赖

- Python：3.12，本机初始化使用 3.12.10
- uv：0.14.0，负责环境管理与依赖锁定
- 构建后端：Hatchling，采用 `src` 包布局
- 当前运行依赖：FastAPI、Uvicorn、Pydantic、Pydantic Settings、PyJWT、HTTPX、SQLAlchemy、asyncmy、Redis、Alembic

cryptography 用于 MySQL 驱动的标准认证流程；MCP SDK 在工具功能实施时再加入

`pyproject.toml` 声明直接依赖，`uv.lock` 记录解析后的传递依赖和文件摘要；锁定依赖不等于安装依赖，也不代表运行行为已验证

## 本地环境

在 `backend` 目录下使用 uv；如果终端找不到 uv，可使用 `python -m uv` 替代

仅创建隔离环境，不安装项目依赖：

```powershell
python -m uv venv --python 3.12 --no-python-downloads
```

首次拉取或依赖变更后，安装锁定依赖：

```powershell
python -m uv sync --locked --no-python-downloads
```

该命令会将项目及依赖安装到 `backend/.venv`，无需手动激活环境；不会向系统 Python 安装项目依赖

有意调整依赖声明后，重新生成并一并提交锁文件：

```powershell
python -m uv lock --no-python-downloads
```

依赖仅安装在本地虚拟环境，不会写入 Git；启动入口不自动执行迁移，存储配置和实际可用状态由就绪接口检查

## 启动三个服务

在三个终端中分别进入仓库的 `backend` 目录，执行对应命令；每条命令启动一个独立进程

平台网关：

```powershell
python -m uv run --locked --no-sync python -m uvicorn blm_ai_platform.platform_gateway.app:app --host 127.0.0.1 --port 9000 --no-access-log
```

认证服务：

```powershell
python -m uv run --locked --no-sync python -m uvicorn blm_ai_platform.auth_service.app:app --host 127.0.0.1 --port 9001 --no-access-log
```

MCP 网关：

```powershell
python -m uv run --locked --no-sync python -m uvicorn blm_ai_platform.mcp_gateway.app:app --host 127.0.0.1 --port 9002 --no-access-log
```

命令使用已安装的虚拟环境依赖，不自动同步；首次运行前需完成 `uv sync --locked --no-python-downloads`

本地开发可在命令末尾添加 `--reload --reload-dir src`；按 `Ctrl+C` 停止当前服务

| 服务 | API 文档 | 存活检查 | 就绪检查 |
| --- | --- | --- | --- |
| 平台网关 | http://127.0.0.1:9000/docs | http://127.0.0.1:9000/healthz | http://127.0.0.1:9000/readyz |
| 认证服务 | http://127.0.0.1:9001/docs | http://127.0.0.1:9001/healthz | http://127.0.0.1:9001/readyz |
| MCP 网关 | http://127.0.0.1:9002/docs | http://127.0.0.1:9002/healthz | http://127.0.0.1:9002/readyz |

三个服务分别提供 `/openapi.json` 和受服务认证保护的 `/internal/v1/service-info`；员工和模型业务路由按下文各模块说明提供，工具执行尚未实现

`GET /healthz` 返回 HTTP 200，例如：

```json
{"service": "platform-gateway", "status": "ok"}
```

`GET /readyz` 在应用、MySQL、Redis 和迁移版本全部就绪后返回 HTTP 200；未完成启动、缺少配置、连接失败或版本不匹配时返回 HTTP 503

存储就绪响应示例：

```json
{
  "service": "platform-gateway",
  "status": "ready",
  "checks": {"mysql": "ok", "schema": "ok", "redis": "ok"}
}
```

状态只返回 `ok`、`not_configured`、`unavailable`、`version_mismatch`，不返回连接串或数据库原始错误；健康与存储就绪不代表员工业务功能已完成

所有命令仅监听本机回环地址，仅用于本地开发；内部服务认证不替代未来员工权限校验

## 公共配置

配置从进程环境变量读取，服务前缀分别为 `BLM_PLATFORM_GATEWAY_`、`BLM_AUTH_SERVICE_` 和 `BLM_MCP_GATEWAY_`

| 后缀 | 默认值 | 含义 |
| --- | --- | --- |
| `ENVIRONMENT` | `local` | `local` / `test` / `production` |
| `LOG_LEVEL` | `INFO` | `DEBUG` / `INFO` / `WARNING` / `ERROR` |
| `DOCS_ENABLED` | `true` | 控制文档和 OpenAPI 端点，生产按需关闭 |
| `INTERNAL_TIMEOUT_SECONDS` | `3` | 内部请求总超时及连接超时，范围大于 0 且不超过 30 秒 |
| `INTERNAL_TOKEN_TTL_SECONDS` | `60` | 签发的服务令牌有效期，最大 300 秒 |
| `TRUSTED_CALLERS` | `{}` | 允许的调用方及其凭据、最大调用范围 |
| `INTERNAL_TARGETS` | `{}` | 允许访问的目标及其地址、凭据、最大调用范围 |
| `MYSQL` | 未配置 | 本服务的 MySQL 连接参数和运行账号 |
| `REDIS` | 未配置 | 本服务的 Redis 连接参数 |
| `STORAGE_CHECK_TIMEOUT_SECONDS` | `3` | 存储检查的独立总超时 |

示例变量见 [.env.example](.env.example)，示例不包含可用凭据。默认不读取 `.env`，如需本地文件配置，在 Uvicorn 命令末尾加 `--env-file .env`，真实 `.env` 不提交

服务身份由应用入口固定，不能通过环境变量改成其他服务；非法参数在启动时拒绝，校验错误不展示输入值

MySQL / Redis 可通过 JSON 对象或双下划线嵌套字段注入，例如 `BLM_AUTH_SERVICE_MYSQL__USERNAME`。字段示例见 `.env.example`；不将真实密码写入仓库

## MySQL、Redis 与迁移

本地逻辑库为 `blm_ai_platform`，使用服务器默认的 InnoDB、utf8mb4 和排序规则。时间在数据库会话中统一使用 UTC

| 账号 | 当前权限 | 用途 |
| --- | --- | --- |
| `blmai_platform` | 仅查询 `alembic_version` | 平台网关运行 |
| `blmai_auth` | 仅查询 `alembic_version` | 认证服务运行 |
| `blmai_mcp` | 仅查询 `alembic_version` | MCP 网关运行 |
| `blmai_migrate` | 仅平台库内的结构和数据迁移权限 | 独立 Alembic 命令 |

服务不使用 root 或迁移账号。后续新增业务表时，再按表所属服务授予必要权限，不提前给三个运行账号整个库的写权限

每服务默认 MySQL 连接池为 5 个常驻上限加 5 个溢出上限，Redis 最多 10 个连接；三个服务分别持有连接池。MySQL 会话按请求创建，业务显式提交事务，未提交的事务在会话关闭时回滚

当前版本为 `20261220_0001`。基线不创建业务表，只有工具维护的 `alembic_version` 元数据表；该表保留 Alembic 标准结构，不作为业务表套用业务公共字段规范

应用启动和 `/readyz` 均不会创建或修复表。版本必须与应用声明一致，缺表、旧版、新版或多分支版本均不能被视为就绪。迁移文件和应用预期版本需一并维护

在 `backend` 目录执行独立迁移：

```powershell
.\.venv\Scripts\python.exe -m alembic upgrade head
```

命令必须预先通过 `BLM_MIGRATION_MYSQL` 或 `BLM_MIGRATION_MYSQL__...` 注入专用账号。仓库中的 `alembic.ini` 不包含数据库地址和密码；当前未定义 ORM 业务模型，不启用自动生成业务表迁移

asyncmy 默认禁止不安全地自动获取认证公钥。本机通过 `MYSQL__SERVER_PUBLIC_KEY_FILE` 固定已安装 MySQL 实例的服务器公钥，不切换认证插件。该配置用于本机认证，不代表连接具有 TLS 加密；跨主机生产连接需另外完成 TLS 配置和验证

Redis 连接本机 Memurai，使用 DB 0；业务键通过 `storage.redis_key(suffix)` 生成，例如 `blm-ai:auth-service:...`。前缀是命名隔离，不代表 Redis ACL 强隔离。就绪检查只执行 PING，不写业务键，Memurai 仅用于本地开发

隔离测试可显式设置 `environment=test, storage_required=False`；本地和生产配置不允许跳过存储检查

## 本机加密凭据与启动助手

本次本机账号凭据使用 Windows DPAPI 加密保存于 `%USERPROFILE%\.config\blm-ai-platform\local`，仅供当前 Windows 用户使用；该目录位于仓库外，不适合作为生产秘密管理方案

脚本约定的文件为四个 `blmai_*.credential.xml`、`redis.credential.xml` 和服务器公钥 `mysql-server-public-key.pem`。脚本不创建、重置账号，不包含内置密码；换电脑时需重新准备该机器的凭据

在 `backend` 下启动三个后台本地服务：

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\start-local.ps1
```

脚本读取各服务自己的运行凭据，以进程环境注入，服务之间不注入迁移账号；服务认证按调用方向生成临时秘密，仅存在于进程环境，不写到文件。端口被占用时停止操作，不覆盖已有服务

脚本只发起启动，启动后访问各服务 `/readyz` 确认存储状态；日志和进程登记在 `%LOCALAPPDATA%\blm-ai-platform\runs`，不写入仓库

使用本机专用迁移凭据执行迁移：

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\migrate-local.ps1
```

执行迁移前应先检查本轮迁移内容。普通服务启动不会调用该脚本；基线重复执行不会重新创建业务数据

## 内部服务认证与调用

服务凭据与员工 Cookie、员工虚拟 Key 分开，采用 PyJWT 的 HS256 签发和验证，不自行实现签名算法

每个调用方向使用独立的随机秘密，至少 32 字节，接收方仅信任显式配置的调用者。凭据由部署环境注入，不提供默认共享秘密，不输出到日志或响应；当前不提供凭据生成或持久化脚本

例如平台调用认证服务：

- 平台的 `INTERNAL_TARGETS` 以 `auth-service` 为键，配置 `url`、`secret` 和 `scopes`
- 认证服务的 `TRUSTED_CALLERS` 以 `platform-gateway` 为键，配置该方向相同的 `secret` 和允许的 `scopes`
- 反向调用和其他目标使用另外的凭据，不复用该方向秘密

服务令牌通过 `Authorization: Bearer` 传输，验证签名、issuer、audience、iat、nbf、exp、jti 和用途；令牌最大有效期 5 分钟，调用范围不能超过接收方配置

`GET /internal/v1/service-info` 要求 `service:inspect` 范围，仅返回服务名与版本，用于验证认证链，不返回员工、部门或秘密信息。未认证返回 401，范围不足返回 403

每个应用启动时创建 `app.state.internal_client`，通过 `get_service_info(target)` 访问固定接口；只允许配置的目标，不接收任意 URL、不跟随重定向、不自动重试。连接池随应用关闭释放

该诊断调用失败返回受控的 502 / 503，不透传下游响应正文。当前仅提供平台网关到认证服务的浏览器会话复核，不提供通用员工主体委托；服务认证通过也不授予员工模型、数据或工具权限。生产跨主机或不可信网络必须另行配置 TLS

## 追踪、日志与错误

外部请求生成新的 `request_id` 和 `trace_id`，响应通过 `X-Request-ID`、`X-Trace-ID` 返回；只有内部服务认证成功后，才接受格式合法的上游关联标识并继续传播

员工、部门、角色和内部身份类请求头会被移除，不用客户端提供的身份头做授权。请求上下文通过 ContextVar 隔离，兼容异步并发与流式响应

错误响应示例：

```json
{
  "error": {"code": "invalid_service_token", "message": "内部服务认证失败"},
  "request_id": "关联请求标识",
  "trace_id": "关联链路标识"
}
```

HTTP、参数、业务和未知异常共用该格式；健康接口的就绪状态响应保留原格式。500 不暴露异常原文，参数错误不回显输入值

JSON 日志包含服务、环境、关联标识、路由模板、HTTP 状态和耗时；不记录请求正文、认证头、Cookie、查询参数或原始下游错误。未匹配路由仅记录 `<unmatched>`。未知异常保留异常类型及文件名、行号和函数位置，不记录异常原文或局部变量

Uvicorn 原始访问日志关闭，避免重复记录带查询参数的地址；服务器重复报告异常时只保留安全提示

## 验证命令

在 `backend` 下执行公共底座回归测试，使用标准库 unittest 和本地 ASGI / 模拟 HTTP 传输，不连接业务系统或数据库：

```powershell
.\.venv\Scripts\python.exe -X utf8 -B -m unittest discover -s tests -v
```

## 配置与版本管理

真实密码、厂商 Key 和连接凭据不得写入源码、锁文件或说明文档；后续通过本地环境变量和受控配置注入

本地虚拟环境、缓存、构建产物和 `.env` 文件由 `backend/.gitignore` 排除；真实环境配置不随源码交付

根目录提供 [项目总览与新设备开发指引](../README.md) 和 HTML 技术方案，工程配置和详细开发说明集中在 `backend`

## 飞书登录（20261221_0008）

使用国内飞书企业自建应用，浏览器从同源 `POST /api/v1/auth/feishu/authorize` 发起授权，`GET /api/v1/auth/feishu/callback` 接收回调。认证服务检查五分钟浏览器状态、一次性Redis记录、PKCE、企业标识、员工ID与在职状态，成功后设置HttpOnly会话Cookie。后续 `/api/v1/me`、服务间浏览器与个人Key身份复核兼容原有有效本地账号及配置企业和应用下已关联的飞书员工，统一使用主账号会话版本。

首次登录自动创建普通员工；仅首次建号时与本机指定open_id一致的员工额外获得平台管理员角色，不将首个登录者自动设为管理员，也不在后续登录时恢复被移除的管理员角色。角色和模型授权由中台维护。姓名及部门变更在重新登录时同步，部门或状态变化递增 `platform_user.session_version` 使旧会话失效。

`auth_feishu_identity` 使用应用、企业、open_id唯一关联稳定员工ID；`auth_feishu_department` 使用企业及open_department_id映射稳定部门ID，允许同名部门。外部标识按原值区分大小写。已有员工、密码摘要、模型授权和业务账本保留，不按姓名或邮箱自动合并；原有有效本地账号无需绑定飞书即可继续密码登录与Key身份复核，现有角色及模型授权仍由中台校验。

`POST /api/v1/auth/local/login` 保留原有账号密码登录、同源保护及账号/IP限速。改密、重置密码、手工创建员工及部门、手工修改员工资料与部门的HTTP入口仍已移除。本地管理员初始化命令已停用。当前接口与角色范围见后续“员工、部门与角色”。

本地配置、飞书权限与重定向设置见 [飞书本地联调](飞书本地联调.md)。本机已备份并执行0008迁移与 `sql/20261221_0008_feishu_grants.sql`。迁移新增会话版本与映射表、取消部门名称唯一约束并逻辑删除旧手工维护权限；MySQL DDL不能整体事务回滚，其他环境升级前仍须授权并备份。

当前是登录时同步的组织快照，不是全量通讯录镜像。多个部门时，现有预算及数据范围使用飞书返回的第一个有效非根部门，不叠加跨部门权限；无有效部门时为0。尚未接入离职、冻结和调岗事件；已发放会话和个人Key不会因飞书侧变更立即失效，重新登录检测或中台撤权前存在状态延迟，正式使用前需补齐实时组织同步。

## 模型厂商与资源配置（20261220_0004，本机已建表）

当前支持DeepSeek与阿里云百炼千问，GLM适配、前端入口、启动注入及本机GLM凭据已移除。厂商地址、启停、超时、模型登记与单轮输出限制均从数据库读取；不再使用DeepSeek/GLM API Key环境变量，也不从本机厂商凭据文件回退。厂商调试资源不等同已发布的员工逻辑模型，员工申请与预算已实现，正式文本Chat见文末0013说明；均不由调试资源直接授予调用权。

### 表结构与数据归属

四张表均由platform-gateway唯一维护，属于公司共享配置，使用tenant_id隔离，当前固定0，不接受客户端指定公司，也不按业务owner划分。所有表包含统一创建/修改/删除审计、逻辑删除与版本字段；使用目标数据库默认InnoDB和utf8mb4配置，不额外指定表级引擎、字符集或排序规则。完整DDL定义冻结在 `alembic/versions/20261220_0004_model_resources.py`。

| 表 | 主要字段与约束 | 当前数据 |
| --- | --- | --- |
| `fd_model_provider` | 厂商code、显示名称、官方base_url、status、timeout_seconds、最近凭据检查状态和时间；租户+厂商code唯一 | 2条，DeepSeek/千问 |
| `fd_model_credential` | provider_id、Fernet密文、加密版本、status；租户+厂商唯一，外键到厂商 | 2份加密凭据 |
| `fd_model_resource` | provider_id、厂商model_code、显示名称、status、debug_max_tokens、context_window、thinking_mode、catalog_source；租户+厂商+型号唯一 | 4个型号 |
| `ex_model_config_audit` | provider_id、resource_id、action、request_id、无秘密的变更详情 | 初始化2条；配置变更时追加 |

业务VARCHAR至少300，字符串唯一索引按实际接口上限设置前缀；整数状态为INT，未知上下文窗口用0表示。`debug_max_tokens` 为平台管理员单轮限制，范围32～2048，默认2048，不代表厂商原生最大输出能力。当前只支持 `thinking_mode=2` 关闭思考；DeepSeek发送 `thinking.type=disabled`，千问发送顶层 `enable_thinking=false`。型号来源1表示官方目录，2表示官方文档参考，不代表账号已开通该模型。

初始化时已通过DeepSeek官方只读目录导入 `deepseek-flash`、`deepseek-v4-pro`，目录请求返回200。千问登记 `qwen-plus`、`qwen-flash`，默认北京兼容端点 `https://dashscope.aliyuncs.com/compatible-mode/v1`，凭据状态为待验证，未发送收费生成请求。Key按地域/业务空间使用；如实际Key不属于北京，应在模型页配置对应官方地址，不能把未验证状态视为鉴权成功。

### 凭据与运行配置

厂商API Key由已有cryptography库的Fernet认证加密后存放独立凭据表；读取配置只返回是否已配置，不返回明文、密文或主密钥。解密主密钥只通过 `BLM_PLATFORM_GATEWAY_MODEL_CREDENTIALS_MASTER_KEY` 注入平台服务，本机启动脚本从仓库外 `~/.config/blm-ai-platform/local/models.master.credential.xml` 读取Windows用户/机器绑定加密文件。认证和MCP服务不接收此主密钥，也没有模型表权限。

主密钥不随数据库备份保存；恢复模型配置必须同时安全保有匹配的主密钥，不能在已有密文时直接生成替换主密钥。本机原厂商加密文件只保留为导入凭据，运行时不再读取它们；换Key应使用模型配置接口，使数据库与审计同步。GLM凭据文件已删除。所有源码、文档、日志和前端都不得包含真实Key。

只允许固定DeepSeek地址和百炼官方兼容地址，包括官方地域域名与受约束的业务空间域名。禁止任意URL、重定向、客户端身份头和自动重试。生成超时存于厂商配置，范围5～120秒；前端等待上限150秒。打开、刷新页面与健康检查均不发送生成请求，也不自动请求厂商目录。

### 管理接口与界面

所有以下接口均要求认证服务实时复核的平台管理员身份，写请求还要求同源保护。`provider`只接受`deepseek`、`qwen`。

| 接口 | 行为 |
| --- | --- |
| `GET /api/v1/admin/{provider}` | 读取数据库中的配置、凭据存在状态、最近验证状态和已登记型号；不调用厂商 |
| `PUT /api/v1/admin/{provider}/config` | 保存name、base_url、status、timeout_seconds、version；可选api_key写入加密凭据，省略时保留原Key |
| `PUT /api/v1/admin/{provider}/models/{model_code}` | 保存status、debug_max_tokens、version，不切换到任意未登记型号 |
| `POST /api/v1/admin/{provider}/chat` | 从数据库读取最新有效配置，校验厂商/型号启用、输出上限及加密版本后调用；消耗厂商额度 |

配置采用乐观版本校验，冲突返回409，厂商配置与凭据更新、审计在同一事务中提交。改Key或地址后重置凭据验证状态；旧配置请求的结果不会覆盖并发更新后的新配置状态。仅返回最终回答、结束原因及实际Token统计，不保存输入、回答或隐式思维过程，也不虚构金额。异常或超时仍可能产生费用。

前端模型页可切换厂商，在“厂商与模型配置”中保存地址、启停、超时和可选的新Key；型号调试状态与输出限制也持久化。刷新页面和服务重启不会恢复成源码默认值。API Key输入提交后清空，不从数据库回显。此阶段只维护已登记型号的调试配置，不提供员工逻辑模型发布与预算豁免。

### 本机执行记录与验证边界

已执行0004迁移及 `sql/20261220_0004_model_grants.sql`，平台运行账号只获得四张模型表的最小读写权限，没有DDL或删除权限；审计表只查询和追加。迁移前备份：`%LOCALAPPDATA%/blm-ai-platform/backups/20261220-230321/blm_ai_platform_before_0004.sql`，目录仅当前用户和SYSTEM可访问。迁移禁止自动downgrade，避免丢失凭据及配置审计。

已完成数据库写入/回读和服务启动核对：三个readyz返回200，管理员通过前端代理读取两家厂商配置正常，原GLM入口返回404。未提交模型生成请求，千问实际鉴权与生成权限尚未验证；未运行测试用例、TypeScript检查或正式构建，尚未验收浏览器完整交互与配置修改的业务回归。

官方依据：[百炼接入与地域](https://help.aliyun.com/zh/model-studio/compatibility-of-openai-with-dashscope)、[千问思考模式](https://help.aliyun.com/zh/model-studio/deep-thinking/)、[DeepSeek模型目录](https://api-docs.deepseek.com/api/list-models/)。

## 员工、部门与角色（0008后当前契约）

员工及部门由飞书提供，管理页面只展示已映射目录。角色分配保留当前公司、本人及明确管理部门的数据边界，平台管理员不自动获得模型使用资格。管理员分配角色或修改角色动作时递增统一会话版本，旧会话下次请求需重新登录；不能移除当前管理员自己的平台管理员角色。

| 接口 | 行为 |
| --- | --- |
| `GET /api/v1/users` | 分页读取本人、明确管理部门或公司范围内的飞书员工 |
| `PUT /api/v1/users/{id}/roles` | 管理员分配启用角色及明确部门范围，携带version，事务内审计并撤销旧会话 |
| `GET /api/v1/departments` | 当前身份可见的飞书已同步部门，只读 |
| `GET /api/v1/roles` | 启用角色、动作及范围说明 |
| `GET /api/v1/identity-audits` | 有权限的员工分页读取身份审计 |

ID使用字符串传输，避免随机63位整数在浏览器丢失精度。部门负责人必须至少指定一个启用部门；部门范围不自动沿飞书组织树继承。全部写请求仍需Cookie、同源校验与自定义请求头。

## 下一步

模型发布与审批见0005，模型网关（个人Key与文本调用）见0006及文末流式说明；后续继续流式及Chat验收、Responses、工具链及其他身份源，按阶段验证。

## 使用申请与审批（20261221_0005）

0005阶段提供“发布逻辑模型 → 员工申请 → 平台管理员单级审批 → 查看授权 / 撤权”。部署限定一个主型号，无自动降级。模型网关的个人Key、调用接口与预占结算见0006；仍不向员工开放管理员调试接口。授权列表的 `invocation_available` 仅表示授权状态有效，不检查Key、费率、部门/员工预算或可用余额，不能据此承诺某次调用成功；员工以个人Key查询 `/v1/models`，实际提交时再次检查预算并预占。

### 数据与事务

0005新增8张平台专属表：`fd_model_product`、`fd_model_route`、`fn_model_company_budget`、`od_model_application`、`od_model_approval_decision`、`fd_model_grant`、`fn_model_grant_budget`、`ex_model_access_audit`。表结构冻结在 `alembic/versions/20261221_0005_model_access.py`，不会因后续运行模型代码变化而改变历史迁移。按单公司tenant_id=0隔离，不使用WMS业务owner；平台运行账号维护业务表，审批决定和审计表仅查询、追加，不授予UPDATE/DELETE。迁移和运行授权分别执行。

- 状态：申请pending/approved/rejected/cancelled；授权active/revoked/expired/suspended，过期和停用按当前状态计算。撤权不修改历史审批事实。
- 提交从已认证主体绑定员工和部门快照，不接受前端指定申请人。列表与撤回强制限制本人；部门负责人和资源管理员不默认获得审批权或他人申请正文。
- 待审唯一槽约束同一员工同一逻辑模型仅一个待审申请；提交UUID幂等键绑定原载荷，重复请求返回同一申请，改变载荷返回409。
- 所有申请状态变更先锁逻辑模型，再锁申请。审批仅平台管理员，禁止自批；同一申请只有一个终态决定，审批UUID幂等键与载荷绑定；并发审批或审批/撤回仅一个终态成功。
- 批准前经服务认证与当前管理员会话复核申请人仍可用；锁定并校验模型、厂商和真实型号仍启用、发送地址未变化、申请路由仍为当前发布版本。申请人在检查后被停用的并发窗口仍须由将来的实际调用入口再次复核，不能只信历史授权。
- 批准金额不得高于申请金额，有效期不得超出申请期限且必须晚于当前时间。同币种公司月度上限须已启用且不低于批准金额；未配置预算不会默认为无限额度，不自动创建或提高公司上限。
- 一个事务保存决定、授权、个人预算规则、旧授权替换和审计。续期/提额批准原子撤销该员工该模型旧的有效授权，保留历史，避免叠加。
- 公司月度金额规则是共享消费上限，不是员工预分配余额；个人有效金额上限取个人获批金额与公司上限的较小值，不展示“剩余额度”。尚无账本、价格和实际扣减，本阶段不得将规则当作可用计费系统；后续扣减必须按员工身份聚合，不能通过换模型或重新申请重置当月历史消耗。
- 发布产生不可变路由快照，包含厂商、型号、发送地址与数据范围说明。新版本不扩大旧授权；旧待审申请遇版本变化须撤回重提。停用模型/厂商/型号或改变发送地址后，授权查询显示暂停；凭据轮换不改变已批准部署身份。
- 金额为Decimal(24,6)，API金额必须使用十进制字符串；币种是平台本地字典CNY/USD（1/2），不依赖AMS。所有ID以字符串返回，时间保存UTC，前端按Asia/Shanghai显示。

### 接口

| 方法 | 路径 | 权限与作用 |
| --- | --- | --- |
| GET | `/api/v1/model-catalog` | 登录员工，已发布逻辑模型，分页20条 |
| POST / GET | `/api/v1/model-applications` | 本人提交 / 分页查询，支持状态筛选 |
| POST | `/api/v1/model-applications/{id}/cancel` | 本人撤回待审申请，携带version |
| GET | `/api/v1/model-grants` | 本人授权分页及当前状态 |
| GET | `/api/v1/admin/model-applications` | 平台管理员审批列表，默认pending |
| POST | `/api/v1/admin/model-applications/{id}/decisions` | approve/reject、意见、version、request_key；approve还需批准金额及期限 |
| GET | `/api/v1/admin/model-grants` | 平台管理员查看公司授权 |
| POST | `/api/v1/admin/model-grants/{id}/revoke` | 携带version与原因撤权 |
| GET | `/api/v1/admin/model-deployments` | 可发布的已登记型号元数据，无密钥 |
| GET | `/api/v1/admin/model-products` | 逻辑模型管理分页 |
| POST | `/api/v1/admin/model-products/publish` | code、name、resource_id、data_policy、version；新增时version=0 |
| PUT | `/api/v1/admin/model-products/{id}/status` | 启停及version检查 |
| GET / PUT | `/api/v1/admin/company-model-budgets` / `/{CNY或USD}` | 公司月度共享上限、规则状态、version和原因 |

浏览器写接口沿用HttpOnly会话、自定义请求头与同源校验。Vite优先把以上路径转发到9000，其他身份API仍到9001；生产代理必须同步这一规则。新路由须先于旧的 `/admin/{provider}` 路由注册，避免逻辑模型路径被厂商参数捕获。

新增内部 `GET /internal/v1/auth/session/users/{id}`：已有 `auth:session:inspect` 服务范围加当前平台管理员会话双重校验，只复核申请人的当前身份状态，不允许平台直接读账号表，也不返回密码或厂商凭据。

### 本地启用与当前边界

已获用户本轮明确授权，在本机 `blm_ai_platform` 执行0005迁移、`sql/20261221_0005_access_grants.sql` 最小授权并重启三个后端。执行前确认库默认InnoDB、utf8mb4，备份位于 `%LOCALAPPDATA%/blm-ai-platform/backups/20261221-110448-before-0005/blm_ai_platform_before_0005.sql`，目录仅当前用户和SYSTEM可访问。迁移后8张新表存在，三个服务readyz均返回200；没有预置公司预算、发布逻辑模型或示例授权，没有发起收费模型请求。

首次使用：平台管理员进入“模型发布与预算”，填写真实数据发送范围并发布已登记型号，再显式配置所需币种的公司上限；员工在“模型目录”申请，另一位平台管理员在“使用审批”处理。当前仅有一位平台管理员时，应由其审批其他员工申请；本人申请需要另一个被明确授予平台管理员角色的账号，不设置自批后门。

未运行单元/集成测试、TypeScript检查或正式构建。服务启动、就绪检查和只读回读不等于完整业务验证；审批通过/驳回/撤回、金额边界、越权、并发终态、重复载荷及事务回滚尚待授权验证，不自动写入测试申请或预算。MySQL DDL不支持整体回滚，迁移失败需按实际表状态恢复，禁止自动删除审批历史回退。

## 模型网关（个人Key与文本调用，20261221_0006起）

员工或业务应用使用个人虚拟Key访问模型网关；网关校验身份、模型授权与预算后，使用服务端托管的厂商真实Key调用模型，返回结果并记录用量与估算费用。个人Key是网关访问凭证，厂商真实Key不下发给员工。

2026-12-22新增0012迁移源码：新领取或轮换的个人Key除SHA256摘要外，还用平台主密钥加密保存。本人通过当前会话发起飞书扫码，认证服务核对同一员工及会话后签发60秒一次性证明；平台消费证明后才返回当前有效Key，并记录不含秘密的审计。旧Key只有摘要，无法还原，需先轮换。2026-12-22已按用户授权执行0012迁移并重启服务，确认新增可空密文字段及三个后端服务就绪；真实扫码与业务页面仍待验收。

本节描述本次新增源码。本机已于2026-12-21完成0006迁移、最小授权及三个后端启动；后端146条、前端代理29条用例通过，前端类型检查与构建通过，未发起收费模型调用。前端本次未持久启动或做浏览器验收。0005及更早章节中的运行与测试记录是历史状态。

### 表结构与启用

| 表 | 用途 |
| --- | --- |
| `fd_virtual_key_account` | 稳定员工ID对应的唯一当前Key指针和锁版本 |
| `fd_virtual_key` | 公开标识、SHA256摘要、状态及到期时间；0012起新Key另存加密密文，不存明文 |
| `od_virtual_key_command` | 领取/轮换命令幂等记录，仅追加，不含秘密 |
| `fn_model_price_rule` | 路由当前费率、输出上限、单次保守预占和依据 |
| `fn_model_subject_budget` | 部门、员工同币种跨模型月度上限 |
| `fn_model_quota_bucket` | 公司、部门、员工、员工模型四层月度已用及预占 |
| `od_model_usage_attempt` | 每次调用、费率快照、原账期、Token及结算状态 |

结构冻结在 `alembic/versions/20261221_0006_virtual_keys_invocation.py`，不导入运行模型定义。共用审计字段、数字状态、金额DECIMAL(24,6)、UTC DATETIME；业务VARCHAR至少300，公共姓名字段沿用64。按tenant_id隔离，当前固定0，不采用WMS的owner_id。不新增默认预算、费率、Key、授权或示例调用。

待获数据库写入授权后：备份本机 `blm_ai_platform`，确认默认InnoDB、utf8mb4及当前0005版本；使用迁移账号在backend目录执行 `.\.venv\Scripts\python.exe -m alembic upgrade head`；由授权账号执行 `sql/20261221_0006_invocation_grants.sql`，仅给平台运行账号7张表的必要读写权限，命令表只有SELECT/INSERT，没有DELETE或DDL权限。MySQL DDL不能整体回滚，失败需核对已创建对象，禁止自动删除历史后降级。

重启时须同时更新平台目标与认证服务受信调用方的 `auth:principal:inspect` 范围；`scripts/start-local.ps1` 已为这一对服务加入范围。新内部接口 `GET /internal/v1/auth/users/{id}` 只接受该服务范围，不接收个人Key，也不要求浏览器Cookie；返回当前有效员工身份，不向平台开放认证表。身份服务不可达时员工调用失败关闭。按新源码启动但未迁移时 `/readyz` 返回503。

管理员还需显式配置：公司同币种上限、员工当前部门上限、员工跨模型上限、授权中的员工模型上限，以及绑定路由的输入/输出每百万Token费率、单次预占、最大输出Token、价格依据与启用状态。已有发布与审批路径继续使用；审批禁止自批。缺任何必要配置时不发送厂商请求。

### 接口与凭据生命周期

| 接口 | 权限与行为 |
| --- | --- |
| `GET/POST /api/v1/virtual-key` | 本人浏览器会话查询元数据或领取/显式轮换 |
| `POST /api/v1/virtual-key/revoke` | 本人带版本撤销，浏览器会话独立 |
| `GET /api/v1/admin/virtual-keys` | 平台管理员分页查看当前Key公开元数据 |
| `POST /api/v1/admin/virtual-keys/{user_id}/revoke` | 平台管理员带版本及原因撤销 |
| `GET/PUT /api/v1/admin/invocation-budgets` | 平台管理员配置部门/员工预算 |
| `GET /api/v1/admin/invocation-prices`、`PUT /api/v1/admin/invocation-prices/{route_id}` | 平台管理员配置路由估算费率 |
| `GET /api/v1/model-usage`、`GET /api/v1/admin/model-usage` | 本人或平台管理员查看用量元数据 |
| `POST /api/v1/admin/model-usage/{id}/reconcile` | 管理员带版本、金额和依据核对未决调用 |
| `GET /v1/models` | 个人Bearer Key查询当前授权、部署、费率及预算配置均有效的逻辑模型 |
| `POST /v1/chat/completions` | 个人Bearer Key，流式及非流式纯文本子集；流式规则见下文最新说明 |
| `POST /v1/responses` | 验证Key后明确返回501，未实现Responses |

个人Key随机秘密为32字节，使用独立公开标识定位，再比对完整Key摘要。每人只有一个当前Key；有效期由本人显式填写且最长366天。领取/轮换以员工行锁、版本与持久化UUID命令保证唯一性。成功响应仅显示一次明文；同命令重试只返回已处理状态，无法重放明文，丢失后须明确发起新轮换。管理接口绝不返回摘要或明文。Key仅有模型调用权限；不能代替浏览器管理会话、厂商Key或服务令牌。

调用每次检查Key及当前员工有效状态，随后锁定复核Key与固定授权。撤销、轮换及授权变更阻止后续请求，不承诺取消已经发送给厂商的请求。退出浏览器与Key撤销分别处理；停用员工将阻止其Key新调用。Key不写浏览器持久存储，不写日志和业务审计。

### 调用、预算与失败处理

调用必须提供 `Authorization: Bearer <个人Key>` 和 `Idempotency-Key: <新UUID>`；body接受逻辑 `model`、文本 `messages`、显式 `max_tokens`，以及可选布尔值 `stream`、`n:1`；`stream:true` 时可传 `stream_options: {"include_usage": true}`。消息最多32条，单条最多16000字符，总文本最多32000 UTF-8字节；输出不超过8192且受路由费率配置进一步限制。只开放明确关闭思考的资源。工具、图片、额外采样参数和Responses均不支持，不能宣称客户端完整兼容。

依次锁员工Key指针、模型产品及相关配置，再按公司→当前部门→员工→员工模型锁规则和月度桶。每层检查 `已用+预占+本次预占<=当前上限`，同一事务增加四层预占并登记调用，提交后才发送一次厂商请求；提交前任一步失败均回滚、不转发。四层是同一笔成本的约束视图，不能相加为总费用。每员工最多一个进行中请求，每分钟最多30次已登记调用。

同员工同UUID只登记一次，重复返回409且不重发上游；正文不保存，所以不会回放旧回答。中断后应查询用量并核对，不要自动更换UUID重试。每次按不可变授权路由发送，不自动切换模型或厂商。管理员原有调试入口不接入本账本，不能作为员工调用入口。

账期取上海自然月并保存UTC月初；费用与预占绑定原账期和发起时部门。轮换Key、续批授权和重新发布都不会清零稳定员工/模型的用量桶。厂商Token字段只接受非负JSON整数，拒绝布尔值、字符串和浮点数，格式异常时保留预占；可信Token按费率快照估算并向上取六位小数，一次性释放原预占并计入已用；费率使用统一保守输入/输出口径，不区分缓存优惠，不等同真实账单，也没有已证明的严格计费上界。

超时、上游失败、异常用量或结算中断均保留预占，状态为进行中/待核对，不自动退款或重试。若观察到的估算成本超过预占，保存Token并停用仍匹配该快照版本的费率，追加审计，等待核对和调整。管理员须依据厂商记录填写金额与原因；无明确失败码的进行中记录至少等待5分钟才允许核对。核对锁定调用及原桶，只处理一次，可根据证据填零或高于原预占的金额。没有自动账单拉取或后台补偿任务。

员工通过“访问密钥”管理本人Key。超管隐藏此菜单，访问旧地址时转到资源管理下的“员工密钥”：查看已领取员工的当前Key，支持按员工ID、公开标识前缀及状态分页查询，展示员工、当前主部门、领取/轮换时间、最近登记调用、有效期和状态。管理员只能查看公开资料及带原因撤销，不可代领、轮换或查看明文；撤销保留登录、授权和历史用量，员工仍可自行轮换新Key。完全禁止使用需另行停用账号或撤销模型授权。撤销使用指针锁与版本校验并记录审计。

2026-12-22已按用户授权在本机业务库执行 `backend/sql/20261222_sync_role_menus.sql` 的菜单及授权语句，并在同一事务记录审计、更新实际变化角色版本和相关用户会话版本。新增部门负责人、超管的员工用量及超管的员工密钥授权，撤销超管访问密钥授权；保留非超管模型目录首页、用户角色关联和操作权限。执行前权限快照保存在仓库外 `.handoffs/menu-permissions-20261222-121358/before.json`。数据库回读已核对，2位用户需重新登录；随后已完成0012迁移、前后端重启及就绪检查，页面业务流程仍待验收。

用量与预算入口沿用现有标签交互。生产反向代理需将 `/v1/*`、本节平台管理接口及0005模型业务接口优先转发9000，其余身份API仍到9001；所有API保留状态码与防缓存头，不能回退为HTML。外部请求不得记录Authorization或正文，生产使用HTTPS。

本次测试范围与结果见下文测试记录；真实厂商生成和浏览器端到端仍未验证。

### 本机执行记录（2026-12-21）

用户已授权后续普通数据库写入直接执行，权限或安全操作仍需确认；本次7表最小授权及后端重启另获明确确认。迁移前核对版本为0005，数据库默认InnoDB、utf8mb4、utf8mb4_0900_ai_ci，7张新表均不存在。

迁移前完整逻辑备份位于 `%LOCALAPPDATA%/blm-ai-platform/backups/20261221-143835-before-0006/blm_ai_platform_before_0006.sql`，新建备份目录仅当前Windows用户及SYSTEM可访问。使用迁移账号完成0006后，回读确认版本为0006，7表均为InnoDB。迁移账号没有GRANT权限；使用本机已有数据库管理员凭据执行已批准的最小授权，没有扩大迁移账号或服务运行账号的权限范围。回读确认6表只有SELECT/INSERT/UPDATE，命令表只有SELECT/INSERT。

三个后端启动后，9000、9001、9002的 `/readyz` 均为HTTP200，mysql/schema/redis均为ok；记录目录为 `%LOCALAPPDATA%/blm-ai-platform/runs/20261221-143946`。没有写入个人Key、预算、费率、额度桶或调用记录，没有收费请求。就绪与结构回读是运行核验，不是业务用例测试；本次未执行测试用例、前端类型检查/构建或浏览器验收，前端未启动。

### 本次测试验证记录（2026-12-21）

用户授权执行测试，并明确批准随机隔离库的临时受限账号创建、最小授权与清理。最终后端 `unittest discover -s tests -q` 共146条通过、0失败、0跳过：底座35、存储18、审批输入及真实MySQL49、个人Key与调用专项44（输入8、内部身份路由4、真实MySQL32）。使用backend虚拟环境Python3.12；`BLM_ACCESS_TEST_MYSQL` 仅在测试进程中注入本机管理员配置，不输出、不写入仓库。

真实MySQL用例从空库执行完整迁移链，按SQL文件给随机临时账号授予业务表最小权限，经真实ASGI路由执行Key唯一性、命令幂等、并发轮换、撤销/过期、授权、四层预占回滚、重复请求、限速、超时保留、费率超预占停用、一次性核对、部门变化、跨账期与续批不清零。员工身份网络边界使用合成账号；专用内部身份路由另验证服务范围和停用状态，账号读取使用受控替身。厂商HTTP仅使用HTTPX MockTransport，不连接真实厂商或业务系统。

异常Token类型场景首次失败：JSON布尔、字符串和浮点数被Pydantic自动转为整数并结算。已将三个Token字段改为严格非负整数；相同场景复验通过，随后完整后端146条通过。该共享格式校验同时适用于管理员调试与模型网关调用；合法整数响应不变，异常格式由既有上游错误流程拒绝，员工账本保留预占待核对。

前端使用现有独立Node24.24.0，执行 `node --test tests/proxy.test.mjs`，29条通过；`node node_modules/typescript/bin/tsc --noEmit` 与 `node node_modules/vite/bin/vite.js build` 均成功。代理用例使用随机端口的模拟上游，覆盖新旧业务路由、个人Key的Authorization及幂等头传递，不等同浏览器交互验收。未安装或升级依赖。

最终回读：本机业务库仍为0006，个人Key、价格、部门/员工预算、额度桶、调用记录均为0；随机测试库与临时账号残留均为0。修复后在原授权范围内重启本地三个后端；就绪检查结果另按本轮回读确认。未调用收费模型，未启动长期前端服务，未提交或推送Git。业务时序图已同步严格Token类型要求。

## 系统管理（20261221_0007）

本机当前版本0007：新增五张系统配置表，扩展auth_role，初始化22菜单、55角色菜单关联、19动作授权、2字典类型及6选项；复用用户、部门、会话和审计。接口与权限边界见 [业务时序图](../业务时序图.md)对应模块。

已完成迁移前逻辑备份并按用户确认执行 `sql/20261221_0007_system_grants.sql`，仅给blmai_auth新增auth_role及五张配置表的SELECT/INSERT/UPDATE，没有新增DELETE/DDL。重启三个后端后，读取readyz确认存储与版本就绪。历史0006章节的启动和测试记录只对应其记录时点。

本轮经授权完成定向回归：`./.venv/Scripts/python.exe -m unittest discover -s tests -p test_system_management.py -q`（21条）、同命令匹配 `test_foundation.py`（35条）与 `test_storage.py`（18条）；合计74条通过，0失败、0跳过。系统用例使用真实随机隔离MySQL库和临时受限账号，涵盖角色分配/停用/权限撤销、旧会话失效、菜单层级与白名单、字典持久化/唯一性/版本冲突、委派字典权限及短密码创建/登录/改密。Redis使用内存替身，未验证真实Redis过期和限速时间行为。

首轮系统夹具复用Cookie导致第二个账号登录撤销首个会话，已修正为独立登录Cookie，重新执行21条通过；没有因此放宽会话替换规则。前端TypeScript检查及Vite构建通过，未执行浏览器端到端或真实厂商调用；本轮没有重跑0006的完整模型调用用例及29条代理用例。

最终只读回读：业务库版本0007、系统配置行数与迁移预期一致，随机隔离库和临时测试账号残留均为0。使用最新代码重启后9000/9001/9002的readyz均为HTTP200，前端5137返回HTTP200；日志目录 `%LOCALAPPDATA%/blm-ai-platform/runs/20261221-153753`。前端类型检查及构建在本轮最后界面修改后重新通过。未提交或推送Git。


## 飞书接入验证记录（0008，2026-12-21）

本机企业和指定首次管理员标识保存在仓库外配置文件，App Secret使用本机加密凭据保存。2026-12-21已备份业务库、升级到0008、执行两张映射表的SELECT/INSERT/UPDATE授权并重启三个后端，readyz均为HTTP200。飞书授权入口返回200，旧密码登录及改密入口返回404。真实应用凭据接口code=0；员工读取接口返回99991672（缺少通讯录接口权限），真实浏览器登录及员工落库尚未验证。

- `PYTHONPATH=tests python -m unittest test_feishu_auth test_model_invocation.KeyPrincipalTests -q`：26项通过、0失败；包含22项飞书协议/建号写入计划与4项内部Key所属员工身份复核
- 飞书用例覆盖浏览器state与PKCE参数、回调一次性消费、错误脱敏、企业及员工匹配、在职状态、默认员工与指定管理员、重复登录不恢复权限、部门变化撤销会话，以及旧写入口不可用；HTTPX与Redis使用受控替身，写入计划未连接MySQL
- `python -m unittest discover -s tests -p test_system_management.py -q`：21项因缺少显式隔离MySQL配置全部跳过，不计入通过数；实际SQL权限、迁移链、事务及行锁尚未验证
- 本任务此前已执行基础35项、存储18项回归，均通过；不替代上项数据库验证
- 前端使用Node24执行 `npm run build`（包含TypeScript检查）及 `node --test --test-concurrency=1 tests/proxy.test.mjs tests/vue-runtime.test.mjs`：构建成功，36项通过、0失败，包含29项代理和7项Chrome隔离浏览器回归
- 两个PowerShell配置/启动脚本通过语法解析，`git diff --check`未发现差异空白错误；仓库未发现真实企业及管理员标识

上述26项后端测试、36项前端测试及前端构建在本机启用后重新执行，全部通过。业务时序图与当前接口说明已同步。未调用收费模型，未安装依赖，未提交或推送Git。当前需开通应用身份的通讯录读取权限（包括contact:contact.base:readonly）、确认数据范围和回调地址并发布生效，再完成真实登录联调；还需补齐离职等组织事件，当前会话及Key对飞书状态变更有同步延迟。


### 保留本地账号登录（2026-12-21）

按最新要求恢复原有账号密码登录，与飞书登录并存；不恢复手工新增员工、部门及密码维护入口，不自动按姓名合并账号，不修改历史密码或回退0008。会话、个人Key身份复核及管理员写入复核兼容本地凭据，权限变化继续递增主账号会话版本。员工列表展示原有账号及已同步飞书员工，角色与数据范围规则不变。

定向后端命令 `PYTHONPATH=tests python -m unittest test_feishu_auth test_model_invocation.KeyPrincipalTests -q` 共30项通过、0失败；包含本地登录、错误密码、停用账号/凭据、同源保护、注销与版本变更撤销会话。前端 `npm run build` 通过，`node --test --test-concurrency=1 tests/proxy.test.mjs tests/vue-runtime.test.mjs` 共37项通过、0失败，涵盖两种登录入口及受保护页面恢复。上述用例使用隔离数据及受控接口，不等同于真实飞书登录验收。

真实本地回读：两个既有账号通过前端代理登录、身份复核与导航读取均返回200，退出返回204；已有本地管理员的lock_admin与dict_writer真实SQL锁定复核成功，事务只读并回滚，未修改业务数据。三个后端已重启加载兼容代码，就绪检查均返回200。


### IP访问与回调配置（2026-12-21）

当前本地入口为 `http://192.168.2.58:5137`，飞书后台及本机配置已同步为该入口下 `/api/v1/auth/feishu/callback`。仅开发环境允许该指定IP的HTTP回调，生产继续要求HTTPS；后端服务与数据库仍走本机回环。通过IP验证页面、就绪代理、本地登录及身份读取均为200，退出204；授权链接回调匹配。后端上述定向命令现为32项通过，前端37项通过，构建成功；跨设备访问及真实飞书登录仍未验收。防火墙范围及后台保存记录见 [飞书本地联调](飞书本地联调.md)。

### 通讯录权限与真实登录核验（2026-12-21）

用户开通权限后，指定管理员员工接口返回code=0，身份及在职状态核验有效。真实浏览器已完成飞书授权与回调，首次建号后进入工作台并展示管理员菜单。该员工仅属根部门，非根部门同步和其他员工登录仍待验证。三个后端已重启，就绪检查均为200。

权限不足错误99991672现映射为固定错误码feishu_permission_denied，登录页提示开通权限并发布，不回显第三方响应；未知错误仍使用固定提示。本地账号密码登录保持可用，工作台同步修正旧的本地身份及密码维护文案。业务时序图已同步异常分支。

定向后端命令 `PYTHONPATH=tests python -m unittest test_feishu_auth test_model_invocation.KeyPrincipalTests -q`：34项通过、0失败。前端 `npm run build`（含类型检查）成功；`node --test --test-concurrency=1 tests/proxy.test.mjs tests/vue-runtime.test.mjs`：38项通过、0失败。自动化用例使用隔离数据及受控接口，未运行MySQL系统管理集成套件，未调用收费模型。

### 手动同步飞书组织（0009，2026-12-21）

新增 `POST /api/v1/auth/feishu/directory/sync`，仅平台管理员且拥有role:assign操作权限可执行。服务端先按应用身份逐页读取通讯录授权范围、授权部门子树及员工，完成校验后重新复核管理员，并在单个事务内同步部门层级、员工及审计。飞书读取总时限120秒，失败不写入半份目录；写入失败整批回滚。分页游标异常、组织循环及必要字段缺失拒绝同步，不将缺失状态默认视为有效。

0009仅增加auth_department.parent_id与auth_feishu_department.parent_open_department_id两个字段，不删除原资料、不新增运行账号授权。组织层级不隐含数据权限。新员工默认为普通员工；配置的首位管理员仅首次创建时按既有规则获得管理员角色。已有角色、模型授权、本地凭据和业务稳定ID保留，不按姓名或邮箱合并账号。当前员工预算及数据范围继续使用首个有效非根部门，多部门不叠加权限。

未激活且未冻结、离职或退出的员工也同步姓名及部门，以员工状态2显示“未激活”，禁止登录、会话访问及模型调用；飞书激活后再次组织同步才置启用1，登录不会直接启用状态2。明确冻结、离职或退出时停用已有飞书账号（状态0）；调岗、停用或重新启用时递增统一会话版本。中台已明确停用的身份绑定不自动恢复。仅本次未返回的员工、部门保留并返回缺失数量，需管理员核对授权范围与真实状态；不按缺失推断离职。成功审计仅保存数量摘要，不保存通讯录原始响应或令牌。

飞书权限沿用0008并增加contact:department.organize:readonly。接口参考：[授权范围](https://open.feishu.cn/document/server-docs/contact-v3/scope/list)、[子部门](https://open.feishu.cn/document/server-docs/contact-v3/department/children)、[部门直属员工](https://open.feishu.cn/document/server-docs/contact-v3/user/find_by_department)。可见范围使用部门或员工授权；用户组授权暂不支持，遇到用户组返回明确错误，不悄悄遗漏。同步为按次读取的快照，尚无定时任务、实时事件和飞书侧一致性快照保证。

验证：后端 `PYTHONPATH=tests python -m unittest test_feishu_directory test_feishu_auth test_model_invocation.KeyPrincipalTests test_storage -q` 62项通过；`python -m unittest test_system_management -q` 使用随机独立MySQL测试库完成0009迁移及31项回归，测试后清理测试库与临时账号，未写入本地业务库。前端构建及类型检查成功，代理与Chrome隔离回归41项通过、0失败。

本机启用：2026-12-21经用户授权，先将业务库逻辑备份保存至 `%LOCALAPPDATA%/blm-ai-platform/backups/20261221-185013-before-0009/before-0009.sql`（仅当前Windows用户和SYSTEM可访问），再执行0009迁移。认证运行账号只读核对迁移版本为20261221_0009、两个层级字段均存在。前端及三个后端已重启，前端首页与三个readyz均返回200。飞书组织架构读取权限已生效；管理员在真实浏览器确认同步成功，读取1个部门、3名员工，首次新增1人、更新0人、停用0人、跳过1人。落库已有2个有效飞书身份映射及1个部门映射，成功审计仅含数量摘要。当前应用可见范围没有多层部门，实际多层树展示、真实离职及调岗尚无现场样本；对应行为已由隔离用例验证。

### 数据库逻辑关联（0010，2026-12-21）

当前模型不声明物理外键，关联ID仍保留。0010依次移除存量14个外键，不删字段、数据、主键、唯一约束或索引，也不修改运行账号权限。保留历史外键自动建立的普通索引名称，故部分普通索引仍以fk_开头；名称不表示存在外键约束。已执行的历史迁移及SQL快照保留原样，新库须执行完整迁移链至0010后使用。

已核对身份建号、飞书登录与组织同步、角色及管理范围分配、厂商凭据维护、模型发布、申请及审批授权链路。运行查询均明确指定关联条件；关联写入已有主记录校验，并在同一事务中先写主记录，再写凭据、角色、审批决定、授权及预算，审计一起提交。未发现必须调整的业务顺序，因此不改动这些处理方法。角色关系替换继续先校验目标及关联对象，再删除旧关系、写新关系；主资料及历史记录继续按已有规则停用或逻辑删除。通过数据库直接写入时，必须自行保证逻辑关联完整性。

验证命令（backend目录，PYTHONPATH=tests，并提供仓库外的本机隔离测试管理配置）：

```powershell
.\.venv\Scripts\python.exe -X utf8 -B -m unittest test_logical_relations test_storage test_model_access test_system_management test_model_invocation test_feishu_auth test_feishu_directory -q
```

185项通过、0失败。新增回归在随机独立MySQL库先升级到0009并写入合成关联样本，再迁移至0010，确认外键从14个变为0、全部索引及业务行原样保留；同时校验五组当前模型均无外键。身份、角色、组织同步、发布审批及调用预算的相关既有回归通过，测试库和临时账号已清理，未向本机业务库写入测试数据，未调用收费模型。工作区及暂存区差异检查通过；本次未涉及前端，不执行前端构建。

部署状态（2026-12-22）：经授权先备份本机业务库，再执行 `scripts/migrate-local.ps1` 升级至0010。迁移前后34张表共192行保持一致，全部150条索引列定义保持一致，物理外键由14个变为0。已重启三个后端和前端，三个后端healthz及readyz均为HTTP200。备份及前后结构快照保存在仓库外 `%LOCALAPPDATA%/blm-ai-platform/backups/20261222-102014-before-0010-qr-login/`。迁移与新代码需配套，单独重启新代码而不迁移将出现版本不匹配。MySQL DDL不能整批事务回滚，失败应核对已执行步骤，不直接重跑整批迁移；恢复外键也需独立核对数据并授权，不自动downgrade。

### 登录页内嵌飞书扫码（2026-12-22）

新增 `POST /api/v1/auth/feishu/qr/start`、`/poll`、`/cancel`。参考[飞书官方CLI设备授权实现](https://github.com/larksuite/cli/blob/main/internal/auth/device_flow.go)，服务端调用 `accounts.feishu.cn/oauth/v1/device_authorization` 发起授权，使用 `/oauth/v3/token` 查询结果。发起请求使用Basic应用认证，令牌查询使用表单应用认证，避免同一请求同时使用两种认证方法；不申请离线访问，也不保存刷新令牌。

设备码仅按浏览器HttpOnly Cookie和随机挑战ID绑定存放Redis，沿用飞书返回有效期；前端仅收到验证链接、验证码和查询间隔，在本地渲染二维码。查询强制同源、有效期、间隔和并发锁；授权等待及slow_down不建立会话，拒绝、过期或已取消的挑战不能登录。成功后原子领取一次性挑战，再复用原飞书登录的企业、在职、部门、角色及会话规则。切换登录方式或离页取消尚未领取的挑战；已经领取后进入身份处理的请求按既有事务完成。原授权码接口及state、PKCE校验保持不变；登录页仅通过下方“飞书扫码登录”打开内嵌二维码，不再提供官方授权页跳转按钮。

本次扫码功能不新增表结构。2026-12-22经授权完成业务库备份、既有0010迁移及前后端重启，新增接口已在本机常驻后端生效，浏览器登录卡片已展示真实二维码。已用当前应用核对真实设备授权发起成功（有效期600秒、间隔5秒）以及未确认时返回authorization_pending；尚未完成手机确认及真实扫码员工会话验收。

隔离验证：在backend目录设置 `PYTHONPATH=tests;src`，运行 `.venv/Scripts/python.exe -X utf8 -B -m unittest test_feishu_qr test_feishu_auth -q`，41项通过、0失败。前端使用Node24执行 `tsc --noEmit`、`vite build` 及 `node --test --test-concurrency=1 tests/proxy.test.mjs tests/vue-runtime.test.mjs`，45项通过、0失败。共86项，覆盖浏览器绑定、一次性领取、取消与兑换竞争、有效期、限速、降频、授权拒绝、租户拒绝、内嵌二维码及原有登录行为；接口和数据库边界均使用隔离合成数据，没有调用收费模型。手机扫码确认并进入中台仍待本次人工验收。

### 未激活员工组织同步（2026-12-22）

复用员工INT状态值2表示飞书未激活，无新增表字段或迁移。初次同步创建稳定员工及身份关联、普通角色（显式指定首位管理员规则不变），后续更新姓名与部门；激活后再次同步复用同一员工ID和角色并启用。冻结、离职、退出优先停用；停用或删除的身份关联仍不自动恢复。状态或部门变化递增会话版本，登录和模型个人Key的主体复核仅允许状态1。原库字段注释可能仍仅列0/1，不因补充枚举值修改已执行的历史迁移。

本次未重启常驻后端，也未对业务库执行真实组织同步；代码生效后需管理员手动同步才能导入此前跳过的员工。隔离验证：backend目录设置`PYTHONPATH=tests;src`及仓库外临时进程环境`BLM_ACCESS_TEST_MYSQL`，执行`.venv/Scripts/python.exe -X utf8 -B -m unittest test_system_management test_feishu_auth test_feishu_qr test_feishu_directory -q`，86项通过、0失败、0跳过；随机测试库及临时受限账号由夹具清理。前端Node24执行`tsc --noEmit`、`vite build`通过，`node --test --test-concurrency=1 tests/vue-runtime.test.mjs`17项通过、0失败。共103项，覆盖未激活建号/资料更新/列表展示/重复同步/激活启用、原角色和ID保留、旧会话及密码和个人Key主体拒绝、激活后登录不能绕过同步、冻结优先及既有飞书协议。首轮前端新增用例因隔离菜单未配置失败，补齐测试夹具后复验通过；未访问真实飞书、业务库或收费模型。


### 员工多部门及下级部门筛选（0011，2026-12-22）

新增共享身份目录表 `auth_user_department`，按租户、员工及部门唯一，不设置物理外键，不包含业务owner。0011只回填现有未删除员工的有效主部门，不改员工资料；全部飞书部门关系由再次组织同步补齐。全量同步与飞书登录在原有身份事务内维护全部部门关系，缺失员工保留原关系。未激活的独立授权员工也读取部门资料。

`GET /api/v1/users` 增加 `department_ids`（字符串ID数组），原 `department_id` 保留为主部门。部门筛选包含下级部门，并按全部所属部门匹配；分页和总数按员工去重，仍与原有权限范围取交集。预算、模型授权和部门负责人权限继续使用原有主部门及明确管理范围，不因组织隶属关系扩大权限。前端展示全部所属部门，筛选注明“含下级”。

部署需先备份业务库，执行0011及 `sql/20261222_0011_department_membership_grants.sql`，再重启服务并执行一次真实组织同步。2026-12-22经授权已完成这些部署操作，结果见下方部署验收记录；新代码要求版本20261222_0011，只重启而不迁移会就绪检查失败。迁移及授权须经明确许可，不能将隔离测试作为业务库已生效的证据。


本次最终验证（2026-12-22）：

```powershell
# backend；BLM_ACCESS_TEST_MYSQL使用随机隔离库管理配置，PYTHONPATH=tests;src
.\.venv\Scripts\python.exe -X utf8 -B -m unittest test_system_management test_feishu_auth test_feishu_qr test_feishu_directory test_logical_relations test_department_membership_migration test_storage -q
# frontend；使用本机Node24运行以下入口
node node_modules/typescript/bin/tsc --noEmit
node node_modules/vite/bin/vite.js build
node --test --test-concurrency=1 tests/vue-runtime.test.mjs
```

后端113项、前端17项，共130项通过，0失败，0跳过；类型检查和构建通过。覆盖多部门去重、父部门包含子部门、次要部门移除、未激活员工资料、登录保留全部关系、原有负责人权限不扩大，以及0011从0010迁移的回填和无外键约束。首轮旧登录模拟对象未适配新增查询与批量写入，修正夹具后完整复验通过。0010迁移原有用例固定验证0009到0010，0011由独立增量用例验证。未写业务库、未重启、未执行真实同步或收费模型调用。


0011本机部署验收（2026-12-22 11:09—11:13，Asia/Shanghai）：

- 备份保存于仓库外 `%LOCALAPPDATA%/blm-ai-platform/backups/20261222-110853-before-0011-departments/blm_ai_platform.sql`，134830字节，已记录SHA256；目录仅当前用户及SYSTEM可访问。
- 业务库已升级20261222_0011，回填3条有效主部门关系，物理外键仍为0；已执行0011配套认证服务授权。三个后端及前端已重启，三个readyz均200；当前工作区前端类型检查及构建复验通过。
- 经现有有效本地超级管理员身份复核，复用组织同步事务函数及运行账号完成真实飞书同步：部门3、员工3、新增1、更新2、停用0、跳过0、缺失0，已写数量审计。未修改角色或管理员归属；配置的飞书首次管理员标识不保证当前仍有管理员角色，不能据此越过当前角色校验。
- 使用员工列表同一查询函数核验：Agent开发部3人、IT研发中心（含下级）3人，均为启用2人、未激活1人；未激活账号保留禁止登录与调用规则。没有通过浏览器重新登录进行本轮列表页面验收，浏览器隔离验证见上方记录。
- AI业务中台仍0人。只读核对飞书各部门员工接口返回分别为AI业务中台0、IT研发中心2、Agent开发部3；当前层级为Agent开发部属于IT研发中心，AI业务中台为另一顶层部门。因此不将AI业务中台也应有3人当作验收预期；其缺失员工需在飞书侧核对人员归属和通讯录可见范围，未擅自修改飞书组织关系。

### A检查点本机员工调用验收（2026-12-22）

在0011环境中，通过真实飞书手机扫码登录普通员工、提交申请、平台管理员审批、员工领取个人Key完成正常流程。专用逻辑模型为 `acceptance-a-20261222`，使用 DeepSeek Flash；批准额度1 CNY，授权及Key均截至上海时间2026-12-22 23:59:59。只发送合成文本，无业务数据。

- 员工Key查询 `/v1/models` 返回200，仅列出该获批逻辑模型；非流式 `/v1/chat/completions` 真实调用1次返回200及 `OK`，输入8、输出1、合计9 Token。
- 调用编号 `8622578850026338543` 已结算，原始预占0.100000 CNY，估算成本0.000024 CNY。只读数据库核对该员工仅1条调用记录；公司、主部门、员工、员工模型四层预算各记录相同成本，剩余预占均为0，不将四层相加。
- 重复同一Idempotency-Key返回409 `invocation_already_recorded`，没有新增调用记录；无效Key读取模型返回401 `invalid_virtual_key`。本轮未覆盖预算不足、撤权、停用员工或厂商异常；未核对厂商账单，估算成本不能作为真实扣费凭证。未验收流式、Responses或真实客户端兼容。
- 修复局域网HTTP页面缺少 `crypto.randomUUID` 导致申请命令失败的问题，申请、审批、Key页面共用安全随机UUID兼容函数。修复后上述三条真实页面流程均完成。`frontend` 执行 `node --test tests/request-key.test.mjs`，2通过、0失败，并纳入npm test入口；本轮未重新执行前端构建或全量测试。
- 临时同源调用页面不保存Key，验收后清空输入并删除页面文件。验收模型、预算、授权及用量历史保留；未提交、推送、部署或追加真实模型调用。

### 角色首页菜单调整（2026-12-22）

非平台管理员以模型目录为首页，导航不返回工作台；角色保存要求非管理员保留模型目录、排除工作台，平台管理员保留工作台。前端根地址、品牌及返回入口、固定页签和关闭全部页签同步采用角色首页，正常非首页登录回跳保留。

已按用户授权在本机业务库调整角色1、2、3、5：逻辑移除4条工作台菜单关联，保留已有模型目录及其他菜单、动作权限，递增角色版本及3名关联用户的会话版本，并追加4条 `system:role:home` 审计。角色4的平台管理员菜单未改。数据库回读确认非管理员角色只保留模型目录首页授权，旧会话需重新登录；本次未运行测试用例、未重启服务，后端新增角色保存及导航规则需认证服务加载新代码后生效。

### 2026-12-22 菜单、员工用量与员工密钥回归

本轮已运行后端 `.venv/Scripts/python.exe -X utf8 -B -m unittest test_system_management test_model_invocation test_model_access test_feishu_qr test_feishu_auth -q`（`PYTHONPATH=tests;src`，`BLM_ACCESS_TEST_MYSQL`仅进程注入本机隔离测试管理配置）：180项通过、0失败、0跳过。随机隔离MySQL库及临时受限账号由夹具创建、清理；飞书及模型厂商HTTP使用替身，不写业务库。首轮172项中8项失败，原因是自定义角色夹具仍要求工作台、旧导航断言及员工资料接口替身缺失；按当前需求同步后复验通过，本轮没有新增业务代码修复。

前端使用既有Node运行时执行 `tsc --noEmit`、`vite build`，均成功；`node --test --test-concurrency=1 tests/proxy.test.mjs tests/vue-runtime.test.mjs tests/request-key.test.mjs` 共58项通过、0失败、0跳过。新增浏览器场景覆盖超管仅看授权、审批全部状态、只展开当前菜单、超管密钥旧地址跳转及撤销确认、员工申请成功及业务错误不退出、员工首页及公司/部门用量请求、飞书扫码查看与关闭清除明文；新增代理场景覆盖扫码查看、部门用量及密钥筛选。后端补充当前密钥筛选、资料与最近调用、版本冲突、撤销与旧Key、明文响应防缓存、部门范围、内部服务与管理员双重身份、同员工扫码及会话绑定、一次性证明消费等回归。

本机只读核对：业务库为0012；工作台仅角色4，员工用量仅角色2/4，员工密钥仅角色4，角色4无个人访问密钥授权；三个服务readyz的MySQL、版本、Redis均正常。自动化不代表真实员工手机飞书确认、真实扫码再次查看Key、真实厂商计费和并发生产流量已验收，本轮未做这些真实业务操作。

### 用量与成本趋势（2026-12-22）

员工用量和预算费率页支持近7天、近30天的上海时区每日趋势。管理员与部门负责人分别读取 `/api/v1/admin/model-usage/trend`、`/api/v1/department/model-usage/trend`，参数 `days=7|30`、`currency=CNY|USD`；公司与部门用量明细也支持同名可选筛选参数。聚合覆盖所选范围全部记录，不受分页影响。调用数包含未决记录；成本仅累计已结算或已核对记录，未决预占另列，不混合币种。预算与费率表仍展示当前配置，不生成历史配置趋势。无新增依赖或表结构迁移，部署代码后需重启平台网关加载新接口；认证服务需加载新增 chart 图标白名单，菜单数据脚本同步使用 chart。尚未执行本轮测试验证。

### 飞书员工密码登录与本人改密（2026-12-22）

现有及新建飞书用户均可使用个人资料中的中台账号登录。尚无本地凭据的有效飞书员工初始密码与账号相同，首次正确密码登录或本人改密时初始化Argon2id摘要，无需批量回填或结构迁移。已有、停用或逻辑删除凭据不重置，未激活和离职等身份限制保持。`POST /api/v1/auth/local/password` 要求当前有效会话及 `current_password`、`new_password`，普通员工、飞书管理员与本地超管均通过个人资料弹窗修改本人密码。前端核对确认密码；后端串行复核原密码并更新摘要、凭据及主账号会话版本，审计只记操作。当前会话轮换后保留，其他旧会话失效。上线需认证服务加载新代码；本轮未执行功能测试、未代改任何现有用户密码。

### 模型网关流式 Chat Completions（2026-12-22）

`POST /v1/chat/completions` 新增 `stream:true`，仍要求个人Bearer Key、UUID幂等头、显式 `max_tokens` 和已有模型授权、固定路由、费率及四层预算。鉴权、参数、幂等和预算错误在开始流前以原JSON错误返回；同UUID不会重发上游，也不缓存或重放流内容。未设置 `stream` 时继续返回原非流式JSON，管理员调试入口仍为非流式。

成功响应为 `text/event-stream`，每个 `data:` 事件包含稳定的平台调用ID、逻辑模型和 `choices[].delta`，不透传厂商凭据、实际型号或思考内容。平台始终向上游请求最终用量；客户端传 `stream_options:{"include_usage":true}` 时，结算后增加 `choices:[]` 的最终用量事件，其他事件的 `usage` 为null；省略或false时不输出usage字段。结束原因、最终用量和上游 `[DONE]` 必须齐全，用量符合约束且估算成本未超预占后，才按费率快照结算并发送下游 `[DONE]`。流式费用不能放入已发送的响应头，按 `X-BLM-Attempt-ID` 到原用量接口查询。

上游断流、读写超时、客户端取消、格式错误或结算失败时关闭上游连接，尽力停止生成；不保证厂商停止计费。未知用量保留原预占和受控错误码，有已取得用量时保存统计，供管理员核对；可信成本超预占时沿用停用快照版本费率及审计规则。仅地址校验失败、连接建立失败或连接池超时能够确认没有发出模型请求时，以零费用结算并释放预占；上游返回非200等其他失败保守保留预占。SSE开始后无法改变HTTP状态，失败发送受控 `error` 数据事件并关闭，不发送成功 `[DONE]`；客户端已断开则只记录账本。

厂商调用沿用配置总超时、官方HTTPS白名单、不跟随重定向、不重试、不降级；读取流不长期占用数据库事务，结算和中断记账使用独立短会话，并屏蔽客户端取消对收尾事务的影响。无新增依赖、表结构或前端流式页面。协议参考 [DeepSeek Chat Completions](https://api-docs.deepseek.com/api/create-chat-completion/) 与 [千问流式输出](https://www.alibabacloud.com/help/en/model-studio/stream)。

流式源码初次交付时仅核对差异，后续本机服务加载情况见下方0013记录。本次启用页面保留了另一对话正在修改的测试文件，未执行测试用例或真实厂商调用；流式正常结束、最终用量不同位置、断流、取消、超时、幂等及预算结算场景仍需验收。此前各章节测试数字仅对应其历史版本。


### 员工私有文本 Chat（0013，2026-12-22，本机入口已启用）

超管免申请：认证服务复核的`admin`身份可直接使用所有当前发布、资源有效且具备费率的受支持文本模型，使用当前发布路由，账本`grant_id=0`；仅使用公司共享预算进行预占和结算，保留限流，不校验部门、个人或员工模型预算；公司额度实时读取，所有超管和员工共用同一公司预算桶，不按超管人数复制额度。公司同币种预算缺失、停用或余额不足时仍拒绝调用。普通员工维持有效审批授权及四层预算。共享模型网关调用采用同一规则；Chat超管列表不因缺少部门或个人预算而隐藏模型，发送时重新校验公司预算，不会自动配置预算。历史调用按账本保存的原预算桶结算，不改写既有用量；保留已配置的部门和员工预算，部门预算继续约束普通员工，超管调用不再使用它们。

浏览器会话直连平台网关，接口仍复核当前员工身份、模型授权、固定路由、显式费率和四层自然月预算，不要求个人Key。Chat账本的 `key_id=0`，由运行的 `attempt_id` 关联；外部 `/v1` 请求不写入Chat正文，原Bearer Key校验及非流式返回契约保留。Chat和API共用每员工单个进行中调用及每分钟30次限制、费率快照和结算函数。

| 接口 | 行为 |
| --- | --- |
| `GET /api/v1/chat/models` | 当前获批、预算及费率配置齐备的文本模型与输出上限；发送时重新校验 |
| `GET/POST /api/v1/chat/conversations` | 分页历史/新建空会话，新建不调用模型 |
| `GET/PATCH/DELETE /api/v1/chat/conversations/{id}` | 本人消息历史（before顺序号向前分页）/带version重命名/带version删除 |
| `POST /api/v1/chat/conversations/{id}/runs` | `request_key` UUID、`model`、`content`、`max_tokens`、可选 `regenerate`；相同参数同键返回原运行 |
| `GET /api/v1/chat/runs/{id}` | 运行状态、完整已保存回答、实际型号、账本用量及估算成本 |
| `GET /api/v1/chat/runs/{id}/events` | 只订阅原运行；同源Cookie鉴权，不创建调用 |
| `POST /api/v1/chat/runs/{id}/stop` | 持久化停止请求，跨进程读取；尽力关闭上游，未知费用保留预占 |

提交事务锁定归属会话，一次创建用户消息、助手占位及运行并设置active_run_id；同会话只有一个活动运行。用户幂等键跨本人会话唯一，键与参数摘要匹配才重放。调用后台任务由应用生命周期管理；提交后断开订阅、切换页面不停止生成，显式停止或服务关闭才取消。网关预占及账本关联置于取消屏蔽范围；未决费用按原账本规则处理，不能把停止当作退款。完成回答后使用可信用量结算；失败/中断保存已收文本，不纳入后续上下文。生成过程中约0.3秒保存一次文本，停止及心跳约0.5秒检查一次，均使用短数据库事务。

运行采用created/running/succeeded/failed/cancelled/interrupted文本阶段；当前不实现工具阶段。SSE使用产品事件 `run.started`、`model.selected`、`message.delta`、`usage.updated`、`run.completed`、`run.failed`，以及状态补充 `run.snapshot`，与兼容API事件格式分开。每个事件带完整快照，message.delta另带字符offset/delta，重连以content覆盖展示避免重复拼接；约60秒断开订阅后客户端重新GET以重新鉴权，不重新POST。运行存于MySQL，执行任务在进程内，不使用持久队列、不自动恢复收费调用；关闭服务尽力收尾，硬崩溃后在读取详情/运行/订阅时识别180秒无心跳的运行，标记interrupted并解除会话活动指针，保留账本预占等待核对。持久化故障可能丢失最后未保存的增量，不承诺完整恢复正文。

正文权限仅限 `tenant_id=0 + owner_user_id=当前员工`，管理员、部门负责人、审计员没有额外正文读取入口。重新生成复用最后一条用户消息，新建一次运行和收费调用；旧助手回答保留为历史版本并排除上下文。正常上下文最多最近15轮加当前输入（最多31条有效文本），单条16000字符、总输入32000 UTF-8字节，超出明确拒绝且不自动摘要；输出正文最多64000 UTF-8字节。标题只在本地截取首条输入，不额外调用模型。会话删除必须无活动运行，同事务逻辑删除会话/消息/运行并清空消息正文与标题，调用账本继续保留；备份中的历史副本及自动到期保留策略仍待确定，不宣称自动到期清理。

启用顺序：先备份并在停写窗口由迁移管理员升至 `20261222_0013`，再按实际数据库账号执行 [0013最小授权](sql/20261222_0013_chat_grants.sql)，最后加载平台网关、认证服务与前端新版本。迁移创建三张无物理外键的Chat表，登记菜单105 `/chat` 并授予当前启用角色；若105已被其他路由使用会明确停止，需人工核对。后建自定义角色的菜单仍由管理页面配置。应用预期迁移版本为0013，不迁移会使就绪检查及模型业务返回版本不匹配，不能直接覆盖正在运行的服务。

本机启用记录：2026-12-22已将功能源码同步到主工作区，保留原有五个测试文件修改；停写备份后执行本地迁移脚本和三张Chat表的SELECT/INSERT/UPDATE最小授权，读回版本0013及菜单角色授权，原有索引保持不变。重启三个后端与前端后，三个后端就绪检查均为200；前端类型检查和构建通过，浏览器已核对Chat页面、新建弹窗及标题。备份位于本机受限目录，不随源码提交。

当前只实现文本Chat，不含MCP/Skills选择与执行、自动降级、Responses、附件、长期记忆、共享、分支编辑或模型自动标题。未新增测试代码、未执行测试用例或收费模型调用，未保存示例会话；历史章节的测试记录及本次页面检查不代表完整Chat已验收。

## 逻辑模型删除

`DELETE /api/v1/admin/model-products/{id}?version={version}` 仅平台管理员可用。锁定同租户未删除模型并校验数据版本，版本冲突返回409；同事务将模型停用、标记逻辑删除、记录删除人与时间及 `model:delete` 审计，递增版本。不新增表结构或迁移。

删除后拒绝新申请、批准及新调用，从模型发布、目录和Chat可用模型中移除；编码保留，不可重新发布复用。历史版本、申请、授权、费率、用量及账本保留，申请可继续撤回或拒绝、授权可撤销；已预占调用继续原流程结算。页面不提供恢复操作。本轮未对现有模型执行删除，也未执行测试用例或收费调用。

## 模型发布集成费率与自动冻结预算（2026-12-22）

发布接口可选 `price` 对象，字段为 `currency`、`input_per_million`、`output_per_million`、`max_output_tokens`、`source`；前端发布表单要求填写，与新路由、产品当前版本和审计同事务保存并启用。管理员产品列表增加当前 `price` 快照；员工目录不返回。发布列表支持直接补配/修改当前路由费率，沿用原费率保存接口、版本及审计。旧发布请求无price仍兼容，缺费率不会被当作免费调用。

单次手工预占金额不再参与新调用。共享调用链按有效完整消息（含系统提示词）的JSON UTF-8字节数，加每条64和固定256开销，结合最大输出与输入输出每百万Token费率计算本次冻结，向上取整6位小数。该估算不是严格厂商Token上界；超过冻结或异常用量保留未决，按厂商证据人工核对。正常成功按真实用量估算成本结算；断流与未知费用保持原规则。历史账本、预占及费率快照不迁移；旧reserve_per_call列及兼容入参保留，费率新保存置0且调用不读取该手工值。无需数据库迁移。涉及Chat、个人Key流式/非流式及Key测试快照；未执行收费调用或测试用例。


## 统一预算币种与汇率（0015）

`fn_model_budget_currency` 保留统一记账币种；`GET /api/v1/budget-currency` 自动获取 Frankfurter 的 ECB USD/CNY 参考汇率，移除手工汇率写入接口。固定公开 HTTPS 地址 `https://api.frankfurter.dev/v2/providers/ecb/rate/usd/cny`，无需密钥，只发送币种对，不发送预算或员工信息。参考汇率通常按工作日发布，不是实时交易报价；按需获取并缓存一小时，响应校验币种、有限正数及最近7天日期。刷新失败不沿用失效缓存，60秒后可再次获取；同币种调用继续，跨币种新调用返回503，历史和进行中结算不受外部接口影响。返回值包含汇率日期、获取时间及可用状态。公司、部门、员工和模型授权预算共用一个币种，输入最多2位小数；公司页面同时展示 CNY、USD 两种折算额度，只有记账币种可配置，另一币种不是额外预算。已有数据不直接切换币种、不重估历史。来源文档：https://frankfurter.dev/ 。

新调用按完整输入和输出上限估算厂商原币冻结金额，再用调用发起时获取的汇率快照换算为统一预算币种，原有预算桶行锁、四层约束、幂等和事务提交保持。快照保存原币、折算乘数、USD/CNY汇率、配置版本、公开来源、汇率日期及获取时间；结算/人工核对只读该快照，不读取当前汇率。`reserved_amount/cost_amount/currency` 为预算币种，新增 `source_currency/source_reserved_amount/source_cost_amount` 为厂商原币；人工核对输入使用原币金额。内部金额保留6位、换算后向上取整到百万分之一，避免小额变成零；展示固定2位。

执行0015前停止调用并备份。迁移先检查公司/主体/授权/申请/预算桶/调用的现有币种，混合币种直接拒绝，要求人工迁移方案；单币种沿用原预算、桶和账本金额，仅将旧调用原币字段补齐。旧表汇率列初始化为0并保留兼容，运行时不读取手工汇率，自动获取公开汇率。随后执行 `backend/sql/20261222_0015_budget_currency_grants.sql` 授予平台账号新表SELECT/INSERT/UPDATE，重启三个服务。未知费用保留原预占，断流/失败处理不变。未执行测试用例和收费模型调用；实际迁移及页面核对状态以交付记录为准。

本机0015已获授权执行并核对7条历史调用原金额不变，三个服务存储就绪。自动汇率改动不新增迁移或数据库配置写入；测试用例和收费调用未执行。

自动汇率本机核对（2026-12-22）：前端构建与模块加载检查完成，三个服务均ready；浏览器显示公司CNY 10.00与USD 1.49，公开来源为Frankfurter/ECB，汇率日期2026-12-21，接口返回原始汇率6.7042。页面已移除手工配置入口；本轮未新增数据库迁移、未修改预算金额、未发起收费模型调用，未执行测试用例。

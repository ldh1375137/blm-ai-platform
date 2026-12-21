# BLM AI 中台后端

独立于业务系统的 Python 后端工程，三个 FastAPI 服务共用一份依赖配置和锁文件

## 使用许可

**仅限个人非商业学习和研究，不可商用**，企业内部业务使用也需事先取得书面授权

个人学习用的 Fork 和修改版本须保留版权声明及原许可；第三方依赖仍适用各自的许可

完整条款见根目录 [LICENSE](../LICENSE)，本项目为“源码公开、限制使用”，不采用 OSI 定义的开源许可证

## 当前范围

当前源码已实现基础服务、本地登录与身份管理、模型资源配置、使用申请审批，以及个人Key、非流式文本网关和四层预算用量。本机已完成0006迁移、最小授权及三个后端启动，就绪检查均为200；本次后端146条、前端代理29条用例通过，前端类型检查与构建通过；未执行浏览器端到端或真实厂商付费验证。下文各版本段落保留阶段记录，当前新增能力与边界以末尾0006章节为准。

| 包目录 | 后续职责 | 计划端口 |
| --- | --- | --- |
| `platform_gateway` | 统一入口、模型、审批、虚拟 Key、预算、Chat、Skills | 9000 |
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

## 本地账号登录

本地登录位于 `auth-service`（9001），提供后端接口和离线管理员初始化入口，配套 [前端工作空间](../frontend/README.md)。部门、角色和数据范围见0003阶段；个人Key见0006阶段；飞书、钉钉尚未接入。管理员身份不自动获得员工模型或工具使用授权。

### 启用步骤

下列步骤会修改本地数据库，须明确授权后执行。本次仅提供代码和操作入口，未执行迁移、授权、初始化或服务重启。

1. 核对目标库为 `blm_ai_platform`，默认存储引擎支持事务和外键（InnoDB），库默认字符集为 utf8mb4；账号统一转为小写 ASCII，唯一索引覆盖完整有效账号的 64 字符。表使用数据库默认配置，不在迁移中修改库配置
2. 在 `backend` 执行 `.\scripts\migrate-local.ps1`，增加 `platform_user`、`local_credential` 两表，版本升至 `20261220_0002`，不修改原基线。主账号是平台共享身份，本地凭据是同一身份的登录方式，均由认证服务维护，不按业务 owner 隔离；当前单公司 `tenant_id=0`，ID 使用随机正63位整数，接口按字符串返回
3. 管理员核对 MySQL 中 `blmai_auth` 的实际 Host 后，仅为该运行账号增加两张新表的 SELECT、INSERT、UPDATE 权限；其他服务保持仅查询迁移版本表，不授予迁移或 root 权限。原迁移账号无需注入任何运行服务
4. 在交互式 PowerShell 的 `backend` 下执行 `.\scripts\initialize-admin-local.ps1`，使用现有专用迁移凭据，显式进入本地模式，创建账号 `admin`，显示名称为“本地管理员”，交互输入两次隐藏密码。该模式仅允许本机 `blm_ai_platform` 开发库，按用户要求允许短初始密码；普通员工创建、重置和改密均接受1～128字符，创建表单不预填密码。员工表必须为空，已有账号时拒绝再次初始化；不会自动生成默认密码，也不提供公开初始化接口
5. 按现有启动方式重新启动三个服务并检查各自 `/readyz`；应用预期版本已同步升级，尚未迁移时新版本 `/readyz` 会返回 503。不要直接重跑启动脚本覆盖占用端口的进程

数据库默认配置的只读核对语句：

```sql
SELECT @@default_storage_engine;
SELECT DEFAULT_CHARACTER_SET_NAME, DEFAULT_COLLATION_NAME
FROM information_schema.SCHEMATA WHERE SCHEMA_NAME = 'blm_ai_platform';
```

表结构评审 SQL 见 [本地账号表结构](sql/20261220_0002_local_accounts.sql)，字段、默认值、唯一索引和外键对应当前迁移；仅用于评审，正式建表仍执行 Alembic。主账号保存员工身份及账号状态，本地凭据保存密码摘要、凭据状态和会话版本。Redis保存带TTL的登录会话，不新增MySQL会话表。当前不扩展部门、角色或第三方身份表，后续新增迁移接入。

### 接口契约

| 方法与路径 | 输入 | 行为 |
| --- | --- | --- |
| `POST /api/v1/auth/local/login` | `username`、`password` | 校验账号和本地凭据状态，设置会话 Cookie，返回当前员工 |
| `GET /api/v1/me` | 会话 Cookie | 返回 `id`、`username`、`display_name`、`admin` |
| `POST /api/v1/auth/logout` | 会话 Cookie | 撤销当前会话并清除 Cookie，返回 204；允许重复退出 |
| `POST /api/v1/auth/local/password` | `current_password`、`new_password` | 本人改密，全部旧会话失效并退出当前会话，返回 204 |
| `POST /api/v1/users` | `username`、`password`、`display_name` | 仅当前管理员可创建普通本地账号，返回 201；重复账号返回 409 |

账号为 3～64 字符，首位英文或数字，其余允许英文、数字、下划线、点、横线，大小写统一为小写。创建、重置及修改密码为 1～128 字符，密码按原值处理、不裁剪空格；显示名称去除两端空格，1～100 字符。管理员创建员工后，由员工使用初始密码登录并自行改密；当前支持管理员重置其他员工密码，尚无强制首次改密或自助找回功能。

所有 POST 请求必须携带 `X-Requested-With: XMLHttpRequest`。如果包含 Origin，还必须与服务识别的请求来源完全一致；当前没有跨域 CORS 授权。前端上线时通过同源反向代理转发这些路径到认证服务，并正确配置可信代理、外部 Host 与 HTTPS 协议。当前未在平台网关9000实现认证接口转发，不要把员工 Cookie 当成内部服务令牌。

登录响应正文不返回会话令牌或密码摘要，浏览器通过 Cookie 自动携带登录态。默认有效期8小时，由 `BLM_AUTH_SERVICE_LOGIN_SESSION_TTL_SECONDS` 配置（300～86400秒），不自动续期。Cookie 使用 HttpOnly、SameSite=Strict；本地名称 `blm_session`，生产名称 `__Host-blm_session` 且启用 Secure，生产必须提供 HTTPS。成功响应设置 `Cache-Control: no-store`。

Redis 仅以随机会话令牌的 SHA-256 摘要作为键，保存员工ID和凭据版本。每次认证读取数据库复核账号、凭据状态和版本；Redis不可用时拒绝认证，改密会递增版本，使其他设备的旧会话在下次请求时失效。退出仅撤销当前会话，旧键按原TTL自然清理。

密码使用现有 cryptography 依赖的 Argon2id（独立随机盐、64MiB、3次迭代、4 lanes）存储 PHC 摘要，不新增依赖。哈希在工作线程执行，并限制每进程最多4个并发任务。登录和当前密码校验共享限速：每账号15分钟最多10次、每直连地址1分钟最多60次，含成功请求；每次尝试更新该键的过期时间。持续尝试会延长等待时间；反向代理部署须核对可信代理与客户端地址，避免所有员工共享同一个地址配额。

### 当前验证边界

本机已执行账号迁移及管理员、两条示例成员初始化，并通过前端代理完成管理员登录、当前身份查询和退出的HTTP核验。三个服务的MySQL、Redis和迁移版本均已就绪。此前53条底座测试未在本次修改后重跑；角色权限、第三方登录及浏览器完整交互尚未验收。

## 模型厂商与资源配置（20261220_0004，本机已建表）

当前支持DeepSeek与阿里云百炼千问，GLM适配、前端入口、启动注入及本机GLM凭据已移除。厂商地址、启停、超时、模型登记与单轮输出限制均从数据库读取；不再使用DeepSeek/GLM API Key环境变量，也不从本机厂商凭据文件回退。厂商调试资源不等同已发布的员工逻辑模型，员工申请、预算及正式Chat仍待后续实现。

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

## 员工、部门与角色（20261220_0003，本机已启用）

认证服务管理接口与前端页面已提供，本机已完成 `20261220_0003` 迁移、数据库最小授权和示例初始化，并重启三个后端服务。不要在其他设备数据库仍为旧版本时重启到新代码。此阶段不包含模型使用审批、预算和员工模型调用权限，也不接入飞书或钉钉。

### 身份与数据范围

新增 `auth_department`、`auth_role`、`auth_user_role`、`auth_managed_department`、`auth_audit`，员工表增加 `department_id`。这些表是认证服务拥有的公司共享身份数据，用 `tenant_id=0` 隔离当前单公司，不按业务owner隔离；接口不接受客户端指定租户。部门按平级管理，不隐式授予下级部门范围。

内置五种角色：员工、部门负责人、AI资源管理员、平台管理员、审计员。角色动作在版本化后端策略中定义，角色目录只读，管理员可分配和兼任。员工查询仅本人；部门负责人查询本人及明确管理部门中的员工；平台管理员管理公司账号、部门和角色。资源管理员当前仅有本人资料与部门读取，资源ACL待后续工具模块实现；审计员可读公司身份管理审计元数据。各角色都不自动取得模型使用资格、预算豁免或聊天正文读取权。

迁移会为现有未删除员工回填员工角色，为原 `admin=1` 员工增加平台管理员角色，部门默认为未分配；不修改既有账号、密码或会话版本。`admin` 响应兼容字段由角色4计算，不再以员工表旧标记作为鉴权来源。新建账号在同一事务内建立员工角色。

停用/启用、调部门、角色/管理范围变更以及管理员重置密码会递增凭据会话版本，旧会话在下次请求时被拒绝；恢复启用不会恢复旧会话。修改姓名不撤销会话。当前管理员不能停用自己或移除自己的平台管理员角色，本人改密仍须验证当前密码。身份管理写操作复核当前数据库身份，并串行校验，避免并发互相撤权时使用旧权限写入。更新请求必须携带列表返回的 `version`，资料变化返回409，需刷新重试。

### 管理接口

| 接口 | 行为 |
| --- | --- |
| `GET /api/v1/users` | 服务端范围过滤后的分页列表；`page`、`page_size`（最多50）、`username_prefix`、`department_id`；不返回摘要 |
| `POST /api/v1/users` | 管理员创建普通员工，初始密码1～128字符，手动输入 |
| `PUT /api/v1/users/{id}` | 管理员修改 `display_name`、`department_id`、`status`、`version` |
| `PUT /api/v1/users/{id}/roles` | 管理员分配 `role_ids`、`managed_department_ids`、`version`；部门负责人至少指定一个有效部门 |
| `POST /api/v1/users/{id}/password` | 管理员提交 `new_password`、`version` 重置其他员工密码，不返回密码 |
| `GET /api/v1/departments` | 本部门及管理范围；平台管理员可读公司全部部门 |
| `POST /api/v1/departments` | 管理员创建部门，名称公司内唯一 |
| `PUT /api/v1/departments/{id}` | 管理员更新 `name`、`status`、`version`；有员工或管理范围引用时拒绝停用 |
| `GET /api/v1/roles` | 已登录员工读取内置角色、当前动作及数据范围说明 |
| `GET /api/v1/identity-audits?page=1` | 平台管理员/审计员分页读取公司身份变更，每页20条 |

浏览器身份及内部会话复核契约增加部门、角色、权限、明确管理部门；员工及部门ID仍以字符串返回，避免前端整数精度丢失。角色编号为1～5，`department_id=0` 表示未分配。写接口沿用Cookie、同源保护和统一错误处理。

身份成功变更与审计在同一本地事务提交，审计记录操作人、对象、请求ID、状态和角色变更，不保存密码、哈希、会话令牌或聊天正文。失败请求仍由公共请求日志记录状态。关联表允许删除当前关系，历史审计不删除。

### 本地启用步骤与边界

获得明确数据库写入授权后，在本机 `blm_ai_platform` 执行：先备份并停止三个已核对归属的后端进程，运行 `scripts/migrate-local.ps1`，由运维账号执行 `sql/20261220_0003_identity_grants.sql`，再运行 `scripts/start-local.ps1`。迁移账号负责DDL和角色回填，认证运行账号仅增加所列五张表的最小权限；平台和MCP服务不增加身份表权限。不得把此授权SQL用于其他环境或其他账号。

角色锁定读取需要额外权限；认证账号仅额外获得 `auth_role.name` 列的UPDATE，不允许更新角色ID，API仍不提供角色目录编辑。依据：[MySQL锁定读取权限](https://dev.mysql.com/doc/refman/8.4/en/innodb-locking-reads.html)。初次示例初始化因该权限遗漏回滚，补齐后在单个事务中完成初始化，未重复插入数据。

本机示例包含平台管理部、运营部、技术部三个示例部门。现有 `admin` 保留平台管理员角色；`local_member01` 为运营部负责人，明确管理运营部；`local_member02` 为技术部资源管理员。新增 `local_demo_operator`（运营员工）、`local_demo_auditor`（技术部身份审计员），新增密码随机生成并加密保存于仓库外本机凭据目录，不写入源码或文档。共5个账号、5种角色、9条用户角色关系、1条管理范围、13条身份审计。原有三个账号的密码摘要已与迁移前备份核对保持一致。

迁移前备份位于本机 `%LOCALAPPDATA%/blm-ai-platform/backups/20261220-224556/blm_ai_platform_before_0003.sql`，备份目录仅当前用户与SYSTEM可访问。迁移后已核对三个服务readyz均为200，前端代理下管理员登录、员工/部门/角色/身份审计读取及DeepSeek目录均正常；这些是启动与数据回读核对，不替代权限回归测试。

MySQL DDL不能整体事务回滚；迁移中途失败必须按实际对象状态恢复，不自动重跑或降级。本版本禁止自动downgrade，避免抹去身份授权和审计历史。仍需授权验证本人/部门/公司列表边界、越权拒绝、停用及重新启用、角色撤销、密码重置、旧会话失效、并发更新冲突。当前未运行测试用例、编译或前端构建，尚未完成浏览器完整交互验收。

## 下一步

模型发布与审批见0005，个人Key与非流式员工API见0006；后续继续流式、Responses、Chat、工具链及第三方登录，按阶段验证。

## 使用申请与审批（20261221_0005）

0005阶段提供“发布逻辑模型 → 员工申请 → 平台管理员单级审批 → 查看授权 / 撤权”。部署限定一个主型号，无自动降级。个人Key、员工API与预占结算见0006；仍不向员工开放管理员调试接口。授权列表的 `invocation_available` 仅表示授权状态有效，不检查Key、费率、部门/员工预算或可用余额，不能据此承诺某次调用成功；员工以个人Key查询 `/v1/models`，实际提交时再次检查预算并预占。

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

## 个人Key与员工文本网关（20261221_0006）

本节描述本次新增源码。本机已于2026-12-21完成0006迁移、最小授权及三个后端启动；后端146条、前端代理29条用例通过，前端类型检查与构建通过，未发起收费模型调用。前端本次未持久启动或做浏览器验收。0005及更早章节中的运行与测试记录是历史状态。

### 表结构与启用

| 表 | 用途 |
| --- | --- |
| `fd_virtual_key_account` | 稳定员工ID对应的唯一当前Key指针和锁版本 |
| `fd_virtual_key` | 公开标识、SHA256摘要、状态及到期时间，不存明文 |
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
| `POST /v1/chat/completions` | 个人Bearer Key，非流式纯文本子集 |
| `POST /v1/responses` | 验证Key后明确返回501，未实现Responses |

个人Key随机秘密为32字节，使用独立公开标识定位，再比对完整Key摘要。每人只有一个当前Key；有效期由本人显式填写且最长366天。领取/轮换以员工行锁、版本与持久化UUID命令保证唯一性。成功响应仅显示一次明文；同命令重试只返回已处理状态，无法重放明文，丢失后须明确发起新轮换。管理接口绝不返回摘要或明文。Key仅有模型调用权限；不能代替浏览器管理会话、厂商Key或服务令牌。

调用每次检查Key及当前员工有效状态，随后锁定复核Key与固定授权。撤销、轮换及授权变更阻止后续请求，不承诺取消已经发送给厂商的请求。改密/退出浏览器与Key撤销分别处理；停用员工将阻止其Key新调用。Key不写浏览器持久存储，不写日志和业务审计。

### 调用、预算与失败处理

调用必须提供 `Authorization: Bearer <个人Key>` 和 `Idempotency-Key: <新UUID>`；body只接受逻辑 `model`、文本 `messages`、显式 `max_tokens`，以及可选 `stream:false`、`n:1`。消息最多32条，单条最多16000字符，总文本最多32000 UTF-8字节；输出不超过8192且受路由费率配置进一步限制。只开放明确关闭思考的资源。工具、图片、流式、额外采样参数和Responses均不支持，不能宣称客户端完整兼容。

依次锁员工Key指针、模型产品及相关配置，再按公司→当前部门→员工→员工模型锁规则和月度桶。每层检查 `已用+预占+本次预占<=当前上限`，同一事务增加四层预占并登记调用，提交后才发送一次厂商请求；提交前任一步失败均回滚、不转发。四层是同一笔成本的约束视图，不能相加为总费用。每员工最多一个进行中请求，每分钟最多30次已登记调用。

同员工同UUID只登记一次，重复返回409且不重发上游；正文不保存，所以不会回放旧回答。中断后应查询用量并核对，不要自动更换UUID重试。每次按不可变授权路由发送，不自动切换模型或厂商。管理员原有调试入口不接入本账本，不能作为员工调用入口。

账期取上海自然月并保存UTC月初；费用与预占绑定原账期和发起时部门。轮换Key、续批授权和重新发布都不会清零稳定员工/模型的用量桶。厂商Token字段只接受非负JSON整数，拒绝布尔值、字符串和浮点数，格式异常时保留预占；可信Token按费率快照估算并向上取六位小数，一次性释放原预占并计入已用；费率使用统一保守输入/输出口径，不区分缓存优惠，不等同真实账单，也没有已证明的严格计费上界。

超时、上游失败、异常用量或结算中断均保留预占，状态为进行中/待核对，不自动退款或重试。若观察到的估算成本超过预占，保存Token并停用仍匹配该快照版本的费率，追加审计，等待核对和调整。管理员须依据厂商记录填写金额与原因；无明确失败码的进行中记录至少等待5分钟才允许核对。核对锁定调用及原桶，只处理一次，可根据证据填零或高于原预占的金额。没有自动账单拉取或后台补偿任务。

前端入口为“个人API Key”“模型用量”“调用预算与费率”；沿用WMS蓝白样式与现有标签交互。生产反向代理需将 `/v1/*`、本节平台管理接口及0005模型业务接口优先转发9000，其余身份API仍到9001；所有API保留状态码与防缓存头，不能回退为HTML。外部请求不得记录Authorization或正文，生产使用HTTPS。

本次测试范围与结果见下文测试记录；真实厂商生成和浏览器端到端仍未验证。

### 本机执行记录（2026-12-21）

用户已授权后续普通数据库写入直接执行，权限或安全操作仍需确认；本次7表最小授权及后端重启另获明确确认。迁移前核对版本为0005，数据库默认InnoDB、utf8mb4、utf8mb4_0900_ai_ci，7张新表均不存在。

迁移前完整逻辑备份位于 `%LOCALAPPDATA%/blm-ai-platform/backups/20261221-143835-before-0006/blm_ai_platform_before_0006.sql`，新建备份目录仅当前Windows用户及SYSTEM可访问。使用迁移账号完成0006后，回读确认版本为0006，7表均为InnoDB。迁移账号没有GRANT权限；使用本机已有数据库管理员凭据执行已批准的最小授权，没有扩大迁移账号或服务运行账号的权限范围。回读确认6表只有SELECT/INSERT/UPDATE，命令表只有SELECT/INSERT。

三个后端启动后，9000、9001、9002的 `/readyz` 均为HTTP200，mysql/schema/redis均为ok；记录目录为 `%LOCALAPPDATA%/blm-ai-platform/runs/20261221-143946`。没有写入个人Key、预算、费率、额度桶或调用记录，没有收费请求。就绪与结构回读是运行核验，不是业务用例测试；本次未执行测试用例、前端类型检查/构建或浏览器验收，前端未启动。

### 本次测试验证记录（2026-12-21）

用户授权执行测试，并明确批准随机隔离库的临时受限账号创建、最小授权与清理。最终后端 `unittest discover -s tests -q` 共146条通过、0失败、0跳过：底座35、存储18、审批输入及真实MySQL49、个人Key与调用专项44（输入8、内部身份路由4、真实MySQL32）。使用backend虚拟环境Python3.12；`BLM_ACCESS_TEST_MYSQL` 仅在测试进程中注入本机管理员配置，不输出、不写入仓库。

真实MySQL用例从空库执行完整迁移链，按SQL文件给随机临时账号授予业务表最小权限，经真实ASGI路由执行Key唯一性、命令幂等、并发轮换、撤销/过期、授权、四层预占回滚、重复请求、限速、超时保留、费率超预占停用、一次性核对、部门变化、跨账期与续批不清零。员工身份网络边界使用合成账号；专用内部身份路由另验证服务范围和停用状态，账号读取使用受控替身。厂商HTTP仅使用HTTPX MockTransport，不连接真实厂商或业务系统。

异常Token类型场景首次失败：JSON布尔、字符串和浮点数被Pydantic自动转为整数并结算。已将三个Token字段改为严格非负整数；相同场景复验通过，随后完整后端146条通过。该共享格式校验同时适用于管理员调试与员工API；合法整数响应不变，异常格式由既有上游错误流程拒绝，员工账本保留预占待核对。

前端使用现有独立Node24.24.0，执行 `node --test tests/proxy.test.mjs`，29条通过；`node node_modules/typescript/bin/tsc --noEmit` 与 `node node_modules/vite/bin/vite.js build` 均成功。代理用例使用随机端口的模拟上游，覆盖新旧业务路由、个人Key的Authorization及幂等头传递，不等同浏览器交互验收。未安装或升级依赖。

最终回读：本机业务库仍为0006，个人Key、价格、部门/员工预算、额度桶、调用记录均为0；随机测试库与临时账号残留均为0。修复后在原授权范围内重启本地三个后端；就绪检查结果另按本轮回读确认。未调用收费模型，未启动长期前端服务，未提交或推送Git。业务时序图已同步严格Token类型要求。

## 系统管理（20261221_0007）

本机当前版本0007：新增五张系统配置表，扩展auth_role，初始化22菜单、55角色菜单关联、19动作授权、2字典类型及6选项；复用用户、部门、会话和审计。数据表、接口与权限边界见 [系统管理设计](../系统管理设计.md)，业务时序见根目录对应模块。

已完成迁移前逻辑备份并按用户确认执行 `sql/20261221_0007_system_grants.sql`，仅给blmai_auth新增auth_role及五张配置表的SELECT/INSERT/UPDATE，没有新增DELETE/DDL。重启三个后端后，读取readyz确认存储与版本就绪。历史0006章节的启动和测试记录只对应其记录时点。

本轮经授权完成定向回归：`./.venv/Scripts/python.exe -m unittest discover -s tests -p test_system_management.py -q`（21条）、同命令匹配 `test_foundation.py`（35条）与 `test_storage.py`（18条）；合计74条通过，0失败、0跳过。系统用例使用真实随机隔离MySQL库和临时受限账号，涵盖角色分配/停用/权限撤销、旧会话失效、菜单层级与白名单、字典持久化/唯一性/版本冲突、委派字典权限及短密码创建/登录/改密。Redis使用内存替身，未验证真实Redis过期和限速时间行为。

首轮系统夹具复用Cookie导致第二个账号登录撤销首个会话，已修正为独立登录Cookie，重新执行21条通过；没有因此放宽会话替换规则。前端TypeScript检查及Vite构建通过，未执行浏览器端到端或真实厂商调用；本轮没有重跑0006的完整模型调用用例及29条代理用例。

最终只读回读：业务库版本0007、系统配置行数与迁移预期一致，随机隔离库和临时测试账号残留均为0。使用最新代码重启后9000/9001/9002的readyz均为HTTP200，前端5137返回HTTP200；日志目录 `%LOCALAPPDATA%/blm-ai-platform/runs/20261221-153753`。前端类型检查及构建在本轮最后界面修改后重新通过。未提交或推送Git。

# BLM AI 中台后端

独立于业务系统的 Python 后端工程，三个 FastAPI 服务共用一份依赖配置和锁文件

## 使用许可

**仅限个人非商业学习和研究，不可商用**，企业内部业务使用也需事先取得书面授权

个人学习用的 Fork 和修改版本须保留版权声明及原许可；第三方依赖仍适用各自的许可

完整条款见根目录 [LICENSE](../LICENSE)，本项目为“源码公开、限制使用”，不采用 OSI 定义的开源许可证

## 当前范围

当前已实现三个独立 FastAPI 应用、公共底座、MySQL / Redis 连接及 Alembic 基线迁移；员工、模型、审批等业务表和业务接口尚未实现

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

三个服务分别提供 `/openapi.json` 和受服务认证保护的 `/internal/v1/service-info`；没有员工登录、模型调用或工具执行路由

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

该诊断调用失败返回受控的 502 / 503，不透传下游响应正文。当前没有员工主体委托契约，服务认证通过也不授予员工模型、数据或工具权限。生产跨主机或不可信网络必须另行配置 TLS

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

本地虚拟环境、缓存、构建产物和 `.env` 文件由 `backend/.gitignore` 排除；当前没有真实环境配置文件

根目录提供 [项目总览与新设备开发指引](../README.md) 和 HTML 技术方案，工程配置和详细开发说明集中在 `backend`

## 下一步

实现本地账号、部门、角色和权限模块；按确认后的业务表逐批新增迁移与账号授权

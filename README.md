# BLM AI Platform

独立于业务系统的企业 AI 中台，使用 Python 3.12 + FastAPI，以三个独立服务逐步建设统一 AI 资源与员工使用入口。中台通过受控接口调用业务系统，不嵌入 WMS 等业务工程。

> 当前正在实现员工模型使用闭环，尚未完成客户端兼容与上线验收。仅限个人非商业学习与研究，不可商用；企业内部业务使用也需事先取得书面授权。完整条款见 [LICENSE](LICENSE)。本项目为源码公开、限制使用，不采用 OSI 定义的开源许可证。

## 当前进度

已实现：

- 三个可独立启动的 FastAPI 服务，以及共享配置、请求追踪、日志和异常处理
- 内部服务 JWT 认证、调用范围校验和 HTTP 客户端
- 每服务独立的 MySQL / Redis 连接池与存储就绪检查
- Alembic 基线迁移、依赖锁文件、配置模板及 Windows 本地启动助手
- 公共底座与存储模块的自动化测试
- 本地账号登录、当前员工查询、退出登录、本人改密、管理员创建普通账号及离线初始化入口
- 管理员DeepSeek/千问接入、数据库厂商与模型配置、加密凭据托管及受身份复核保护的单轮调试入口

历史版本 `20261221_0005` 包括员工、部门、五种角色与管理范围、身份审计、逻辑模型发布、使用申请、单级审批与授权。随后已迁移至0006，完成最小授权并启动三个后端，readyz均返回200；就绪检查不能作为业务测试结论。

0006新增源码：个人 Key 领取、轮换与撤销；员工模型目录和非流式纯文本 API；公司、部门、员工、员工模型四层月度预占与估算成本结算；用量查询、人工核对以及预算/费率配置页面。新增7张表，版本 `20261221_0006`；**本机已完成迁移、最小授权与后端启动；后端146条、前端代理29条用例通过，类型检查及构建通过**。未预置预算、费率、Key 或授权，未调用收费模型。

当前员工 API 只提供 `GET /v1/models` 与非流式文本 `POST /v1/chat/completions` 子集，要求显式 `max_tokens` 及 `Idempotency-Key` UUID。流式、Responses、工具、多模态、自动降级、Chat 会话、MCP、Skills、RAG及飞书/钉钉登录仍待实现，不能宣称已兼容 Codex 或 WorkBuddy。

页面与操作边界见 [前端工程](frontend/README.md)，数据库、启用步骤及调用规则见 [后端说明](backend/README.md#个人key与员工文本网关20261221_0006)。业务逻辑与事务边界同步维护在 [业务时序图](业务时序图.md)。管理员单轮调试独立于员工 API 账本；本次费用为配置费率计算的估算值，不等同厂商账单，也不宣称已证明严格费用上界。

## 系统管理（当前版本0007）

已新增数据库驱动的角色、菜单和字典管理，复用用户、部门与操作审计；五张新表及角色表扩展已落库并完成批准的最小授权。侧栏参考WMS，统一为工作空间、资源管理、系统管理、个人中心，支持多级目录、图标、排序、搜索、折叠和角色菜单。创建、编辑与详情使用弹窗。设计、数据表与接口见 [系统管理设计](系统管理设计.md)。

本轮类型检查和构建通过，后端定向回归74条通过（系统与身份21、基础服务35、存储18），0失败、0跳过；此前146条后端和29条代理记录属于历史验证。尚未进行浏览器端到端验收，不调用收费模型。当前入口 `http://127.0.0.1:5137`。

## 服务划分

| 服务 | 端口 | 规划职责 |
| --- | --- | --- |
| `platform-gateway` | 9000 | 模型、审批、虚拟 Key、预算、模型调用、Chat、Skills |
| `auth-service` | 9001 | 本地与第三方登录、员工、部门、角色及数据权限 |
| `mcp-gateway` | 9002 | MCP 目录、发布、授权、工具执行与审计 |

三个服务同处一个 Python 工程，共用依赖锁定与公共底座，各自持有连接池。当前共用逻辑库 `blm_ai_platform`，后续业务表按服务划分写入职责。

## 仓库结构

```text
blm-ai-platform/
├── README.md                        # 项目总览与新设备开发入口
├── LICENSE                          # 个人学习使用许可
├── 技术方案-blm-ai-platform.html      # 最新技术方案与架构图
├── frontend/                       # Vue 3 + TypeScript + Tailwind 工作空间
└── backend/
    ├── README.md                    # 后端配置、启动与接口说明
    ├── .python-version              # Python 版本约定
    ├── .env.example                 # 无真实凭据的配置模板
    ├── pyproject.toml               # 项目与直接依赖配置
    ├── uv.lock                      # 锁定的依赖版本
    ├── alembic.ini
    ├── alembic/                     # 数据库迁移入口与版本文件
    ├── scripts/                     # Windows 本地启动与迁移助手
    ├── src/blm_ai_platform/
    │   ├── platform_gateway/
    │   ├── auth_service/
    │   ├── mcp_gateway/
    │   ├── shared/                  # 配置、认证、客户端、存储等
    │   └── workers/                 # 维护进程预留目录
    └── tests/
```

完整设计见 [HTML 技术方案](技术方案-blm-ai-platform.html)，实现与配置细节见 [后端开发说明](backend/README.md)。GitHub 可查看 HTML 源码，下载到本地后用浏览器打开查看排版与架构图。

## 在新设备上开发

### 1. 准备环境并拉取代码

准备 Git、Python 3.12、uv、MySQL 8.4，以及 Redis 兼容服务。Windows 本地开发可使用 Memurai Developer；它仅用于开发，存在连续运行期限限制，使用时遵循其许可。

下面以 PowerShell 为例，在希望存放项目的目录执行：

```powershell
git clone https://github.com/ldh1375137/blm-ai-platform.git
cd blm-ai-platform/backend
python -m pip install uv==0.14.0
python -m uv sync --locked --no-python-downloads
```

命令中的 `python` 应指向 Python 3.12。依赖安装在 `backend/.venv`，不要复制旧设备的虚拟环境。

### 2. 准备本机数据库、缓存与配置

Git 中包含迁移和配置模板，**不包含 MySQL 数据、Redis 数据和任何可用凭据**。新设备需要单独完成：

1. 安装并启动本机 MySQL、Redis 兼容服务，默认地址分别为 `127.0.0.1:3306` 和 `127.0.0.1:6379`
2. 创建 `blm_ai_platform` 数据库和专用迁移账号 `blmai_migrate`，迁移权限仅限该库
3. 为迁移命令配置 `BLM_MIGRATION_MYSQL__...` 环境变量，执行下方基线迁移
4. 创建三个运行账号 `blmai_platform`、`blmai_auth`、`blmai_mcp`，授予 `alembic_version` 的 SELECT 及后端说明中各版本按服务划分的最小业务表权限
5. 为每个服务配置自己的 MySQL、Redis 参数；运行服务不使用 root 或迁移账号

字段及服务前缀见 [配置模板](backend/.env.example) 和 [存储与迁移说明](backend/README.md#mysqlredis-与迁移)。密码通过本机安全输入或秘密管理工具配置，不写入 Git。

迁移在 `backend` 目录中执行：

```powershell
.\.venv\Scripts\python.exe -m alembic upgrade head
```

当前源码要求版本 `20261221_0006`，在身份、模型资源与申请审批表之外增加个人 Key、费率、分层预算、月度预占和调用记录。本机已执行0006；新设备未迁移时，新源码就绪检查会返回503。迁移前需备份并核对数据库默认InnoDB、utf8mb4；按后端说明配置各服务最小权限与数据库之外的凭据主密钥。拉取代码不会获得旧设备的账号、服务或数据。

### 3. 选择启动方式

**通用方式：** 按 [后端启动说明](backend/README.md#启动三个服务) 在三个终端分别执行 Uvicorn 命令。配置默认从环境变量读取；使用本地 `.env` 时，需要显式添加 `--env-file .env`。

**Windows 本地助手：** `backend/scripts/start-local.ps1` 与 `migrate-local.ps1` 会从当前 Windows 用户的私有目录读取 DPAPI 加密凭据。新设备不能直接复用旧设备的加密文件，需在新设备重新保存凭据。默认目录：

```text
%USERPROFILE%\.config\blm-ai-platform\local\
├── blmai_platform.credential.xml
├── blmai_auth.credential.xml
├── blmai_mcp.credential.xml
├── blmai_migrate.credential.xml
├── redis.credential.xml
└── mysql-server-public-key.pem
```

在新设备交互式保存凭据的 PowerShell 示例（重复为上述五个账号保存，Redis 用户名通常为 `default`）：

```powershell
$credentialDirectory = Join-Path $env:USERPROFILE '.config\blm-ai-platform\local'
New-Item -ItemType Directory -Path $credentialDirectory -Force | Out-Null
Get-Credential -UserName 'blmai_platform' -Message '输入新设备已创建的数据库账号密码' |
    Export-Clixml -LiteralPath (Join-Path $credentialDirectory 'blmai_platform.credential.xml')
```

账号名与文件名对应关系：`blmai_platform`、`blmai_auth`、`blmai_mcp`、`blmai_migrate` 分别保存为同名 `.credential.xml`；Redis 保存为 `redis.credential.xml`。这些操作只保存凭据，不创建数据库账号。

公钥文件须来自新设备实际使用的 MySQL 实例，通过可信途径取得后保存到上述路径；不要照搬旧设备的公钥。固定认证公钥不等于启用数据库连接 TLS。

凭据准备完成、数据库及账号已创建后，可在 `backend` 执行：

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\migrate-local.ps1
powershell -ExecutionPolicy Bypass -File .\scripts\start-local.ps1
```

助手仅适用于上述 Windows 本机约定，不会自动安装基础设施、创建账号或配置生产环境。

### 4. 检查服务与配置 IDE

| 服务 | API 文档 | 存活检查 | 就绪检查 |
| --- | --- | --- | --- |
| 平台网关 | http://127.0.0.1:9000/docs | http://127.0.0.1:9000/healthz | http://127.0.0.1:9000/readyz |
| 认证服务 | http://127.0.0.1:9001/docs | http://127.0.0.1:9001/healthz | http://127.0.0.1:9001/readyz |
| MCP 网关 | http://127.0.0.1:9002/docs | http://127.0.0.1:9002/healthz | http://127.0.0.1:9002/readyz |

`/healthz` 返回 200 只表示进程存活；`/readyz` 需要 MySQL、Redis 和迁移版本都正常才返回 200，缺少配置时返回 503。

IDEA / PyCharm 打开仓库根目录 `blm-ai-platform`，选择 `backend/.venv/Scripts/python.exe` 作为 Windows Python SDK，将 `backend/src` 标记为 Sources Root、`backend/tests` 标记为测试目录。其他系统选择对应的 `.venv/bin/python`。

如需运行现有隔离测试，在 `backend` 执行：

```powershell
.\.venv\Scripts\python.exe -X utf8 -B -m unittest discover -s tests -v
```

这些测试不替代新设备上的真实 MySQL / Redis 接入验证。

## 版本管理范围

应提交：源码、测试、迁移版本、启动脚本、依赖声明与锁文件、配置模板、README、技术方案和许可。

不提交：虚拟环境、IDE 本机配置、缓存、日志、构建产物、数据库文件、真实 `.env`、密码、Token、厂商 Key、加密凭据和私钥。这些内容应在新设备重新安装或通过安全渠道配置。

后续更新代码使用 `git pull`，依赖变更后重新执行 `uv sync --locked --no-python-downloads`；有新增迁移时，先检查迁移内容再单独执行，应用启动不会自动迁移数据库。

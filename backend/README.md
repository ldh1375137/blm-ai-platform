# BLM AI 中台后端

独立于业务系统的 Python 后端工程，三个 FastAPI 服务共用一份依赖配置和锁文件

## 使用许可

**仅限个人非商业学习和研究，不可商用**，企业内部业务使用也需事先取得书面授权

个人学习用的 Fork 和修改版本须保留版权声明及原许可；第三方依赖仍适用各自的许可

完整条款见根目录 [LICENSE](../LICENSE)，本项目为“源码公开、限制使用”，不采用 OSI 定义的开源许可证

## 当前范围

当前仅完成工程初始化，尚未实现 FastAPI 应用入口、接口、数据库连接或迁移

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
- 当前运行依赖：FastAPI、Uvicorn

数据库、配置、HTTP 客户端和 MCP SDK 在对应功能实施时再加入，避免提前安装尚未使用的组件

`pyproject.toml` 声明直接依赖，`uv.lock` 记录解析后的传递依赖和文件摘要；锁定依赖不等于安装依赖，也不代表运行行为已验证

## 本地环境

在 `backend` 目录下使用 uv；如果终端找不到 uv，可使用 `python -m uv` 替代

仅创建隔离环境，不安装项目依赖：

```powershell
python -m uv venv --python 3.12 --no-python-downloads
```

后续获得依赖安装授权后执行：

```powershell
python -m uv sync --locked --no-python-downloads
```

该命令会将项目及依赖安装到 `backend/.venv`，无需手动激活环境；不会向系统 Python 安装项目依赖

有意调整依赖声明后，重新生成并一并提交锁文件：

```powershell
python -m uv lock --no-python-downloads
```

首次初始化未安装项目依赖、未运行测试、未启动服务、未修改数据库

## 配置与版本管理

真实密码、厂商 Key 和连接凭据不得写入源码、锁文件或说明文档；后续通过本地环境变量和受控配置注入

本地虚拟环境、缓存、构建产物和 `.env` 文件由 `backend/.gitignore` 排除；当前没有真实环境配置文件

根目录保留 HTML 技术方案，工程配置和开发说明集中在 `backend`，不改动原技术方案

## 下一步

实现三个服务的独立应用入口、公共应用工厂和健康检查；存储连接与迁移按后续步骤推进

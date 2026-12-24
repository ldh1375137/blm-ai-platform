# BLM AI Platform

## 项目简介

BLM AI Platform 是一款面向企业的统一 AI 中台，融合大模型、业务系统与知识资产，提供模型服务、智能体编排、工具集成与权限治理能力。

业务查询由模型选择 MCP 工具，通过业务系统 API 获取数据，再由模型整理回答。项目持续开发中，使用许可见 [LICENSE](LICENSE)。

## 技术栈

| 层次 | 技术 |
| --- | --- |
| 前端 | Vue 3、TypeScript、TSX、Vue Router |
| 构建与样式 | Vite、Tailwind CSS、WMS Arco 样式 |
| 后端 | Python 3.12、FastAPI、Uvicorn、Pydantic、HTTPX |
| 数据与迁移 | MySQL、Redis、SQLAlchemy、asyncmy、Alembic |
| 依赖管理 | uv、npm |

## 项目结构

```text
blm-ai-platform/
├── frontend/                     # 管理界面与 Chat
├── backend/
│   ├── src/blm_ai_platform/
│   │   ├── platform_gateway/     # 模型、授权、预算、调用与 Chat
│   │   ├── auth_service/         # 登录、组织、角色与系统管理
│   │   ├── mcp_gateway/          # MCP 服务、工具与业务 API 适配
│   │   └── shared/               # 配置、认证、客户端与存储
│   ├── alembic/                  # 数据库迁移
│   ├── config/                   # 受控业务工具配置
│   ├── scripts/                  # 本地启动与维护
│   └── tests/                    # 后端测试
├── 核心业务时序图分析.md
├── 技术方案-blm-ai-platform.html
└── LICENSE
```

## 核心功能

- **身份与权限**：本地账号、飞书扫码登录、组织同步、角色权限、菜单和字典管理。
- **模型管理**：厂商接入、凭据托管、模型发布、版本与费率配置、使用审批及主备切换。
- **Chat 对话**：多轮会话、流式回答、停止与重新生成、消息时间、用量及调用链路明细。
- **模型网关**：个人 Key 管理，提供兼容 Chat Completions 和 Responses 的 API。
- **MCP 集成**：服务登记、工具发现与发布、授权及审计；Chat 自动调用业务工具，查询仓库、货主、出库进度和 OMS 商品资料。
- **预算与成本**：公司、部门、员工及员工模型四层预算，额度预占、费用估算、用量查询与未决调用核对。

当前业务工具为只读查询，按业务系统权限返回数据；Agent、多 Agent、Skill 和 RAG 尚未接入 Chat 执行链路。

## 核心业务流程

1. **配置模型**：管理员接入厂商及模型资源，配置费率、预算并发布逻辑模型。
2. **授权使用**：员工申请模型使用权限，审批后通过 Chat 使用，或领取个人 Key 调用 API。
3. **查询业务**：管理员绑定业务账号，员工在个人资料中授权；Chat 动态发现 MCP 工具，由模型选择并调用业务 API，再整理结果返回用户。
4. **记录与核对**：模型调用前校验权限并预占预算，结束后记录用量、估算成本与 Chat 调用链路；未知费用保留预占，交由管理员核对。

具体接口、事务和验收边界见相关文档。

## 相关文档

- [总体技术方案](技术方案-blm-ai-platform.html)：架构与总体设计。
- [核心业务时序图分析](核心业务时序图分析.md)：业务流程、权限、事务及异常处理。
- [前端说明](frontend/README.md)：页面、交互与开发说明。
- [后端说明](backend/README.md)：服务启动、配置、接口、迁移及验证记录。

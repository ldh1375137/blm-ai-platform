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

## 整体架构

```mermaid
flowchart TB
    entry["使用入口<br/>中台 Web / Chat · 飞书 / 业务应用 · 外部 AI 客户端"]
    gateway["统一接入网关<br/>身份认证 · 应用鉴权 · 限流 · 协议适配"]
    apps["业务应用<br/>海外仓退件处理 Agent · 出入库履约与异常分析 Agent<br/>企业知识问答"]
    core["AI 中台核心能力<br/>Agent / 工作流引擎 · 模型网关 · MCP 工具网关<br/>人工介入与恢复 · 配置与发布 · 数据分析服务"]
    resources["依赖服务与业务资源<br/>云端 / 内部模型 · 独立 RAG 知识服务 · AMS / WMS / OMS"]
    infra["基础设施<br/>MySQL · Redis · 对象存储 · 全文索引 / 向量索引"]
    governance["统一治理（贯穿所有层）<br/>身份与权限 · 业务安全 · 预算与成本 · 质量与运维"]

    entry --> gateway --> apps --> core --> resources --> infra

    classDef layer fill:#f8fafc,stroke:#cbd5e1,color:#1e293b;
    classDef governance fill:#eff6ff,stroke:#93c5fd,color:#1e293b;
    class entry,gateway,apps,core,resources,infra layer;
    class governance governance;
```

箭头表示层级依赖；统一治理贯穿所有层。RAG 独立建设，实时业务数据通过授权工具获取，业务系统保留最终业务规则。

图中包含后续规划，当前实现范围见核心功能，第二期及后续规划见[第二期技术方案](第二期技术方案.html)。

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
├── 第一期技术方案.html
└── LICENSE
```

## 核心功能

- **身份与权限**：本地账号、飞书扫码登录、组织同步、角色权限、菜单和字典管理。
- **模型管理**：厂商接入、凭据托管、模型发布、版本与费率配置、使用审批及主备切换。
- **Chat 对话**：多轮会话、流式回答、停止与重新生成、消息时间、用量及调用链路明细。
- **模型网关**：个人 Key 管理，提供兼容 Chat Completions 和 Responses 的 API。
- **MCP 集成**：服务登记、工具发现与发布、授权及审计；Chat 自动调用业务工具，查询仓库、货主、出库进度和 OMS 商品资料。
- **Skill管理**：工作空间下统一入口，管理员维护草稿、发布版本、角色授权与审计；员工查看可用Skill并进入Chat，也可在Chat选择技能，沿用模型、业务权限和预算约束。
- **预算与成本**：公司、部门、员工及员工模型四层预算，额度预占、费用估算、用量查询与未决调用核对。

当前业务工具为只读查询，按业务系统权限返回数据；Skill以任务说明和工具范围接入Chat，Agent、多Agent和RAG尚未接入。

## 核心业务流程

1. **配置模型**：管理员接入厂商及模型资源，配置费率、预算并发布逻辑模型。
2. **授权使用**：员工申请模型使用权限，审批后通过 Chat 使用，或领取个人 Key 调用 API。
3. **查询业务**：管理员绑定业务账号，员工在个人资料中授权；Chat 动态发现 MCP 工具，由模型选择并调用业务 API，再整理结果返回用户。
4. **记录与核对**：模型调用前校验权限并预占预算，结束后记录用量、估算成本与 Chat 调用链路；未知费用保留预占，交由管理员核对。

具体接口、事务和验收边界见相关文档。

## 相关文档

- [第一期技术方案](第一期技术方案.html)：架构与总体设计。
- [核心业务时序图分析](核心业务时序图分析.md)：业务流程、权限、事务及异常处理。
- [前端说明](frontend/README.md)：页面、交互与开发说明。
- [后端说明](backend/README.md)：服务启动、配置、接口与维护说明。

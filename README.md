# BLM AI Platform

BLM AI Platform 是面向企业员工和业务应用的 AI 中台。员工通过 Chat 使用模型、技能和已发布的只读 Agent，业务应用通过兼容 API 调用逻辑模型。管理员统一管理身份、资源权限、模型路由、预算和调用记录。

## 项目范围

| 项目 | 与本仓库的关系 |
| --- | --- |
| A · 企业内部 AI 中台 | 本仓库提供管理端、Chat、模型网关、MCP 工具接入、Agent 评测发布与任务执行。智能客服的会话和回答编排也规划在中台侧 |
| B · 海外仓智能运营助手 | 复用中台的只读工具和 Agent 运行能力，重点建设退件智能处理与多 Agent 协同运营分析。入库、出库和库存提供协作所需的查询依据 |
| C · 企业 RAG 智能知识库 | 文档、索引、知识权限和检索由独立项目 `blm-rag` 承担。本仓库提供知识库模式和 HTTP 适配器，不包含独立检索服务 |

三个项目只复用 OMS、WMS、AMS、CCMS 等业务系统已有且获授权的能力，禁止修改或重启业务系统。真实业务调用须单独授权。数据不足时说明可核实的范围，单据状态、操作回执和库存变化以来源系统为准。

## 核心功能

| 模块 | 能力 |
| --- | --- |
| 工作台与 Chat | 默认普通对话，可切换智能模式、Skill、Agent 或知识库。支持历史会话、任务追问、调用链路与用量详情 |
| 身份与授权 | 本地账号和飞书登录、组织同步、角色与菜单管理，按资源授权逻辑模型、MCP 服务、工具、Skill 和 Agent |
| 模型与 API | 配置逻辑模型、主备路由和费率。个人 Key 和应用 Key 可按授权访问模型列表、Chat Completions 和无状态 Responses 兼容接口 |
| MCP 与 Skill | 管理内置业务查询和外部 MCP 服务，支持工具发现、审核发布和调用审计。将任务说明和工具范围保存为可发布的技能版本 |
| Agent | 支持普通执行、自动分工、固定工作流和可视化工作流。管理候选版本、评测报告、发布与回滚，跟踪任务进度、取消、恢复及费用 |
| 预算与成本 | 按公司、部门、员工和员工模型控制额度，支持费用预占、用量结算、未决费用核对及按应用和 Agent 版本汇总 |

## 核心流程

### 服务协作

图中端口为本地开发默认值。业务 MCP 仅查询已授权的业务接口。虚线表示中台已有 HTTP 适配器，独立知识检索服务仍待联调。

```mermaid
%%{init: {"theme":"base","themeVariables":{"lineColor":"#86909C","fontSize":"15px"},"flowchart":{"curve":"basis","nodeSpacing":38,"rankSpacing":48,"padding":16}}}%%
flowchart TB
    UI("Vue 3 管理端与 Chat · 5137") --> Auth("认证服务 · 9001")
    UI --> G("平台网关 · 9000")
    App("业务应用") --> G
    Worker("Agent Worker") --> G
    Worker <--> DB[("MySQL 任务与检查点")]

    G --> Auth
    G --> Provider("模型供应商")
    G --> MCP("MCP 网关 · 9002")
    G -.-> RAG("知识库 blm-rag")
    G --> DB

    MCP --> Biz("业务 MCP 服务 · 9004")
    MCP --> Ext("外部 MCP 服务")
    Biz --> OMS("OMS 订单系统")
    Biz --> WMS("WMS 仓储系统")
    Biz --> AMS("AMS 管理系统")

    classDef core fill:#E8F3FF,stroke:#4080FF,stroke-width:1.5px,color:#165DFF
    classDef service fill:#F7F8FA,stroke:#C9CDD4,color:#1D2129
    classDef planned fill:#F0F7FF,stroke:#4080FF,stroke-dasharray:5 5,color:#165DFF
    class UI,G,MCP,Biz core
    class App,Auth,Worker,DB,Provider,Ext,OMS,WMS,AMS service
    class RAG planned
```

### 开放模型与业务查询

管理员登记模型、配置路由与费率，发布逻辑模型并设置授权和预算。员工在 Chat 选择逻辑模型，输入 `/` 选择 Skill，输入 `@` 选择 Agent。智能模式匹配到 Agent 后，由员工确认执行。

以退件查询为例，管理员绑定员工的业务账号，员工完成本人业务授权。MCP 网关核对工具权限与连接，业务 MCP 服务以授权身份查询并裁剪返回字段。查询到拍照附件引用只能证明存在相应资料，不能单凭引用认定最新指令已完成。

### 发布与执行只读 Agent

维护者在「Agent 配置」保存草稿，在「版本管理」生成候选，在「评测管理」确认费用并发起评测。系统复核匹配的有效报告，维护者确认发布后，员工可从 Chat 或「任务管理」提交任务。

独立 Worker 从 MySQL 认领任务并保存执行进度。重新打开会话只读取历史记录，不重新发起任务。Agent 定义、正式运行和沙箱按环境分别启用，默认关闭。只读发布无需沙箱审批，沙箱演练不会写入业务系统。

### 知识问答

知识库模式按员工权限检索资料，基于返回的证据回答并显示来源，不调用业务工具。服务未接入、访问被拒绝或没有有效证据时停止。结合制度与实时单据的混合问答由规划中的客服 Agent 分别鉴权和编排。

## 技术栈

| 层次 | 技术 |
| --- | --- |
| Web | Vue 3、TypeScript、TSX、Vue Router、Vite、Tailwind CSS |
| 后端服务 | Python 3.12、FastAPI、Uvicorn、Pydantic、HTTPX |
| 数据与存储 | MySQL、Redis、SQLAlchemy、asyncmy、Alembic |
| Agent 执行 | LangGraph、MySQL 检查点，使用 `agent-worker` 可选依赖 |
| 依赖管理 | uv、npm |

## 目录结构

```text
blm-ai-platform/
├── 技术方案.md                     # 架构、业务规则、功能编号与验收依据
├── web/
│   ├── src/                       # 工作台、Chat、管理页面、路由与 API 客户端
│   └── tests/                     # 前端交互、代理与请求标识测试
└── backend/
    ├── src/blm_ai_platform/
    │   ├── auth_service/          # 登录、组织、权限、应用与连接
    │   ├── platform_gateway/      # 模型、预算、Chat、Skill、Agent 与知识检索适配
    │   ├── mcp_gateway/           # 工具目录、授权、调用委派与审计
    │   ├── business_mcp/          # 业务身份复核、只读接口适配与字段裁剪
    │   ├── workers/               # Agent 任务认领、执行与检查点恢复
    │   └── shared/                # 服务认证、配置、通信与存储
    ├── config/                    # 业务工具和 Skill 初始化配置
    ├── alembic/                   # 数据库迁移
    ├── sql/                       # 数据库授权及维护脚本
    ├── scripts/                   # 本地启动与维护
    └── tests/                     # 后端测试
```

## 文档导航

| 需要了解的内容 | 入口 |
| --- | --- |
| 架构与实现 | [总体架构](技术方案.md#总体架构) · [接入与治理](技术方案.md#接入与治理) · [数据模型与事务](技术方案.md#数据模型与事务) |
| 项目分工与交付 | [版本规划](技术方案.md#版本规划) · [开发进度总表](技术方案.md#开发进度总表) · [版本准入与退出](技术方案.md#版本准入与退出) |
| 业务应用 | [海外仓退件处理](技术方案.md#海外仓退件处理) · [出入库履约与异常分析](技术方案.md#出入库履约与异常分析) · [智能客服](技术方案.md#智能客服) |
| 知识检索 | [独立知识检索服务](技术方案.md#独立知识检索服务-blm-rag) |
| 运行与评测 | [版本发布与任务执行](技术方案.md#版本发布与任务执行) · [后台执行与故障恢复](技术方案.md#后台执行与故障恢复) · [验收与成果记录](技术方案.md#验收与成果记录) |
| 开发约定 | [项目协作](AGENTS.md) · [前端规范](web/AGENTS.md) · [执行边界](技术方案.md#执行边界与开发入口) |
| 项目使用许可 | [LICENSE](LICENSE) |

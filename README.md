# BLM AI Platform

BLM AI Platform 是面向企业员工和业务系统的 AI 中台。员工可以在工作台使用 Chat 查询订单、库存和退件，也可以把多步查询交给已发布的只读 Agent。业务应用通过统一的模型 API 接入，管理员集中管理模型、权限、预算和调用记录。

中台负责选择模型、调用工具和整理证据。AMS、WMS、OMS 按员工绑定的业务身份返回可见数据，单据状态和操作结果以来源系统为准。

## 系统架构

```mermaid
%%{init: {"theme":"base","themeVariables":{"background":"#FFFFFF","primaryColor":"#F0F7FF","primaryTextColor":"#1D2129","primaryBorderColor":"#94BFFF","lineColor":"#86909C","fontSize":"15px"},"flowchart":{"curve":"stepBefore","nodeSpacing":40,"rankSpacing":55,"padding":20}}}%%
flowchart TB
    A("　　 Vue 3 前端 　　")
    B("　 平台网关 9000 　")
    C("认证服务 9001")
    D("Agent Worker")
    E("MCP 网关 9002")
    F("大语言模型")
    G("独立知识库服务 blm-rag")
    H("业务 MCP 服务 9004")
    I("外部 MCP 服务")
    J("OMS 订单系统")
    K("WMS 仓储系统")
    L("AMS 管理系统")

    A --> B
    B --> C
    B --> D
    B --> E
    B --> F
    B -.-> G

    E ~~~ X["　　　　　　"]
    E --> H
    E --> I

    H --> J
    H --> K
    H --> L

    classDef core fill:#E8F3FF,stroke:#4080FF,stroke-width:1.5px,color:#165DFF
    classDef normal fill:#F7F8FA,stroke:#C9CDD4,stroke-width:1px,color:#1D2129
    classDef planned fill:#F0F7FF,stroke:#4080FF,stroke-width:1.5px,stroke-dasharray:5 5,color:#165DFF
    classDef hidden fill:transparent,stroke:transparent,color:transparent

    class A,B,E,H core
    class C,D,F,I,J,K,L normal
    class G planned
    class X hidden
```

蓝色实线节点表示中台核心组件，灰色节点表示支撑服务及外部系统，虚线表示规划中的独立知识库服务。图中箭头表示逻辑关系，Agent Worker 通过任务队列和签名内部接口与平台网关协作。

## 核心功能

| 模块 | 当前能力 |
| --- | --- |
| 工作台与 Chat | 默认使用普通对话，可切换智能模式、Skill、Agent 或知识库（需接入检索服务）。支持历史会话、任务追问和费用追踪 |
| 模型管理 | 接入厂商和真实型号，发布逻辑模型，管理版本、主备部署、费率和员工密钥 |
| 模型 API | 支持个人 Key 和应用 Key，提供模型列表、Chat Completions 和无状态 Responses 兼容接口 |
| MCP 管理 | 管理内置业务服务和外部 MCP 服务，支持服务详情与编辑、外部工具发现与审核发布。调用记录追踪工具执行，管理审计追踪配置与授权变更 |
| Skill 管理 | 将业务说明和可用工具范围保存为可发布的技能版本，供 Chat 选用 |
| Agent 管理 | 支持普通 Agent、自动分工、固定工作流与可视化工作流，提供版本对比、评测、发布与回滚，支持任务进度订阅、取消、超时处理、持久化恢复和成本追踪 |
| 身份与授权 | 本地账号与飞书登录、组织同步、角色、菜单、操作资源维护与五类 AI 资源授权、应用及业务连接管理 |
| 预算与成本 | 管理公司、部门、员工和员工模型额度，支持费用预占、用量结算、未决费用核对及按应用和 Agent 版本汇总 |

## 核心流程

### 发布模型并开放使用

管理员在「模型接入」登记厂商和型号，在「逻辑模型」配置部署与费率，发布版本并设置预算。员工获得模型使用权限后，可在 Chat 中选择逻辑模型。程序调用使用个人 Key 或应用 Key，按授权范围访问逻辑模型。

### 从业务问题追到调用记录

新对话默认使用普通对话。输入 `/` 选择 Skill，输入 `@` 选择 Agent。智能模式可以推荐合适的能力，匹配到 Agent 时由用户确认执行。右上角的「历史会话」支持按标题和模式查找记录。

以查询出库进度为例，管理员先绑定员工的业务账号，员工在个人资料中完成业务授权。Chat 根据问题和可用工具选择查询入口，MCP 网关复核身份与权限，再委派独立的业务 MCP 服务查询 OMS、WMS 或 AMS。员工可在回答下通过弹窗查看「调用链路」和「用量详情」，有日志权限的人员可以在「MCP 管理 → 调用记录」按请求 ID 核对工具、耗时和结果状态。

### 发布并执行只读 Agent

维护者在「Agent 配置」保存草稿，在「版本管理」生成候选版本，在「评测管理」维护用例并发起评测。系统匹配有效评测报告，通过发布检查后由维护者在「版本管理」确认发布。用户从「任务管理」或 Chat 发起任务，独立 Worker 执行并保存进度，用户可查看结果和费用。

Agent 定义、沙箱和正式运行默认关闭，按环境启用。正式任务使用固定只读模板。沙箱审批仅用于演练提案和回执，不会向业务系统提交写操作。

### 业务应用规划

以下三个应用分别规划版本与验收。已有的只读工具和任务执行能力可供应用复用，完整业务流程仍需逐项验收。

| 应用 | 业务目标与当前边界 |
| --- | --- |
| 海外仓退件处理 | 已有退件定位、指令状态和拍照附件引用查询。拍照申请、照片内容核验及后续处置仍待接入 |
| 出入库履约与异常分析 | 已有进度查询、状态统计和异常清单。逾期判定、瓶颈分析及跨系统归因仍需确认业务口径 |
| 智能客服 | 规划在中台交付客服 Agent 与 Chat，通过 HTTP 接入独立知识检索项目 `blm-rag`，结合有权访问的知识和只读业务数据回答问题 |

## 技术栈

| 层次 | 技术 |
| --- | --- |
| Web | Vue 3、TypeScript、TSX、Vue Router、Vite、Tailwind CSS、WMS Arco 样式 |
| 后端服务 | Python 3.12、FastAPI、Uvicorn、Pydantic、HTTPX |
| 数据与存储 | MySQL、Redis、SQLAlchemy、asyncmy、Alembic |
| Agent 执行 | LangGraph、MySQL 检查点，按需安装 `agent-worker` 可选依赖 |
| 依赖管理 | uv、npm |

## 目录结构

```text
blm-ai-platform/
├── web/
│   ├── src/                       # 工作台、管理页面、路由与 API 客户端
│   └── tests/                     # 页面交互和代理测试
└── backend/
    ├── src/blm_ai_platform/
    │   ├── auth_service/          # 登录、组织、权限、应用与连接
    │   ├── platform_gateway/      # 模型调用、预算、Chat、Skill 与 Agent
    │   ├── mcp_gateway/           # 工具管理、业务授权与只读 API 适配
    │   ├── workers/               # Agent 任务调度、执行与恢复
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
| 总体架构、设计取舍与应用规划 | [技术方案](技术方案.md) |
| 项目使用许可 | [LICENSE](LICENSE) |

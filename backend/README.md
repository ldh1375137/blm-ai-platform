# BLM AI 中台后端

## Agent 定义与候选版本

`/api/v1/agents` 管理草稿和不可变候选版本，只接收 `readonly-tools-v1` 模板；正式执行、沙箱审批和评测发布使用独立入口与权限，见下节。候选版本固定模型产品当前路由、当前已发布的 Skill 快照、受控配置中的只读业务工具契约、输入输出结构、限额和禁止写入策略；不支持任意代码或外部 MCP 工具。引用不授予运行或业务系统访问资格。

| 接口 | 契约与权限 |
| --- | --- |
| GET /api/v1/agents | `name/status/page/page_size`；`agent:read` 与 Agent `view` 过滤后计数、分页 |
| POST /api/v1/agents | `code/name/description` 和可选 `draft`；`agent:create`，保存草稿并返回字符串 `id`、`lock_version` |
| GET /api/v1/agents/registration-options | `agent:create`，分页返回本人创建的 ID、编码和名称，仅用于恢复登记，不返回配置 |
| POST /api/v1/permissions/resources/agent | 认证服务接收字符串 `agent_id`，复核来源与身份；首次登记给创建者 `view/edit`，不自动给 `run/publish`；登记重放不恢复已回收授权 |
| GET /api/v1/agents/options | `agent:create` 或 `agent:edit`；返回有模型对象资格的模型、具备 Skill 读取能力时的当前发布版本、具备工具调用能力的只读工具 |
| GET /api/v1/agents/{id} | `agent:read` 与 `view`；返回草稿与锁版本 |
| PUT /api/v1/agents/{id}/draft | `lock_version/name/description/draft`；`agent:edit` 与 `edit`，锁版本冲突返回 409 |
| POST /api/v1/agents/{id}/delete | `lock_version`；`agent:edit` 与 `edit`，仅删除草稿或已停用且无未结束任务的 Agent，保留历史记录 |
| POST /api/v1/agents/{id}/versions | `draft_lock_version`；`agent:edit` 与 `edit`；模型、Skill、工具与限额有效后生成候选并递增草稿锁版本，重复提交冲突 |
| GET /api/v1/agents/{id}/versions[/{version_id}] | `agent:read` 与 `view`；分页摘要或完整固化产物，不存在版本修改接口 |
| GET /api/v1/agents/{id}/audits | `agent:read` 与 `view`；默认本人记录，跨人读取另按 `log:metadata:read` 与显式用户日志范围；不推测历史部门归属 |

金额、token、任务总时限、节点时限、审批有效期可在草稿中暂缺，生成候选前必须明确配置。上限默认且最多 8 次模型、20 次工具、2 个并行只读节点，写并发 1；只读模板始终禁止写入。模型引用接受当前环境的显式对象 `invoke` 授权，或本人有效且预算记录完整、对应当前发布路由的已批准订阅；模型下拉与生成候选采用同一资格判定，管理员身份不替代资格。订阅撤销、未生效、到期或路由过期后不能生成新候选，既有不可变候选保留；引用资格不授予真实模型调用能力。正式调用时再次复核当前身份、模型路由、工具契约和任务限额。摘要使用 UTF-8、键排序、紧凑 JSON 和 SHA-256；不可变版本及审计仅向平台账号授予 SELECT/INSERT，应用代码不更新已存内容。候选生成时不携带通过证明；发布使用独立评测记录，门禁策略版本为2；旧用例集需重新保存并考核，旧报告不能用于新发布，现有已发布版本与任务不变。

启用前需按授权完成：备份中台库、核对 InnoDB/utf8mb4 默认配置及菜单 ID 107 和 `/agents` 无冲突，执行 [0029 增量迁移](alembic/versions/20261228_0029_agent_definitions.py)，再执行 [最小授权 SQL](sql/20261228_0029_agent_grants.sql)。迁移的 MySQL DDL 不能整体事务回滚；部分失败先核对结构，禁止直接重跑覆盖。Agent 运行兼容 `20261228_0032` 与 `20261229_0033`；Agent 关闭时旧功能仍兼容 `20261225_0028`，开启后须按顺序完成0029—0032迁移与对应授权，旧Agent结构不视为就绪。启用须协调代码、迁移、授权和重启，不能仅开启开关。

平台与认证服务开关分别为 `BLM_PLATFORM_GATEWAY_AGENT_DEFINITIONS_ENABLED`、`BLM_AUTH_SERVICE_AGENT_DEFINITIONS_ENABLED`，默认均为 false。本机 `start-local.ps1` 读取凭据目录的 `features.config.json` 中布尔字段 `agent_definitions_enabled`，缺省关闭；配置不含凭据。完成验证后显式开启，并在菜单管理启用菜单、配置角色菜单及所需能力；菜单迁移默认停用且不自动分配。现有角色或管理员身份不绕过对象授权。创建与权限登记跨服务分步提交，草稿保存后若权限登记失败，当前页面提供“重试登记”，沿用已创建的草稿 ID。回退时关闭开关和菜单并保留定义、候选及审计，不自动降库或删表。

Skill与Agent分别使用独立一级菜单。已有环境先备份并核对菜单 ID 和路径。尚未拆分目录的旧库先执行 [目录拆分](sql/20261228_skill_agent_menu_groups.sql)，已拆分的库直接执行 [Skill 菜单合并](sql/20261230_skill_menu_merge.sql)。脚本将 901 的角色菜单关系合并到 106，保留 902，不改变操作权限。新环境按当前目录初始化。Agent 的配置、任务和发布入口保持独立。

## Agent 调度持久层

[0030迁移](alembic/versions/20261228_0030_agent_dispatch.py) 新增任务、运行事件和 outbox 三张表。[内部沙箱存储](src/blm_ai_platform/workers/agent_store.py) 将任务、初始事件与调度消息同事务提交；同发起人幂等键不可更换版本或输入。认领使用行锁与 `SKIP LOCKED`，接管递增 fencing token；续租与终态提交核对持有者、令牌、有效期和截止时间，状态与事件同事务提交。outbox 有界认领、超期重投、确认令牌及超限待人工核对状态；投递只负责通知，不替代任务租约。

沙箱worker只认领模式2，正式worker分别认领正式任务模式1和评测模式3；正式模板通过签名内部接口调用模型网关与授权只读MCP，worker不持有厂商凭据或业务Token。worker每轮扫描前和单任务执行后，有界收尾取消或超时的沙箱任务；取消优先于同时到期，分别进入取消或失败终态，与事件同事务提交，并递增fence阻止旧执行者提交。worker停止时暂停收尾，恢复运行后继续扫描，不以租约过期直接判定任务失败。当前代码需先执行 `migrate-local.ps1 -Revision 20261228_0032`；启用旧库前备份，不能只切换开关。M2启用须准备独立worker账号、核对[0030授权](sql/20261228_0030_agent_grants.sql)与[0031授权](sql/20261228_0031_agent_grants.sql)；迁移不等于上线。

### 沙箱任务 API 与页面

平台网关须同时启用 `BLM_PLATFORM_GATEWAY_AGENT_DEFINITIONS_ENABLED` 和 `BLM_PLATFORM_GATEWAY_AGENT_SANDBOX_ENABLED`，沙箱开关默认关闭。本机启动脚本支持在仓库外 `features.config.json` 配置布尔字段 `agent_sandbox_enabled`，缺省关闭，不自动启动worker。当前版本开放前须完成0032迁移、前述0030/0031授权及[沙箱增量授权](sql/20261228_agent_sandbox_grants.sql)。增量授权仅允许平台请求取消、维护修改信息及读取安全的步骤结果，不允许平台读取检查点封套；0032另对审批、核验与调度通知增加所需状态列更新权。此处为启用要求，不代表已执行迁移或开启功能。

所有接口均位于 `/api/v1/agents/{agent_id}/sandbox-runs`，要求当前会话的 `agent:read` 和目标 Agent `view`；仅返回本人、目标Agent、沙箱模式的任务，不因管理员身份扩展数据范围。

| 方法与后缀 | 契约 |
| --- | --- |
| POST 空后缀 | 额外要求 `agent:run` 和对象 `run`；接收字符串 `version_id`、1–64位字母数字下划线/短横线 `request_key`、非空且不超过8000字的 `request`；真实主体和部门由会话绑定，不接受模式或身份参数；返回字符串 `id` 和 `replayed` |
| GET 空后缀 | `page` 与可选数值状态 `status`（1排队/2执行中/3完成/4失败/5取消），每页10条；权限和本人范围先于计数与分页 |
| GET `/{run_id}` | 任务状态、输入、截止时间、已完成步骤及最近100条连续序号事件；不读取原始检查点 |
| POST `/{run_id}/cancel` | 额外要求运行能力和对象 `run`；接收空对象或空请求体，锁任务后持久化取消标记及事件；重复请求和已终态任务不重复追加事件；返回当前快照，取消请求不代表worker已完成收尾 |
| GET `/{run_id}/events` | SSE `run.snapshot` 为可覆盖的完整快照；每轮重新复核主体、对象权限和开关，失败发送 `access.revoked` 并结束；约60秒有界重连，仅GET已有任务，不创建新任务 |

页面入口沿用 `/agents`，开关启用后显示“沙箱任务”，以同一弹窗展示任务列表、候选版本提交、进度、步骤与取消确认；关闭或刷新不重新提交。提交结果未知时保留请求号、版本和输入，重试沿用同一载荷。该入口仅计算输入长度与合成结果，不执行候选指令、模型或工具；正式执行、任务预算和发布使用下述独立接口，不因沙箱提交自动触发。

应用资料维护复用应用资源授权。持有 `app:edit` 与当前环境应用 `edit` 动作的维护人可通过 `POST /api/v1/permissions/applications/{app_id}/profile` 按版本修改名称和调用用途。创建应用可提交可选 `purpose`。多人维护通过权限中心分别审批应用的查看和编辑动作，Key 管理单独授权。

### Agent 默认运行策略

平台网关环境配置 `BLM_PLATFORM_GATEWAY_AGENT_DEFAULT_LIMITS` 接收 AgentLimits JSON。默认空对象，保留已有调用次数上限，金额、token 和时限不虚构业务值。草稿中的模型次数、工具次数、并行数、币种及其他可配置限额留空时，在保存版本时继承平台策略。旧草稿中已有明确值继续作为覆盖值，币种不同不能继承金额。合并后节点时限超过任务总时限时返回 422。现有版本固定原限额。页面展示生效金额与任务时限，高级配置可覆盖。未配置完整时允许存草稿，保存版本返回明确错误。

保存版本由页面顺序保存草稿并固化，草稿成功后更新本地锁版本；固化失败后，当前编辑窗口内若草稿内容未变，只重试固化。内容摘要相同复用已有版本，不增加版本号。后台在定义行锁内查重，保持并发控制。

### 正式任务、审批与评测发布

`GET /api/v1/agents/{id}/runs/cost-summary?version_id=...` 汇总本人指定版本的正式任务。已结算费用和未决预占按币种分开，单个成功任务成本按该版本已结算总成本除以成功任务数，失败或重试的已结算费用仍计入分子。成功数为零时该值为空。

[0032迁移](alembic/versions/20261228_0032_agent_delivery.py)增加执行凭据、动作审批、不可变沙箱回执、评测集及评测执行表，并关联任务追踪与来源会话。执行[0032最小授权](sql/20261228_0032_agent_grants.sql)，保持worker不能读取用户表、厂商凭据和模型执行凭据，平台不能读取原始检查点或修改不可变回执。

| 入口（前缀 `/api/v1/agents/{id}`） | 契约 |
| --- | --- |
| POST/GET `/runs` | 当前发布版本正式任务；提交含 `request_key/request/conversation_id`，真实执行人由会话绑定；查看限本人 |
| GET `/runs/{run_id}`、`/events` | 当前状态、事件、模型/工具步骤元数据、实际用量与保留预占；不返回模型上下文或原始检查点 |
| POST `/runs/{run_id}/cancel`、`/reconcile` | 请求协作取消；结果核验中且费用全部已核对时可关闭未知任务，不自动重发 |
| GET `/runs/metrics` | 本人状态计数、过期租约、预算阻断、步骤数量与平均耗时 |
| POST/GET `/actions`、POST `/actions/{action_id}/decision` | 已完成沙箱任务提案；提案摘要固定版本、发起人与参数；审批须 `agent:approve` 和对象 `approve`，禁止自审；决定请求含 `proposal_hash/decision/request_key/reason` |
| POST `/eval-suites`、GET `/eval-suites/current` | 乐观锁固化非空评测集；至少两类核心场景：正常、权限拒绝；可追加缺参、空结果、业务失败、注入等业务场景，每例须配置回答或错误断言 |
| POST/GET `/evaluations` | 提交含 `request_key/version_id`，同一请求不重复排队；只读模板无需沙箱证据，兼容旧客户端的可选 `approval_action_id`，不参与门禁；逐项真实调用模型与只读工具，计入本人预算 |
| POST `/publish`、`/disable` | 发布与回滚均核对当前产物、评测集、策略、环境、证据有效期和执行人当前资格；发布请求含 `lock_version/version_id/reason`（可选 `evaluation_id` 严格校验；省略时自动选择同版本、用例集、策略和环境下的有效通过报告）；停用不删除历史 |

正式执行还要求 `agent:run`、目标对象 `view/run`、有效模型调用资格及全部预算。模型调用前锁定任务，次数、Token、金额包含已结算与未知预占，与原有多级预算同事务校验，不另记一笔费用。模型与工具调用意图先登记，完成结果保存后可重放；未知结果保留记录并停止盲目重发。当前只读工具串行执行，保持不超过配置的并行上限。模型与工具凭据留在各自网关，服务签名仅接受有效任务租约，由平台反查执行人。

沙箱提案审批是持久数据库状态机：批准后重新复核双方权限，写入独立沙箱回执，再核验任务结果；拒绝、到期、撤权或取消阻断未执行动作。回执丢失先查询已有回执，不重复写入。不接真实退件拍照、维修、重发等业务写接口。评测证明只对应实际配置并执行的用例，合成厂商响应不证明真实业务质量。

本机功能配置增加 `agent_runtime_enabled`（默认false，须同时开启定义）；`start-local.ps1`启动三个后端及独立正式worker并协调签名。正式worker安装锁定可选依赖后运行 `python -m blm_ai_platform.workers.agent_runtime`，支持 `--once`；沙箱worker仍单独启动。线上启用需另行部署与验收，不以代码、迁移或本机验证替代。

### 独立沙箱 worker 与恢复

[worker](src/blm_ai_platform/workers/agent_worker.py) 使用固定两节点图，只计算输入长度与合成结果，不执行候选指令、模型或工具。worker 独立于 Web 服务，通过数据库扫描认领任务，平台后台将outbox通知投递到Redis并确认；数据库扫描兜底，通知不授予执行权。运行时使用可选依赖 `agent-worker`：设置 `UV_PROJECT_ENVIRONMENT` 指向专属虚拟环境后执行 `uv sync --locked --extra agent-worker`，锁定 LangGraph 1.3.6 与 checkpoint 4.4.2；Web服务不必安装该可选依赖。准备专属环境和账号后，以秘密环境变量 `BLM_AGENT_WORKER_MYSQL` 提供与服务相同的 MySQLSettings JSON，使用专属环境的Python启动 `python -m blm_ai_platform.workers.agent_worker --sandbox`；`--once` 只处理一个任务。命令行不接受连接串或密码，不在 Web 启动脚本中自动启动 worker。

[0031迁移](alembic/versions/20261228_0031_agent_checkpoints.py) 保存检查点、待合并状态和已完成沙箱步骤，归属沿任务ID继承；序列化封套v1禁用pickle与任意模块反序列化，不支持子图、动态节点或运行时升级迁移。[saver](src/blm_ai_platform/workers/mysql_checkpoint.py) 每次读写锁定任务并复核持有者、fence、有效期及取消标记。完整检查点与 `checkpoint.saved` 同事务；节点待合并结果、步骤和 `step.completed` 同事务。异步回调到达顺序可不同，推进完整检查点前等待对应节点结果提交，等待时释放任务锁并受节点时限约束。普通写入重放不可变；LangGraph保留的负序号通道按协议更新。

续租失败会取消本地执行，接管者读取最新检查点和待合并结果后以 `None` 恢复，已完成节点不重跑。检查点最终结果已保存、终态未提交时，只补齐任务终态。连续 worker 停止后不再认领新任务；支持信号处理的平台等待当前沙箱任务结束，Windows强制终止依赖租约到期恢复。当前仅支持固定只读沙箱的状态恢复与页面查询，不代表外部副作用恰好执行一次；审批、预算运行拦截、正式任务及outbox通知发布器仍待实施。

## Chat 调用链路

网页 Chat 每轮提交的输出上限取 1,024 Token 和模型授权上限中的较小值，网关按该上限预占并以实际用量结算。

每条回答下方提供“调用链路”，沿用本人运行详情 `GET /api/v1/chat/runs/{run_id}` 及已有SSE快照展示，不重新调用模型、MCP或业务API。按执行顺序记录工具发现、各轮实际模型及备用尝试、MCP服务/业务系统/工具名称、模型触发关系、起止时间、耗时、状态、受控错误码、响应字节数及分页计数摘要。模型步骤关联原计费attempt，不改预算预占或结算规则；多个模型轮次不代表多Agent。

新增 `od_chat_run.execution_trace JSON NULL COMMENT '调用链路明细'`，由0023迁移在0022基础上添加。历史NULL表示未记录完整链路，仅展示已有模型计费记录，不推断历史MCP调用；硬中断遗留的进行中步骤在终态运行中标注为结果未记录，不补造完成时间。仅保存元数据，不保存工具参数、结果正文、凭据或内部推理；读取仍检查本人运行及会话归属，删除会话后不可读取。Chat提供Agent任务入口与会话内任务卡；`GET /api/v1/chat/conversations/{id}/agent-runs`只读本人私有会话中、当前仍具备Agent查看权限的正式任务。卡片显示回答、步骤证据与实际费用，详情复用任务弹窗；刷新不重新创建任务，撤权后停止展示。Agent不自动读取普通Chat消息；两类调用的执行记录保持独立。多 Agent 协同仍属后续规划。智能客服 Agent 和 Chat 由中台后端提供，知识检索拟通过服务间 HTTP 接入独立项目 `blm-rag`，接入边界与验收见[技术方案](../技术方案.md#独立知识检索服务-blm-rag)。

调用链路字段由 [0023 迁移](alembic/versions/20261224_0023_chat_execution_trace.py)引入。运行当前代码时按[迁移说明](#mysqlredis-与迁移)升级至受支持的版本，平台网关通过既有 `od_chat_run` 表权限维护链路。

本机启用记录（2026-12-24）：经用户明确授权，确认无进行中Chat/MCP后停止三个中台后端；完整备份保存至 `%LOCALAPPDATA%/blm-ai-platform/backups/20261224-120617-before-0023/blm_ai_platform.sql`（279917字节，已记录SHA256，目录仅当前Windows用户及SYSTEM可访问）。使用迁移账号执行0022→0023，平台运行账号回读版本、JSON可空字段及中文注释正确；24条历史运行的链路均为NULL，没有补造历史明细。三个中台后端重启后readyz均为200，MySQL/schema/Redis正常。未修改外部业务库，此为迁移与服务就绪核对，未执行测试用例、类型检查、构建、恢复演练、浏览器验收、真实业务查询或收费模型调用。

### Chat 回答反馈

配置 [0033 反馈迁移](alembic/versions/20261229_0033_chat_feedback.py) 和 [平台网关最小授权](sql/20261229_0033_chat_feedback_grants.sql) 后，会话详情返回 `feedback_enabled` 和每条消息的 `feedback_rating`。用户通过 `PUT /api/v1/chat/conversations/{conversation_id}/messages/{message_id}/feedback` 提交 `rating`，1 表示有帮助，2 表示无帮助，0 表示撤回。只允许评价本人已成功完成的助手回答，同一回答保留最新反馈，不重发模型请求。旧库继续使用原 Chat 能力。

## Chat业务API工具与个人授权（2026-12-23，源码实现，未运行验证）

`wms_query_returns` 按完整退件单号调用 WMS 退件管理分页接口。工具需按现有目录导入和权限流程启用，沿用绑定业务账号及货主和仓库权限。返回单号、货主、仓库与状态白名单字段，不读取附件或提交处置。

| 场景 | 工具 | 使用约束 |
|---|---|---|
| 退件定位 | `wms_returns_by_tracking`、`oms_query_returns` | 分别传完整跟踪号、退件单号。多条匹配需核对仓库和货主 |
| 退件拍照 | `wms_return_receipts` | 按退件单号返回当前指令状态和操作时间。`media_refs` 仅保留拍照节点的照片、视频类型及文件 ID，不含签收图、下载地址或文件内容 |
| 创建时间清单 | `wms_return_window`、`wms_inbound_window`、`wms_outbound_window`、`wms_exception_window` | 使用 `warehouse_id`、`owner_id` 数字字符串和业务系统时间 `start_time`、`end_time`（YYYY-MM-DD HH:mm:ss，两端包含）。每页 10 条，页码从 1 开始 |
| 状态分组 | `wms_inbound_status_counts`、`wms_outbound_status_counts` | 同一创建时间范围，不传页码。读取来源系统 `groups` 分组计数，不能用单页记录推算总量 |

已有环境仅增量导入缺少的配置。发布 Agent 前分别核对工具调用能力、连接凭据使用权限、本人绑定和有效业务授权。新增目录项不修改现有 Skill 或 Agent 快照。

入口为个人资料 → 业务系统授权。管理员绑定 AMS 账号后，员工输入密码登录。前端默认关闭自动续期。开启时需明确同意托管密码，未开启时密码仅用于本次登录。Token 加密存入 Redis，正数有效期使用 AMS 返回的秒数，永久标志 `-1` 按 8 小时处理。AMS 会话被提前拒绝时需重新授权。

- 升级前备份，执行 `alembic upgrade 20261230_0040`，按 [最小授权 SQL](sql/20261230_0040_business_credential_grants.sql) 为 MCP 账号配置凭据表读写和员工状态列查询。迁移不导入历史密码。
- 本地新环境先运行 `pwsh -File backend/scripts/configure-business-authorization-local.ps1` 生成 Token 密钥，再加 `-PasswordKey` 单独生成密码密钥。已有密钥不可覆盖。重启中台后端使配置生效。其他部署仅向 MCP 网关注入独立的 `BLM_MCP_GATEWAY_BUSINESS_TOKEN_MASTER_KEY` 和 `BLM_MCP_GATEWAY_BUSINESS_PASSWORD_MASTER_KEY`，后者缺失时不可开启自动续期。
- 授权接口以 `/api/v1/mcp/business/authorization` 为前缀。`POST /login` 接收密码和可选布尔值 `auto_renew`，默认 false。`GET` 状态中的 `renewal` 返回开启状态、最近续期时间及脱敏原因。`POST /disable-renewal` 删除托管密码并保留现有会话，`POST /revoke` 另删除中台 Token，不退出业务网页。
- 后台重新登录可能影响同账号其他会话。启用前应在专用账号验证实际设备限制、并发上限和验证码策略。续期失败处理见[业务时序图](../核心业务时序图分析.md)。

业务查询链路：Chat自然语言 → 模型选择工具 → MCP适配器携带本人授权Token调用业务测试API → 查询结果回填模型 → 模型组织回答。业务账号绑定和核对继续允许只读查库，其他业务数据不在中台直查数据库；旧 `/business/resources` 目录入口返回410。工具目录、参数模板及返回字段白名单在 0035 生效后从中台数据库读取。

| 配置工具 | 远端测试API | 查询范围 |
| --- | --- | --- |
| `list_warehouses`（查询仓库） | AMS域名 `/wms/warehouse/queryPageList`，GET | 按业务系统权限查询仓库，每次一页20条，默认第1页 |
| `list_owners`（查询货主） | AMS域名 `/wms/owner/queryPageList`，GET | 按业务系统权限查询货主，每次一页20条，默认第1页 |
| `outbound_progress` | WMS域名 `/wms/ob-orderM/queryPageList`，POST | `orderNos`数组精确匹配完整WMS单号，分页参数放query |

三个配置均使用AMS系统上下文，最终数据权限由业务接口执行。出库状态名称经同一远端的业务字典API读取，不在中台写死状态映射；仅返回配置允许的账号目录或订单状态/时间字段，不把业务完整响应中的联系方式、费用等无关字段交给模型。不推测进度百分比、完成时效、轨迹或明细数量。

MCP列表展示（2026-12-23）：MCP服务列表将受控业务配置作为“业务系统查询”内置服务展示，MCP工具列表展示同一配置中的查询仓库、查询货主及已有查询出库进度，支持按中文名称或工具编码搜索。内置标记仅表示配置来源，不代表已授权或真实接口健康；服务行提供个人业务授权入口，工具行提供契约详情、业务授权及Chat入口，不适用公共远端工具的启停、发现、发布或手动调用。后端不创建数据库登记记录，真实查询仍经过本人授权及业务API权限校验；既有公共远端工具保留原ACL与管理流程。

已登记 MCP 服务可通过 `GET /api/v1/mcp/servers/{id}/delete-preview` 获取待删除工具版本清单和校验摘要，再用 `POST /api/v1/mcp/servers/{id}/delete` 提交 `{version,tools_digest}`。服务与清单内的全部工具版本在同一事务中逻辑删除；清单有变动须重新确认。`POST /api/v1/mcp/tools/{id}/delete` 提交 `{version}` 单独删除一个版本。历史调用和审计保留。

内置 AMS、WMS、OMS 工具由数据库表 `fd_mcp_builtin_tool_config` 维护。完成 [0035 迁移](alembic/versions/20261230_0035_mcp_builtin_tool_config.py)和 [最小授权](sql/20261230_0035_mcp_builtin_tool_config_grants.sql) 后，由数据库管理员使用 `INSERT` 或 `UPDATE` 维护配置。运行账号仅可读取。迁移默认导入 [现有 22 份契约](config/business-tools.test.json)，环境此前使用自定义工具文件时，迁移须通过 Alembic 的 `-x business_tools_file=绝对路径` 指向同一文件。本机也可用 `migrate-local.ps1 -Revision 20261230_0035 -BusinessToolsFile 绝对路径`。0035 后，运行时不再使用文件覆盖数据库。

- `name` 是稳定的工具编码，权限使用 `tool:<name>:call`，Skill 和 Agent 也按编码引用。新增工具后按现有权限流程授权。
- `business_system` 选择现有的 AMS、WMS 或 OMS 服务。 `definition` 使用种子文件中的契约字段，去掉由表列提供的 `name` 和 `business_system`。保留请求方式、固定路径、参数模板和返回字段白名单；其中不得保存凭据。最多启用 64 个工具。
- `enabled` 取 0 或 1，`sort_order` 越小越靠前。页面可逻辑删除服务或工具，迁移和数据库配置变更均不清除原有删除状态。重新启用配置前须核对对应服务与工具的删除状态。
- 配置提交后下次读取生效，仍执行站点白名单、本人 Token、账号核验和工具权限。修改契约后，已固定旧契约的 Agent 需重新生成候选并发布。外接 MCP 服务继续使用远端发现及审核发布流程。

货主和仓库是同一业务MCP服务中的两个独立工具，不需要登记为两个远端服务。首次查询参数为 `{}` 或 `{"page":1}`；返回 `total`、`current`、`size`、`rows`、`returned`、`has_more` 和 `next_page`。分页计数兼容业务Long整数或十进制整数字符串，校验返回页码及每页数量与请求一致。没有额外的启用状态筛选，“所有”指业务接口允许查看的列表范围，每次只读取一页；Chat展示页码、总数及是否有下一页，不自动遍历。用户要求“下一页”时，依据上次同类查询页码再次调用相同工具，例如 `{"page":2}`，每次重新向业务系统查询；最后一页的 `next_page` 为null。页码或查询对象不明确时先询问。此链路使用个人业务授权，与公共工具目录的远端服务登记和发布相互独立，未新增数据库登记记录。

出站地址仅允许 `https://ams-test.uparcel.cn`、`https://wms-test.uparcel.cn`、`https://oms-test.uparcel.cn` 的受控业务路径；模型不能指定身份、主机、路径、请求头或SQL，禁止重定向、重试和传递中台浏览器Cookie。当前三个工具只需AMS和WMS域名，未调用本地业务服务。

内部MCP为 `POST /internal/v1/mcp/business/mcp`，支持initialize、initialized、tools/list、tools/call；平台同源代理为 `POST /api/v1/mcp/business/mcp`。Chat通过服务认证及原登录会话动态发现工具，最多三个工具轮次加一个禁止工具的总结轮次，每轮最多三个调用。每个模型轮次独立鉴权、预算预占和结算，工具定义与结果纳入输入估算；已有文本或工具片段后不切换备用。工具调用记录的字段及可见范围见[调用记录与管理审计](#mcp-调用记录与管理审计)。配置API适配与既有公共远端MCP的发现、发布、ACL路径相互独立。

个人授权接口：`GET /api/v1/mcp/business/authorization`；POST同路径下的 `/login`、`/revoke`。登录请求为 `{password}`，旧 `/code` 接口已移除；业务身份只能取当前中台用户绑定，接口不接受客户端指定目标用户、Token期限或发送地址，任何响应均不返回Token。

验证边界：只核对源码及差异，未执行测试、类型检查、编译、构建、真实密码登录、业务查询或收费模型调用。业务源码存在上述接口，不代表测试环境已经部署同版本；真实接口、Token跨站可用性、权限、费用/停止/主备和浏览器交互仍待授权验收。下文v3纯文本提示词属于历史配置，本轮未修改已发布模型或数据库提示词。流程见[个人业务系统授权流程](../核心业务时序图分析.md#9-个人业务系统授权)。

## 简洁注释（0021）

表注释使用简短业务名称，字段注释保留含义、必要单位和状态值。例如 `sys_dict_type` 为“字典类型表”，`sys_dict_item` 为“字典数据表”；流程、权限和兼容说明放在代码及业务文档中。

[0021迁移](alembic/versions/20261223_0021_concise_comments.py)精简43张业务表的表注释及265处字段注释，保留完整列定义，只替换COMMENT。当前服务要求迁移头 `20261223_0021`；0020的运行账号授权继续适用，无需新增权限。2026-12-23本机已备份、停服执行并回读核对：44张表行数、注释以外的完整表结构及表级/列级授权均保持一致，模型注释与数据库一致。备份位于 `%LOCALAPPDATA%/blm-ai-platform/backups/20261223-182350-before-0021/`。未执行测试用例及恢复演练。

## 数据表命名与0020迁移

当前及后续新增业务表统一使用四类前缀：`sys_` 系统管理及全部日志审计；`fd_` 基础配置与授权关系；`fn_` 预算、价格、用量与成本；`od_` 申请审批、会话及执行记录。`alembic_version` 保留框架名称，外部AMS/WMS表名不变。规则同时维护在根目录 [AGENTS.md](../AGENTS.md)。

[0020迁移](alembic/versions/20261223_0020_table_prefixes.py)列出20张表的新旧映射，使用单条MySQL `RENAME TABLE`，不调整字段、索引、约束名称或业务流程。历史迁移及历史维护SQL保留当时的表名，不应在当前结构上直接重跑。

已有环境升级顺序：停止三个后端并确认无进行中的执行；备份数据库、表结构及账号表级/列级授权；执行迁移；由管理员执行 [新表授权](sql/20261223_0020_table_prefix_grants.sql)；核对行数、结构及权限后，按升级前权限快照撤销旧表名授权（先列级、后表级）；最后重启并检查三个 `/readyz`。MySQL改名不会自动迁移表级授权，授权完成前保持停服。需要回退时同样停服，将代码、迁移版本和授权一并回退，不能只改回表名。

新环境先预建运行账号并完成全部迁移，再执行 [当前服务最小授权](sql/20261223_0020_current_service_grants.sql)，不再按顺序执行使用旧表名的历史授权文件。本文件仅授予现有三个服务需要的表级和列级权限，不创建账号或设置密码。

2026-12-23已获授权在本机执行：数据库完整备份位于 `%LOCALAPPDATA%/blm-ai-platform/backups/20261223-181454-before-0020/`，迁移0019→0020，20张表改名；全部44张表（含框架版本表）的行数和表结构除表名外保持一致，运行账号原表级及列级权限已迁移，旧表名授权已清理。三个后端重启后 `/readyz` 均为200，MySQL/schema/Redis均正常。未修改外部业务库，未执行测试用例或恢复演练；上述为迁移及运行就绪核对，不代表完整业务验收。

## 统一业务授权与 OMS 货主选择

管理员只绑定 AMS 员工账号。员工在个人资料中授权一次，AMS、WMS 复用员工会话，OMS 按查询申请货主代登录。历史迁移 0039 的 `oms_identities` 字段保留，不参与身份选择。无需输入客户密码。

- `GET /api/v1/mcp/business/authorization` 返回授权期限、仓库和货主范围、直接关联的货主 ID、默认选择和代登录权限提示。`resources.owner_options` 提供 `id`、`name` 和 `uid`，以 AMS 的货主名称和 `owner_no` 展示，保存时仍使用内部 `owner_id`。资源数为空表示全部。可见范围可能包含数据角色授权，不能据此推断可代登录。
- `POST /api/v1/mcp/business/authorization/select` 接收字符串 `owner_id`，传 null 清除选择。默认选择按员工、绑定版本和当前登录凭据隔离，随有效的旧会话续期迁移。查询时仍由 AMS 检查权限。登录与解除授权不再接收 OMS 账号参数。
- 调用记录详情展示员工业务账号 ID 和本次 OMS 货主 ID。代登录会产生 AMS 操作记录。匹配顺序及异常处理见[业务时序图](../核心业务时序图分析.md)。

### AMS业务账号绑定与继承权限（0019）

入口为“用户管理 → 业务账号”，仅中台超管可核对并绑定有效中台用户，包括超管本人。用户管理列表为超管显示“绑定业务账号”列，当前页通过一个批量接口读取账号、未绑定或不可用状态，读取失败不伪装成未绑定。绑定或解绑成功后重新加载列表。管理员按业务账号或昵称前缀查找有效AMS用户，预览权限后确认身份及授权关系再保存；不按姓名自动匹配，不读取或保存业务账号密码。解除绑定也需明确确认。中台按单公司使用，仅绑定一个AMS业务用户ID，不展示租户或系统选择，不复制业务系统已有的用户与系统关联管理。业务SQL保留现有租户字段作为内部隔离条件，从AMS配置确定业务范围，不能因页面简化而扩大到测试库其他公司的账号。

中台超管不再默认获得全部业务数据。所有用户未绑定即拒绝目录查询；绑定业务管理员时，仅在绑定业务租户内使用业务管理员范围，不跨租户。已有0018手工货主、仓库授权不自动推断业务账号，也不再作为访问依据。绑定写入同一张共享配置表 `fd_mcp_business_scope`，0019已有业务用户ID、业务租户和系统字段；后两者兼容保留，新的保存由服务器确定并固定AMS，客户端只提交业务用户ID；原JSON列保留兼容，保存新绑定时清空，权限不落快照。写入包含版本冲突检查，并在同一事务记录操作者、原/新业务身份、来源摘要与身份核对确认。

当前权限解析固定采用AMS的货主和仓库维度，历史绑定按同一业务用户ID继续识别，历史系统字段不再参与权限选择：用户有效状态、业务租户、业务管理角色、用户可见货主/仓库、直接数据角色、岗位数据角色、当前系统角色、启用数据资源及角色资源授权。数据资源定义为全局配置，角色按用户租户限定；业务管理员仍不跨租户。可见仓库沿用业务查询的未删除且启用条件，可见货主沿用WMS小于10000000的范围；角色授权合并后剔除已删除及跨租户资源。停用角色不作为中台放行依据。业务资源维度明确停用时沿用不限制该维度的语义，但始终限定绑定租户；系统权限控制未启用、资源配置缺失/重复、编码异常则拒绝。此适配并非执行Java拦截器，不宣称覆盖负责人、关联关系、接口按需控制等所有业务权限。

每次目录读取在同一个MySQL只读一致性快照中重新核对账号及权限并执行分页查询，不缓存业务权限；业务停用、删除或撤权在后续请求重新生效。权限解析错误、来源改变、未绑定均不能回退到旧手工授权或超管全量。预览与保存分别复核，预览结果不作为查询凭证。绑定是业务身份和数据范围，不额外授予MCP工具调用权限。

接口：`GET /api/v1/mcp/business/accounts?page=1&query=` 为管理员候选用户目录；`GET /api/v1/mcp/business/accounts/{id}/scope` 为管理员权限预览；`GET /api/v1/mcp/business/scope` 为本人实时绑定范围；`GET/POST /api/v1/mcp/business/users/{id}/scope` 为管理员查看及保存绑定；旧 `GET /api/v1/mcp/business/resources` 已停用并返回410，目录查询改由本文开头的业务API工具执行。新增超管批量读取接口 `GET /api/v1/mcp/business/bindings?user_ids={id}&user_ids={id}`（最多100个），只返回指定中台用户的绑定摘要。保存请求为 `{version,source_digest,binding:{id}|null,confirmed:true}`，null表示解绑，旧的owners/warehouses及客户端tenant_id/system绑定字段拒绝。字符串ID避免JavaScript精度损失；候选用户每页10条，只返回账号、姓名、ID和有效状态，不返回密码或联系方式。

业务库仍只读，不修改WMS/OMS代码或数据；来源配置仍限本地/测试环境，读取本机 `BLM_MCP_GATEWAY_WMS_TEST_PROPERTIES_FILE` 指定的 `application-dev.properties` 中字面量MySQL主库配置。本机启动脚本默认使用 `C:/IdeaProject/blm/wms-api` 下的配置。生产环境拒绝使用该测试来源；生产接入需独立只读账号及来源配置，不能直接拿测试连接上线。只读事务不能代替服务端只读账号权限。

启用前备份中台数据库，执行0018与0019（已有0018只需升0019）；新环境另需执行 `sql/20261223_0018_mcp_business_scope_grants.sql`，已有表授权自动覆盖新增列，无需扩大权限。三个后端必须使用相同的0019迁移头。0018本机历史启用记录不代表0019验收。该节仅记录账号绑定；最新Chat三项业务API查询见本文开头。商品、库存、OMS会话货主切换及生产接入未实现，既有公共远端MCP发布与ACL保持独立。

本轮固定AMS与列表展示调整（2026-12-23）：已更新源码与相关时序图，无需新增迁移；未重启后端、未修改既有绑定数据，尚未运行测试用例、类型检查、构建或浏览器验收。需要重新加载后端后再验收，以下历史运行结果不代表本轮改动已生效。

本机0019历史启用记录（2026-12-23，以下为本轮固定AMS调整前的运行结果）：确认无进行中的Chat/MCP执行后停止原三个后端，将中台库备份至 `%LOCALAPPDATA%/blm-ai-platform/backups/20261223-171912-before-0019/blm_ai_platform.sql`（251054字节，目录仅当前Windows用户及SYSTEM可访问），执行0019并重新加载三个后端。MySQL服务未停机、未重置凭据、未增加数据库账号权限。三个readyz均为200且mysql/schema/redis正常。按用户明确指定，精确查到唯一启用的“卢东煌”业务账号，并通过前端代理、正式会话及服务鉴权接口，将中台admin绑定到该账号的WMS身份、业务租户888888，绑定版本1。保存前超管返回非全量、未绑定；保存后回读业务身份及业务管理员范围，并查询到本租户486个货主、47个仓库，首分页返回租户均为888888。WMS业务库无写入，操作会话已退出。此为实际配置与运行核对，不代表普通用户、停用/撤权、并发冲突、来源变化或浏览器交互已完成测试验收；未执行测试用例、类型检查或构建。其他中台用户未自动绑定，新增绑定仍由管理员核对。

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

当前源码包含身份与权限治理、模型接入与发布、个人及应用 Key、预算与费用核对、Chat、MCP、Skill 和 Agent。按迁移编号标注的启用和验证记录适用于各自版本。

| 包目录 | 职责 | 默认端口 |
| --- | --- | --- |
| `platform_gateway` | 模型网关、模型与订阅管理、Key、成本、Chat、Skill、Agent | 9000 |
| `auth_service` | 登录、组织、权限、应用与业务连接管理 | 9001 |
| `mcp_gateway` | MCP 目录、发布、权限、业务授权、委派、外部 MCP 执行与审计 | 9002 |
| `business_mcp` | OMS、WMS、AMS 只读业务工具执行 | 9004 |
| `shared` | 应用工厂、配置、内部契约、错误与日志 | — |
| `workers` | 独立 Agent 执行进程，认领任务并保存进度和检查点 | — |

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

## 启动四个 HTTP 服务

在四个终端中分别进入仓库的 `backend` 目录，执行对应命令；每条命令启动一个独立进程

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

独立业务 MCP 服务与网关配套启动。推荐使用 `backend/scripts/start-local.ps1`，由脚本为两个调用方向分别配置凭据。手工启动需先配置下列内部调用关系。

```powershell
python -m uv run --locked --no-sync python -m uvicorn blm_ai_platform.business_mcp.app:app --host 127.0.0.1 --port 9004 --no-access-log
```

| 调用方向 | 受保护的 POST 路径 | 服务范围 |
| --- | --- | --- |
| mcp-gateway → business-mcp | `/internal/v1/mcp/{system}`，system 取 ams、wms、oms | `business:tools` |
| business-mcp → mcp-gateway | `/internal/v1/mcp/business/catalog?system=...&name=...`，省略名称可读取该系统目录 | `business:catalog:read` |

调用方的 `INTERNAL_TARGETS` 与接收方的 `TRUSTED_CALLERS` 按方向配对。仅在本机回环或有加密保护的内部网络传递单次调用的业务凭据。不要将 9004 代理给浏览器。服务支持初始化、工具发现及调用。网关负责面向用户的权限过滤，业务服务的内部工具目录不能代替用户授权。原有业务 MCP 路径、工具名称和输入结构保持不变，无需迁移工具数据。

命令使用已安装的虚拟环境依赖，不自动同步；首次运行前需完成 `uv sync --locked --no-python-downloads`

本地开发可在命令末尾添加 `--reload --reload-dir src`；按 `Ctrl+C` 停止当前服务

| 服务 | API 文档 | 存活检查 | 就绪检查 |
| --- | --- | --- | --- |
| 平台网关 | http://127.0.0.1:9000/docs | http://127.0.0.1:9000/healthz | http://127.0.0.1:9000/readyz |
| 认证服务 | http://127.0.0.1:9001/docs | http://127.0.0.1:9001/healthz | http://127.0.0.1:9001/readyz |
| MCP 网关 | http://127.0.0.1:9002/docs | http://127.0.0.1:9002/healthz | http://127.0.0.1:9002/readyz |
| 业务 MCP | http://127.0.0.1:9004/docs | http://127.0.0.1:9004/healthz | http://127.0.0.1:9004/readyz |

文档启用时各服务提供 `/openapi.json`。内部诊断 `/internal/v1/service-info` 需要独立的服务检查权限，本地脚本未向业务 MCP 分配此权限。

`GET /healthz` 返回 HTTP 200，例如：

```json
{"service": "platform-gateway", "status": "ok"}
```

业务 MCP 不连接 MySQL 和 Redis，`/readyz` 仅表明进程完成启动，不代表目录回查和上游业务 API 可用。其他三个 HTTP 服务的 `GET /readyz` 在应用、MySQL、Redis 和迁移版本全部就绪后返回 HTTP 200；未完成启动、缺少配置、连接失败或版本不匹配时返回 HTTP 503

`GET /api/v1/system/host-metrics` 由认证服务校验登录和服务监控权限（`model:manage`），使用 psutil 采样该节点 CPU、逻辑核心数、物理内存、工作目录所在盘和系统运行时间。容量单位为字节，运行时间单位为秒。多机部署时仅反映处理请求的认证节点，容器内以系统可见资源为准。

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

配置从进程环境变量读取，服务前缀分别为 `BLM_PLATFORM_GATEWAY_`、`BLM_AUTH_SERVICE_`、`BLM_MCP_GATEWAY_` 和 `BLM_BUSINESS_MCP_`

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
| `blmai_platform` | 按表读写模型、预算、Chat、Skill 与 Agent 数据 | 平台网关运行 |
| `blmai_auth` | 按表维护身份、组织与授权数据 | 认证服务运行 |
| `blmai_mcp` | 按表维护 MCP 配置和调用记录 | MCP 网关运行 |
| `blmai_agent_worker` | 按表认领 Agent 任务并保存进度与检查点 | 启用 Agent worker 时使用 |
| `blmai_migrate` | 仅平台库内的结构和数据迁移权限 | 独立 Alembic 命令 |

服务不使用 root 或迁移账号。后续新增业务表时，再按表所属服务授予必要权限，不提前给三个运行账号整个库的写权限

平台网关、认证服务和 MCP 网关的默认 MySQL 连接池为 5 个常驻上限加 5 个溢出上限，Redis 最多 10 个连接；三个服务分别持有连接池。MySQL 会话按请求创建，业务显式提交事务，未提交的事务在会话关闭时回滚

当前 Alembic head 为 `20261230_0035`。运行时也兼容 `20261228_0032`，该版本不开放 Chat 回答反馈。关闭 Agent 定义时可兼容 `20261225_0028` 的基础能力。应用启动和 `/readyz` 检查存储与版本，迁移需单独执行。

在 `backend` 目录执行独立迁移：

```powershell
.\.venv\Scripts\python.exe -m alembic upgrade head
```

命令通过 `BLM_MIGRATION_MYSQL` 或 `BLM_MIGRATION_MYSQL__...` 注入迁移账号。迁移前备份中台库。升级后按缺失版本核对 [运行账号授权脚本](sql/)，启用反馈需执行 [0033 最小授权](sql/20261229_0033_chat_feedback_grants.sql)，再启动服务并检查 `/readyz`。

asyncmy 默认禁止不安全地自动获取认证公钥。本机通过 `MYSQL__SERVER_PUBLIC_KEY_FILE` 固定已安装 MySQL 实例的服务器公钥，不切换认证插件。该配置用于本机认证，不代表连接具有 TLS 加密；跨主机生产连接需另外完成 TLS 配置和验证

Redis 连接本机 Memurai，使用 DB 0；业务键通过 `storage.redis_key(suffix)` 生成，例如 `blm-ai:auth-service:...`。前缀是命名隔离，不代表 Redis ACL 强隔离。就绪检查只执行 PING，不写业务键，Memurai 仅用于本地开发

隔离测试可显式设置 `environment=test, storage_required=False`；本地和生产配置不允许跳过存储检查

## 本机加密凭据与启动助手

本次本机账号凭据使用 Windows DPAPI 加密保存于 `%USERPROFILE%\.config\blm-ai-platform\local`，仅供当前 Windows 用户使用；该目录位于仓库外，不适合作为生产秘密管理方案

脚本约定的文件为四个 `blmai_*.credential.xml`、`redis.credential.xml` 和服务器公钥 `mysql-server-public-key.pem`。脚本不创建、重置账号，不包含内置密码；换电脑时需重新准备该机器的凭据

在 `backend` 下启动三个本地服务。仓库外的 `features.config.json` 启用 `agent_runtime_enabled` 时，脚本同时启动 Agent worker：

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

在 `backend` 下使用标准库 unittest 执行后端回归。ASGI 和外部 HTTP 调用使用本地传输或替身。未配置隔离 MySQL 时，数据库集成用例会跳过。

```powershell
.\.venv\Scripts\python.exe -X utf8 -B -m unittest discover -s tests -v
```

运行数据库集成用例时，通过进程环境变量 `BLM_ACCESS_TEST_MYSQL` 提供本机回环地址的测试管理连接配置。测试夹具创建随机命名的隔离库和临时受限账号，并在结束后清理。历史迁移用例使用对应版本的表结构和夹具，Skill 用例按当前模块能力授权并从数据库读取工具配置。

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

接口由认证服务实时复核访问者及其能力。读取配置要求 `model:read`，配置写入要求 `model:edit`，提交新厂商 API Key 另需 `credential:update`。写请求受同源保护。`provider` 只接受 `deepseek`、`qwen`。

| 接口 | 行为 |
| --- | --- |
| `GET /api/v1/admin/{provider}` | 读取数据库中的配置、凭据存在状态、最近验证状态和已登记型号；不调用厂商 |
| `PUT /api/v1/admin/{provider}/config` | 保存name、base_url、status、timeout_seconds、version；可选api_key写入加密凭据，省略时保留原Key |
| `POST /api/v1/admin/{provider}/models` | 登记 `model_code`、`name`、`debug_max_tokens`，可选 `context_window` 和 `status`。默认停用，同一厂商的型号编码唯一，成功后返回厂商最新配置 |
| `PUT /api/v1/admin/{provider}/models/{model_code}` | 保存已登记型号的 `status`、`debug_max_tokens`、`version` 和可选 `context_window` |
| `POST /api/v1/admin/{provider}/chat` | 从数据库读取最新有效配置，校验厂商/型号启用、输出上限及加密版本后调用；消耗厂商额度 |

配置采用乐观版本校验，冲突返回409，厂商配置与凭据更新、审计在同一事务中提交。改Key或地址后重置凭据验证状态；旧配置请求的结果不会覆盖并发更新后的新配置状态。仅返回最终回答、结束原因及实际Token统计，不保存输入、回答或隐式思维过程，也不虚构金额。异常或超时仍可能产生费用。

模型接入页统一展示两个厂商的已登记型号。新增和编辑弹窗分别提交厂商共用配置及模型资源，各请求独立提交并记录审计。厂商 API Key 保存成功后清空输入，读取接口只返回配置状态。员工可用的逻辑模型由发布接口创建或更新版本。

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

## 模型网关文档导航

模型订阅流程见下方「使用申请与审批」，兼容 API、预算结算与降级见「模型网关」，浏览器会话与工具调用见「Chat 调用链路」。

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
| GET | `/api/v1/model-catalog` | 登录员工，已发布逻辑模型，分页10条 |
| POST / GET | `/api/v1/model-applications` | 本人提交 / 分页查询，支持状态筛选 |
| POST | `/api/v1/model-applications/{id}/cancel` | 本人撤回待审申请，携带version |
| GET | `/api/v1/model-grants` | 本人授权分页及当前状态 |
| GET | `/api/v1/admin/model-applications` | 审批列表，接口默认 `pending`，前端传空状态查询全部。当前分页按申请 ID 批量关联可见授权，返回可空的 `grant` |
| POST | `/api/v1/admin/model-applications/{id}/decisions` | approve/reject、意见、version、request_key；approve还需批准金额及期限 |
| GET | `/api/v1/admin/model-grants` | 保留公司授权分页接口。模型审批页通过申请列表读取关联授权 |
| POST | `/api/v1/admin/model-grants/{id}/revoke` | 携带version与原因撤权 |
| GET | `/api/v1/admin/model-deployments` | 可发布的已登记型号元数据，无密钥 |
| GET | `/api/v1/admin/model-products` | 逻辑模型管理分页 |
| POST | `/api/v1/admin/model-products/publish` | `model:publish`；提交逻辑模型编码、名称、主部署、费率、数据范围、系统提示词和版本，可选备用部署及其费率。新增时 `version=0` |
| PUT | `/api/v1/admin/invocation-prices/{route_id}` | `budget:manage`；更新当前路由费率和启用状态，校验费率版本 |
| PUT | `/api/v1/admin/model-products/{id}/status` | 启停及version检查 |
| GET / PUT | `/api/v1/admin/company-model-budgets` / `/{CNY或USD}` | 公司月度共享上限、规则状态、version和原因 |

浏览器写接口沿用HttpOnly会话、自定义请求头与同源校验。Vite优先把以上路径转发到9000，其他身份API仍到9001；生产代理必须同步这一规则。新路由须先于旧的 `/admin/{provider}` 路由注册，避免逻辑模型路径被厂商参数捕获。

新增内部 `GET /internal/v1/auth/session/users/{id}`：已有 `auth:session:inspect` 服务范围加当前平台管理员会话双重校验，只复核申请人的当前身份状态，不允许平台直接读账号表，也不返回密码或厂商凭据。

### 本地启用与当前边界

已获用户本轮明确授权，在本机 `blm_ai_platform` 执行0005迁移、`sql/20261221_0005_access_grants.sql` 最小授权并重启三个后端。执行前确认库默认InnoDB、utf8mb4，备份位于 `%LOCALAPPDATA%/blm-ai-platform/backups/20261221-110448-before-0005/blm_ai_platform_before_0005.sql`，目录仅当前用户和SYSTEM可访问。迁移后8张新表存在，三个服务readyz均返回200；没有预置公司预算、发布逻辑模型或示例授权，没有发起收费模型请求。

首次使用时，有发布权限的账号在「逻辑模型」填写数据发送范围、选择已登记型号并配置费率，再由有预算管理权限的账号设置公司额度。员工在同一菜单申请使用，由其他具备审批权限的账号在「模型审批」处理。两项菜单配置分别由 `0036` 合并逻辑模型入口并迁移菜单授权、`0037` 更新审批菜单名称，部署时纳入环境的 Alembic 迁移。旧菜单名仍可由前端映射为新名称。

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

员工通过「访问密钥」管理本人 Key。「员工密钥」要求 `key:manage`，可按员工 ID、`public_id` 前缀及状态分页查询授权范围内已领取的当前 Key。`public_id` 是 32 位十六进制公开标识，用于查询与定位记录。列表展示员工、部门、领取或轮换时间、最近登记请求、有效期和状态。最近登记请求时间不代表调用成功。

个人 Key 仅保存校验摘要，历史可回看的密文已由 `0025` 迁移清除。完整 Key 仅在员工本人签发或轮换成功时返回，旧明文回看接口返回 `410`。管理员可查看公开信息并带原因撤销，接口校验当前 Key 指针和版本并记录审计。撤销后旧 Key 无法新增调用，登录、模型授权与历史用量仍保留。员工仍可按授权条件领取新 Key。如需停止模型使用，应撤销对应授权或停用账号。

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

内置显示字典由 [状态字典初始化脚本](sql/20261230_status_dictionaries.sql) 增量补齐。执行前备份并检查同编码字典及数字值是否冲突。脚本保留已有标签、顺序和启停设置。登录后通过 `GET /api/v1/system/dictionaries/{code}` 读取启用项，管理权限沿用 `system:dict:manage`。数字值与业务原值的对应关系见 [前端字典定义](../web/src/lib/dictionaries.ts)，备注供核对。标签和排序不参与权限、审批、发布或计费判断。

本机当前版本0007：新增五张系统配置表，扩展auth_role，初始化22菜单、55角色菜单关联、19动作授权、2字典类型及6选项；复用用户、部门、会话和审计。接口与权限边界见 [核心业务时序图分析](../核心业务时序图分析.md)对应模块。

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

当前本地入口为 `http://192.168.2.235:5137`，本机回调配置为该入口下 `/api/v1/auth/feishu/callback`；飞书开放平台的回调白名单须同步核对，不因修改本机配置而自动生效。仅开发环境允许该指定IP的HTTP回调，生产继续要求HTTPS；后端服务与数据库仍走本机回环。原IP下的页面、就绪、本地登录、身份及退出记录，以及后端32项、前端37项和构建记录，均属于历史验证，不代表新IP登录或跨设备验收。防火墙范围及历史后台保存记录见 [飞书本地联调](飞书本地联调.md)。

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
# web；使用本机Node24运行以下入口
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
- 修复局域网HTTP页面缺少 `crypto.randomUUID` 导致申请命令失败的问题，申请、审批、Key页面共用安全随机UUID兼容函数。修复后上述三条真实页面流程均完成。`web` 执行 `node --test tests/request-key.test.mjs`，2通过、0失败，并纳入npm test入口；本轮未重新执行前端构建或全量测试。
- 临时同源调用页面不保存Key，验收后清空输入并删除页面文件。验收模型、预算、授权及用量历史保留；未提交、推送、部署或追加真实模型调用。

### 工作台与导航入口

所有已登录账号进入工作台 `/`。工作台显示在左侧菜单，固定页签不可关闭，打开的页签显示对应图标。导航接口按角色菜单、能力和启停状态过滤，并通过 `welcome_entry` 标记工作台快捷入口。Chat 从工作台进入。旧环境可通过[导航调整脚本](sql/20261228_welcome_navigation.sql)停用旧工作空间目录。脚本沿用旧菜单名，前端统一显示「工作台」。

### 2026-12-22 菜单、员工用量与员工密钥回归

本轮已运行后端 `.venv/Scripts/python.exe -X utf8 -B -m unittest test_system_management test_model_invocation test_model_access test_feishu_qr test_feishu_auth -q`（`PYTHONPATH=tests;src`，`BLM_ACCESS_TEST_MYSQL`仅进程注入本机隔离测试管理配置）：180项通过、0失败、0跳过。随机隔离MySQL库及临时受限账号由夹具创建、清理；飞书及模型厂商HTTP使用替身，不写业务库。首轮172项中8项失败，原因是自定义角色夹具仍要求工作台、旧导航断言及员工资料接口替身缺失；按当前需求同步后复验通过，本轮没有新增业务代码修复。

前端使用既有Node运行时执行 `tsc --noEmit`、`vite build`，均成功；`node --test --test-concurrency=1 tests/proxy.test.mjs tests/vue-runtime.test.mjs tests/request-key.test.mjs` 共58项通过、0失败、0跳过。新增浏览器场景覆盖超管仅看授权、审批全部状态、只展开当前菜单、超管密钥旧地址跳转及撤销确认、员工申请成功及业务错误不退出、员工首页及公司/部门用量请求、飞书扫码查看与关闭清除明文；新增代理场景覆盖扫码查看、部门用量及密钥筛选。后端补充当前密钥筛选、资料与最近调用、版本冲突、撤销与旧Key、明文响应防缓存、部门范围、内部服务与管理员双重身份、同员工扫码及会话绑定、一次性证明消费等回归。

本机只读核对：业务库为0012；工作台仅角色4，员工用量仅角色2/4，员工密钥仅角色4，角色4无个人访问密钥授权；三个服务readyz的MySQL、版本、Redis均正常。自动化不代表真实员工手机飞书确认、真实扫码再次查看Key、真实厂商计费和并发生产流量已验收，本轮未做这些真实业务操作。

### 用量与成本趋势（2026-12-22）

管理员可通过 `GET /api/v1/admin/model-usage/by-application` 按应用汇总本人可查看的费用账本，支持 `days=7|30`、`currency=CNY|USD` 和分页。汇总区分已结算费用、待核对预占与调用尝试数。未绑定应用的调用不计入该列表。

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

本节记录0013阶段的文本Chat。后续主备及兼容API以对应章节为准，配置业务API工具的自动选择与执行见本文开头；Skills、附件、长期记忆、共享、分支编辑及模型自动标题尚未实现。0013阶段未新增测试代码、未执行测试用例或收费模型调用，未保存示例会话；历史章节的测试记录及页面检查不代表最新Chat已验收。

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
## 模型容量配置（2026-12-23）

当前qwen-plus、qwen-flash登记1,000,000上下文及32,768输出；deepseek-flash、deepseek-v4-pro按官方1M保守登记1,000,000上下文，384K输出登记393,216。已发布版本当前费率输出配置同步到相应型号上限，不改历史调用快照。官方依据见根目录业务时序图第20节。

移除模型配置、调试、发布费率、Chat及兼容API的统一2048/8192参数上限，调用仍校验登记型号能力、费率配置、上下文与预算。输出参数用于预算预占，增大后可能因可用预算不足而拒绝；输入消息数、输入字节、超时和协议报文安全边界继续保留。0022迁移将Chat正文扩为MEDIUMTEXT，部署新版前须用迁移账号升级数据库。未执行测试用例或收费模型调用。

## MCP 调用记录与管理审计

`GET /api/v1/mcp/calls` 按请求 ID 和状态筛选，合并外部工具执行表与业务调用、Agent 调用、手动拒绝审计，按时间倒序每页 10 条。本人可查看自己的记录，跨员工查看受日志元数据权限和用户范围限制。`GET /api/v1/mcp/audits` 排除上述调用事件，保留配置和授权管理操作。两类查询均不改变外部工具的幂等状态。

| 查询项 | 接口约定 |
|---|---|
| 分页及筛选 | `page` 从 1 开始，`request_id` 精确匹配。调用记录另支持 `status`，管理审计另支持动作前缀 `action` |
| 来源 `source` | `chat` 为 Chat，`agent` 为 Agent，`direct` 为业务接口，`manual` 为外部手动调用，`history` 为缺少来源的历史业务调用 |
| 状态 `status` | 1 执行中、2 成功、3 空结果、4 拒绝、5 超时、6 上游失败、7 契约异常、8 中断且状态未知 |
| 结果摘要 | `elapsed_ms` 为毫秒，`result_bytes` 为结果字节数，`returned` 为当前页行数或统计分组数。缺失值与数值零分开处理 |

`od_mcp_call` 保存外部执行记录。`sys_mcp_audit` 中的 `business:tool:call`、`agent:tool:call`、`tool:denied` 参与调用记录查询，其他事件由管理审计展示。历史数据按原表读取，无需回填。管理审计要求 `log:metadata:read`，两类查询均按调用人或操作人限定可见范围。

内置工具按调用来源记录工具、系统、耗时、状态、结果字节数、返回条数及适用的会话或运行 ID。请求参数仅保存契约内参数名和 SHA-256 摘要，不保存参数值、响应正文或凭据。旧业务调用无来源时显示为历史业务调用，缺失字段留空。身份建立前或无法识别工具的请求不生成业务调用明细。

## MCP 业务系统分组

服务详情使用服务列表返回的登记信息。外部服务通过 `POST /api/v1/mcp/servers/{server_id}/edit` 更新，要求 `mcp:edit` 和对应服务的 `edit` 权限。内置服务通过 `POST /api/v1/mcp/builtin/servers/{system}/edit` 更新，要求平台管理员及 `mcp:edit`，系统取 ams、wms 或 oms。内置编辑需先应用 Alembic 迁移 `20261230_0038`，旧库沿用默认名称和负责人。

两个接口只接收列表中的 `version`、服务名称 `name` 和负责人 `owner`。文本去除首尾空白后各限 1 至 100 字符，成功返回新版本，版本冲突返回 409。

服务列表按 AMS、WMS、OMS 展示当前可用的内置工具数。工具归属由 `business_system` 决定，鉴权请求头使用 `system`。例如 WMS 查询使用 AMS 身份，所属系统仍显示 WMS。分系统入口 `POST /api/v1/mcp/business/mcp/{ams|wms|oms}` 仅发现和调用对应系统的工具。聚合入口和分系统入口均核验本人绑定、业务授权和工具权限。

OMS商品工具`oms_query_products`通过GET调用`https://oms-test.uparcel.cn/oms/skuInfo/queryPageList`，支持商品编号精确/模糊、名称模糊、自定义编号、条码与完整货主名称筛选，一页20条，用户要求下一页才再次调用并保留筛选条件。Chat从聚合MCP动态发现，无需新增Chat查询分支。商品字段按白名单返回，未包含库存，未返回单位和状态名称时不猜含义。

OMS 工具必须配置 `identity_site`，使用 AMS 测试站点的`/wms/user/getInfo`并携带 OMS 标识核对代登录主体、代登录标志和货主；随后使用本次代登录凭据查询 OMS，复用业务已有远程Token认证和数据权限，不修改业务系统。未指定身份站点的旧工具保持原行为。站点路径严格限定：OMS只能`/oms/`，AMS/WMS只能`/wms/`。服务显示接入工具不代表真实调用验收通过；未执行测试用例、真实OMS接口验收或收费模型调用。

## Skill管理（0024）

工作空间下统一使用“Skill管理”入口，管理员维护Markdown任务说明、使用示例和允许的MCP工具，保存草稿后独立发布，角色授权控制员工可见及使用范围；员工在同一入口查看可用Skill并进入Chat，也可在Chat选择一个Skill。内置“出库进度查询”为草稿，迁移不会自动发布或授权。普通Chat保持不选Skill的入口。

Skill 配置统一使用 `/skills`，旧地址 `/skills/releases` 和 `/skills/manage` 跳转至配置页。操作日志使用 `/skills/audits`。

新增`fd_skill`、`fd_skill_version`、`fd_skill_role`、`sys_skill_audit`；这些表是租户内共享配置与修改日志，不使用业务owner字段。界面使用“日志”，保留原表名及`/audits`接口；新日志通过已有JSON明细记录字段修改前后值、操作人与时间，覆盖创建、草稿修改、发布、角色授权及停用，与变更同事务提交；历史日志缺少的前后值不补造。`od_chat_run`新增技能ID、版本ID及内容快照。发布版本只插入不更新，运行固定提交时的发布版本；草稿修改、重新发布或停用不改变历史运行。停用阻止新运行，角色变更影响后续提交。工具范围在现有只读目录内筛选，工具调用仍复核本人业务授权，模型权限、预算和逐轮费用保持原链路。

Skill默认继承当前用户运行时可用的工具，由模型按任务说明自动选择；`tools`省略或为空数组表示继承，非空数组表示限定范围。旧草稿及发布版本中的限定范围保持原意，不自动清空；运行固定已提交的模式与范围，实际可用性及业务权限每次调用复核。继承模式保存、发布不依赖MCP目录在线，角色授权通过`/options?include_tools=false`独立读取角色。

编辑弹窗默认展示名称、编码、用途和任务说明，使用示例及可选工具范围收纳在“更多设置”。限定模式下工具按名称或编码搜索，每页10条，翻页和搜索保留已选项；当前在已发现目录上做前端分页，沿用现有最多64个工具的目录与模型上下文限制，不代表已支持无限目录或MCP游标分页。草稿保存和发布操作统一放入编辑弹窗底部，发布确认只展示名称、目标版本、工具模式及影响；点击版本号或日志请求 ID 查看明细。

管理接口以 `/api/v1/skills` 为前缀。POST 创建和 PUT `/{id}` 编辑默认保存草稿，可传 `publish_now=true` 同事务发布。保留独立发布、停用、版本历史及单项审计接口。GET `/audits` 支持按请求 ID（`request_id`）、名称片段（`query`）和动作（`action`）筛选。管理列表、历史和日志每页 10 条。员工使用 `/available` 和 `/available/{id}`，Chat 提交可选 `skill_id`，返回实际版本。

部署顺序：经授权停写并备份，使用迁移账号升级至`20261224_0024`，随后由运维执行`sql/20261224_0024_skill_grants.sql`；新环境可执行已同步的`sql/20261223_0020_current_service_grants.sql`。迁移会检查菜单106、209及`/skills`、`/skills/manage`是否占用，创建“技能中心”和“Skill管理”，技能中心菜单授予当前启用角色，后建角色由菜单管理配置。菜单可见性不替代技能角色授权或后端校验。应用预期迁移版本已更新，未迁移不可直接重启新版服务。迁移涉及MySQL DDL，执行前须核对默认存储引擎、字符集和排序规则；不支持自动删除回退。

本机启用记录（2026-12-24）：确认三个后端和前端原均未监听、无进行中Chat/MCP后，完整备份保存到`%LOCALAPPDATA%/blm-ai-platform/backups/20261224-162705-before-0024/`，SQL文件462900字节，目录仅当前Windows用户及SYSTEM可访问。使用迁移账号升级0023→0024，新增4张Skill表及2个菜单；角色菜单关联增加6条，其余原表行数不变，历史Chat技能字段保持0/NULL。为平台运行账号新增10项表权限，既有127项表权限及1项列权限不变，运行账号已实际回读新表及Chat字段。

三个后端已启动，`/readyz`均200且MySQL/schema/Redis正常；前端已启动，补齐`/api/v1/skills`到平台网关的代理。前端入口及Skill/Chat模块返回200，Skill未登录接口返回401，三个就绪代理返回200。内置Skill仍为未发布草稿、没有员工角色授权。上述为迁移、服务就绪及HTTP加载核对，未执行测试用例、独立类型检查、全量构建、恢复演练、登录后的业务验收或收费模型调用。

## 首批业务工具与Skill目录（2026-12-24）

[内置工具初始化文件](config/business-tools.test.json)包含 22 个只读测试环境工具（AMS 2、WMS 15、OMS 5）。[Skill 定义](config/business-skills.phase1.json)包含 9 个固定工具范围的 Skill 及角色编码，发布后从数据库读取。

本机维护入口：`powershell -NoProfile -ExecutionPolicy Bypass -File backend/scripts/configure-business-catalog-local.ps1` 默认只读预览；明确授权替换后增加 `-Apply`。替换前在仓库外备份配置表；旧Skill逻辑删除并归档编码，历史版本、修改日志和Chat快照保留；新Skill发布为v1。该命令每次执行替换都会重新创建Skill，不用于普通启动或迁移。

配置角色为业务基础资料查询、仓库作业查询、内部客服查询、OMS客户查询，不自动分配员工或变更既有角色成员。角色仅决定Skill使用资格；内置工具尚无独立平台工具ACL，实际查询仍需本人业务账号绑定、授权及下游数据权限。

已在本机执行目录替换，管理员接口回读12个工具、9个已发布Skill，三个后端服务就绪接口均200。旧有效Skill为1条、注册的远程MCP工具为0条。备份位于 `%LOCALAPPDATA%/blm-ai-platform/backups/phase1-business-catalog/`，原工具文件备份位于同级时间戳目录。

新增POST分页查询使用URL中的pageNum/pageSize，筛选条件置于JSON正文；适配器兼容既有正文分页配置。OMS入出库接口未配置跨站点字典请求，无状态名称时保留状态码并明确待确认。库存查询当前以SKU及维度检索可见范围，不开放模型指定身份、货主或仓库ID。

目录替换阶段仅完成配置格式检查、依赖核对及管理接口回读。后续已完成本地中台连接AMS/WMS/OMS测试环境的9个Skill收费Chat场景，覆盖12个工具，及68项定向回归；OMS库存商品筛选已按业务页面的skuKeywordSearch修正。库存流水、异常及OMS出库仅覆盖空结果场景；普通员工角色授权及货主隔离仍需有效员工账号补测，不作为完整权限验收通过。


## 权限治理、应用与业务连接

本地迁移目标为20261225_0028，新增权限来源、受控委派、独立审批、资源动作、访问组、应用与Key预算约束。Key回看接口返回410，旧密文已清除；历史0012扫码回看说明不再适用于当前版本。Key轮换继承预算主体，保留历史用量与在途预占；企业MFA、系统账号签发、通用工作流、知识库运行和真实业务写审批尚未开放；Agent只读执行与沙箱动作审批见前述独立能力。迁移前已备份，后续已获授权启动三个本地后端并执行真实HTTP权限验收，入口为`scripts/verify-permissions-local.ps1`；测试身份、授权、应用及Key在结束时停用并逻辑清理，保留审批与修改日志。本次未执行收费模型或业务系统正向端到端验收。范围及入口见根目录README和核心业务时序图。

本次最终验收（2026-12-25 12:46）：182项检查通过、0项失败。修复了应用根委派登记遗漏、跨服务只读表使用排他锁导致Key操作失败、权限中心角色ID在浏览器中精度丢失三项问题；复验覆盖角色与能力审批、即时回收与到期、对象隔离、受控委派、应用Key及预算约束、访问组、MCP分层资格和测试身份清理。完整脱敏结果见根目录README中的本机结果路径。

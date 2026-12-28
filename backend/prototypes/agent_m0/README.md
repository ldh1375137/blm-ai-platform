# M0 持久化与恢复原型

使用固定状态图、真实 MySQL 和独立 Python 子进程验证第二期的持久化与恢复机制。原型未注册服务接口，也未接入现有 Chat、正式权限、业务系统或模型。

## 依赖与运行

在仓库根目录用 PowerShell 执行。需要 Python 3.12、uv、本机 MySQL 和现有 DPAPI 管理凭据。数据库初始化与依赖安装须获得相应授权。

```powershell
$env:UV_PROJECT_ENVIRONMENT = Join-Path $env:LOCALAPPDATA 'blm-ai-platform/prototypes/agent-m0-venv'
& "$env:USERPROFILE/.local/bin/uv.exe" sync --locked --project backend/prototypes/agent_m0 --python backend/.venv/Scripts/python.exe
Remove-Item Env:UV_PROJECT_ENVIRONMENT
& ./backend/prototypes/agent_m0/run-local.ps1
```

每次运行新建 `blm_ai_m0_日期_随机后缀` 数据库及独立账号，避免覆盖已有证据。root 仅用于建库、建表和授权；测试账号仅有原型库 SELECT、INSERT、UPDATE、DELETE 权限。账号密码仅经进程环境传递，不打印、不写文件。脚本恢复调用前环境变量，并关闭 LangSmith 跟踪。独立库和账号保留，清理需按实际名称另行授权。

## 验证范围

- LangGraph `1.3.6`、checkpoint `4.4.2`；其余依赖由本目录 `uv.lock` 固定，不改变后端主依赖。
- 异步 saver 保存完整检查点、父检查点、元数据和 pending writes，批次分别事务提交；以运行、命名空间、检查点和节点写入摘要隔离和去重。
- 序列化封套版本为 1，使用框架类型化序列化并关闭 pickle 回退；未知封套版本拒绝读取。只保存固定夹具状态，无密钥、业务会话或模型思维链。
- 使用 `durability="sync"` 和每次调用 `recursion_limit=20`；检查点提交后及 pending writes 提交后用 `os._exit` 强制退出进程，由新进程恢复。
- 先暂停审批，再在新进程批准或拒绝；提案摘要变化、模拟撤权和过期均禁止新操作。
- 沙箱回执与平台操作状态分开提交，模拟“操作已成功、平台回执丢失”及“发出前退出”。恢复先进入核验，按同一请求号查询，无法确认则持续等待；不重发操作。
- 撤权禁止新操作，但不抹除已发生或未知的历史操作；本原型核验读取的是本地沙箱回执，不能据此声称已实现真实业务的核验权限。

## 当前边界

仅支持本原型使用的普通状态通道与异步 saver 路径；不支持 DeltaChannel、Transcript、线程复制、裁剪或同步接口，不宣称完整实现框架所有 saver 能力。未实现多 worker 租约和 fencing、检查点与平台事件统一事务、真实审批组织、业务身份重授权、预算和模型网关接入。

节点日志以运行标识关联；暂未接入 OpenTelemetry。原型调用深度限制不代表正式任务的总时长、轮次、工具、token 或金额限额已确定。序列化升级只验证拒绝未知版本，未验证跨依赖版本迁移。进程退出测试不等于断电、MySQL 重启或生产恢复演练。

原型通过仅证明当前锁定依赖与本机 MySQL 下的受控流程。维护归属、升级策略、配额和追踪分期采用[第二期方案中的 M0 工程决策](../../../第二期技术方案.html#m0-decisions)；正式 saver、授权、升级兼容、追踪恢复及并发一致性仍须在运行引擎启用前验证，不据此宣称二期或 M0 所有决策均已验收。

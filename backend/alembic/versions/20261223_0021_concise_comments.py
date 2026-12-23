"""精简表及字段注释"""

import re

from alembic import op
import sqlalchemy as sa

revision = "20261223_0021"
down_revision = "20261223_0020"
branch_labels = None
depends_on = None

COMMENT_CHANGES = {
    'fd_mcp_server': {
        "table": ('远程MCP服务；仅公司公共只读资源', 'MCP服务表'),
        "columns": {
            'endpoint': ('管理员固定的Streamable HTTP地址', '服务地址'),
            'credential_ref': ('MCP服务配置中的凭据引用，空为无认证', '凭据引用'),
            'tenant_id': ('租户ID，当前单公司', '租户ID'),
            'lock_version': ('配置乐观锁版本', '版本号'),
            'modify_time_stamp': ('内部更新时间UTC', '更新时间UTC'),
        },
    },
    'fd_mcp_tool_version': {
        "table": ('不可变工具契约快照；发现变化生成新版本，不自动替换授权', 'MCP工具版本表'),
        "columns": {
            'name': ('远程工具名，区分大小写', '工具名称'),
            'snapshot_digest': ('服务与工具契约快照摘要', '契约快照摘要'),
            'snapshot': ('发现时的工具元数据与输入输出Schema', '工具契约快照'),
            'acl': ('发布时固定的用户、角色和直属部门ID列表', '访问授权列表'),
            'review_note': ('管理员只读及公共资源核查依据', '审核说明'),
            'tenant_id': ('租户ID，当前单公司', '租户ID'),
            'lock_version': ('配置乐观锁版本', '版本号'),
            'modify_time_stamp': ('内部更新时间UTC', '更新时间UTC'),
        },
    },
    'fd_model_credential': {
        "table": ('平台服务拥有的公司共享厂商凭据，只有服务端解密', '模型厂商凭据表'),
        "columns": {
            'provider_id': ('厂商ID，每厂商一份当前凭据', '厂商ID'),
            'ciphertext': ('Fernet认证加密密文，不返回客户端；主密钥在数据库之外', '凭据密文'),
            'encryption_version': ('当前加密格式版本1', '加密版本'),
            'tenant_id': ('租户ID，当前单公司', '租户ID'),
            'lock_version': ('配置乐观锁版本', '版本号'),
            'modify_time_stamp': ('内部更新时间UTC', '更新时间UTC'),
        },
    },
    'fd_model_grant': {
        "table": ('员工模型授权版本，续期原子替换旧版本并保留历史', '模型授权表'),
        "columns": {
            'application_id': ('来源批准申请ID', '申请ID'),
            'route_id': ('批准的不可变路由ID', '路由ID'),
            'status': ('授权：0=未设置/1=有效/2=已撤销，过期动态计算', '授权状态：0=未设置/1=有效/2=已撤销'),
            'revoke_reason': ('撤权或续期替换原因', '撤销原因'),
            'tenant_id': ('租户ID，当前单公司', '租户ID'),
            'lock_version': ('配置乐观锁版本', '版本号'),
            'modify_time_stamp': ('内部更新时间UTC', '更新时间UTC'),
        },
    },
    'fd_model_product': {
        "table": ('公司共享逻辑模型，发布与员工授权分开管理', '逻辑模型表'),
        "columns": {
            'code': ('稳定逻辑模型编码，限64位小写ASCII', '模型编码'),
            'tenant_id': ('租户ID，当前单公司', '租户ID'),
            'lock_version': ('配置乐观锁版本', '版本号'),
            'modify_time_stamp': ('内部更新时间UTC', '更新时间UTC'),
        },
    },
    'fd_model_provider': {
        "table": ('平台服务拥有的公司共享模型厂商配置', '模型厂商表'),
        "columns": {
            'code': ('受支持厂商标识：deepseek/qwen', '厂商编码'),
            'name': ('厂商显示名称', '厂商名称'),
            'base_url': ('官方白名单HTTPS基础地址', '服务地址'),
            'timeout_seconds': ('生成超时秒数，范围5至120', '请求超时（秒）'),
            'credential_status': ('最近检查：0=待验证/1=成功/2=鉴权失败/3=请求异常', '检查状态：0=待验证/1=成功/2=鉴权失败/3=请求异常'),
            'tenant_id': ('租户ID，当前单公司', '租户ID'),
            'lock_version': ('配置乐观锁版本', '版本号'),
            'modify_time_stamp': ('内部更新时间UTC', '更新时间UTC'),
        },
    },
    'fd_model_resource': {
        "table": ('平台共享厂商模型资源，不等同已发布逻辑模型或员工使用授权', '模型资源表'),
        "columns": {
            'model_code': ('厂商模型代号，最多128字符', '模型编码'),
            'status': ('调试状态：0=停用/1=启用，不代表员工已授权', '状态：0=停用/1=启用'),
            'debug_max_tokens': ('管理员单轮输出限制，32至2048', '调试输出Token上限'),
            'context_window': ('厂商上下文窗口，0=未登记', '上下文Token上限'),
            'thinking_mode': ('当前适配模式：2=关闭思考；不支持任意思考配置', '思考模式：2=关闭'),
            'tenant_id': ('租户ID，当前单公司', '租户ID'),
            'lock_version': ('配置乐观锁版本', '版本号'),
            'modify_time_stamp': ('内部更新时间UTC', '更新时间UTC'),
        },
    },
    'fd_model_route': {
        "table": ('公司共享单主部署路由快照，不保存厂商密钥', '模型路由表'),
        "columns": {
            'id': ('不可变路由版本ID', '路由ID'),
            'version': ('模型内递增发布版本', '发布版本'),
            'resource_id': ('唯一主部署资源ID，本阶段无降级', '主部署资源ID'),
            'provider_code': ('数据发送厂商代码快照', '厂商编码快照'),
            'base_url': ('经白名单校验的发送地址快照，不含凭据', '服务地址快照'),
            'data_policy': ('数据发送范围说明，发布后不可修改', '数据使用范围'),
            'system_prompt': ('系统提示词快照，发布后不可修改；空为不注入', '系统提示词快照'),
            'fallback_snapshot': ('批准的单个备用部署及费率快照；空为不降级', '备用部署快照'),
            'tenant_id': ('租户ID，当前单公司', '租户ID'),
            'lock_version': ('配置乐观锁版本', '版本号'),
            'modify_time_stamp': ('内部更新时间UTC', '更新时间UTC'),
        },
    },
    'fd_virtual_key': {
        "table": ('个人模型调用凭据，仅允许models:invoke，不授予管理权限', '个人密钥表'),
        "columns": {
            'public_id': ('非秘密定位ID，32位小写十六进制', '密钥公开标识'),
            'secret_digest': ('完整个人Key的SHA256摘要，不存明文', '密钥摘要'),
            'secret_ciphertext': ('加密个人Key；旧Key无密文须轮换后才能再次查看', '密钥密文'),
            'tenant_id': ('租户ID，当前单公司', '租户ID'),
            'lock_version': ('配置乐观锁版本', '版本号'),
            'modify_time_stamp': ('内部更新时间UTC', '更新时间UTC'),
        },
    },
    'fd_virtual_key_account': {
        "table": ('平台个人Key唯一指针，按员工加锁，与认证账号分开持有', '用户密钥关联表'),
        "columns": {
            'primary_key_id': ('当前个人Key ID，记录ID为稳定员工ID', '当前密钥ID'),
            'tenant_id': ('租户ID，当前单公司', '租户ID'),
            'lock_version': ('配置乐观锁版本', '版本号'),
            'modify_time_stamp': ('内部更新时间UTC', '更新时间UTC'),
        },
    },
    'fn_model_budget_currency': {
        "table": ('统一预算币种与手工汇率配置', '预算币种表'),
        "columns": {
            'id': ('统一币种配置ID', '记录ID'),
            'usd_cny': ('1USD折合CNY金额，0未配置', '美元兑人民币汇率'),
            'source': ('管理员配置的汇率依据', '汇率依据'),
            'tenant_id': ('租户ID，当前单公司', '租户ID'),
            'lock_version': ('配置乐观锁版本', '版本号'),
            'modify_time_stamp': ('内部更新时间UTC', '更新时间UTC'),
        },
    },
    'fn_model_company_budget': {
        "table": ('公司共享月度预算规则，不代表已经实现用量预占与扣减', '公司预算表'),
        "columns": {
            'monthly_limit': ('每自然月公司共享金额上限，非预分配余额', '月度预算上限'),
            'tenant_id': ('租户ID，当前单公司', '租户ID'),
            'lock_version': ('配置乐观锁版本', '版本号'),
            'modify_time_stamp': ('内部更新时间UTC', '更新时间UTC'),
        },
    },
    'fn_model_grant_budget': {
        "table": ('审批同事务创建的个人授权预算规则，消耗账本后续接入', '模型授权预算表'),
        "columns": {
            'monthly_limit': ('获批月度金额上限，不是可用余额', '月度预算上限'),
            'tenant_id': ('租户ID，当前单公司', '租户ID'),
            'lock_version': ('配置乐观锁版本', '版本号'),
            'modify_time_stamp': ('内部更新时间UTC', '更新时间UTC'),
        },
    },
    'fn_model_price_rule': {
        "table": ('路由当前估算费率，调用时冻结价格版本及费率快照', '模型费率表'),
        "columns": {
            'route_id': ('绑定的不可变路由ID', '路由ID'),
            'input_per_million': ('每百万输入Token估算成本，含缓存保守口径', '每百万输入Token费率'),
            'output_per_million': ('每百万输出Token估算成本', '每百万输出Token费率'),
            'reserve_per_call': ('管理员确认的单次保守预占金额，不宣称严格费用上界', '单次预占金额'),
            'max_output_tokens': ('本路由员工调用最大输出Token数', '输出Token上限'),
            'tenant_id': ('租户ID，当前单公司', '租户ID'),
            'lock_version': ('配置乐观锁版本', '版本号'),
            'modify_time_stamp': ('内部更新时间UTC', '更新时间UTC'),
        },
    },
    'fn_model_quota_bucket': {
        "table": ('同一成本的四层约束视图，不相加为总成本；不随Key或授权轮换清零', '预算用量表'),
        "columns": {
            'subject_id': ('公司为0，部门为部门ID，其余为员工ID', '主体ID'),
            'product_id': ('仅层级4保存稳定逻辑模型ID，其余为0', '逻辑模型ID'),
            'period_start': ('上海自然月起点UTC', '账期开始时间UTC'),
            'reserved_amount': ('进行中及待核对预占，失败不自动退款', '预占金额'),
            'tenant_id': ('租户ID，当前单公司', '租户ID'),
            'lock_version': ('配置乐观锁版本', '版本号'),
            'modify_time_stamp': ('内部更新时间UTC', '更新时间UTC'),
        },
    },
    'fn_model_subject_budget': {
        "table": ('管理员显式配置部门和员工共享预算，缺失时拒绝新增调用', '部门员工预算表'),
        "columns": {
            'monthly_limit': ('跨模型自然月金额上限', '月度预算上限'),
            'tenant_id': ('租户ID，当前单公司', '租户ID'),
            'lock_version': ('配置乐观锁版本', '版本号'),
            'modify_time_stamp': ('内部更新时间UTC', '更新时间UTC'),
        },
    },
    'fn_model_usage_attempt': {
        "table": ('单次调用权威记录；每条只结算一次，不存聊天正文、厂商Key或个人Key', '模型调用计费表'),
        "columns": {
            'department_id': ('调用发起时部门快照', '部门ID快照'),
            'key_id': ('调用使用的Key ID', '密钥ID'),
            'grant_id': ('本次授权ID', '授权ID'),
            'route_id': ('固定授权路由ID', '路由ID'),
            'request_key': ('客户端必须提供的Idempotency-Key UUID', '调用幂等键'),
            'payload_digest': ('规范化请求摘要，不保存提示词或回答', '请求摘要'),
            'request_id': ('请求追踪标识', '请求追踪ID'),
            'status': ('1=待核对或进行中/2=已结算/3=人工核对完成', '状态：1=进行中或待核对/2=已结算/3=人工核对完成'),
            'period_start': ('绑定发起账期UTC', '账期开始时间UTC'),
            'cost_amount': ('结算估算成本或人工核对金额', '结算金额'),
            'source_currency': ('厂商原始币种：1=CNY/2=USD', '厂商计价币种：1=CNY/2=USD'),
            'source_reserved_amount': ('厂商币种原始冻结估算金额', '原币预占金额'),
            'source_cost_amount': ('厂商币种原始结算金额', '原币结算金额'),
            'prompt_tokens': ('厂商实际输入Token', '输入Token数'),
            'completion_tokens': ('厂商实际输出Token', '输出Token数'),
            'error_code': ('受控错误码，不保存上游正文', '错误码'),
            'price_snapshot': ('价格版本及计价口径快照', '费率快照'),
            'bucket_ids': ('本次四层预算桶ID，按固定层级顺序', '预算用量ID列表'),
            'tenant_id': ('租户ID，当前单公司', '租户ID'),
            'lock_version': ('配置乐观锁版本', '版本号'),
            'modify_time_stamp': ('内部更新时间UTC', '更新时间UTC'),
        },
    },
    'od_chat_conversation': {
        "table": ('员工私有会话，逻辑删除时同步清空正文', '会话表'),
        "columns": {
            'owner_user_id': ('归属员工ID，管理员和部门负责人不扩大正文权限', '所属用户ID'),
            'title': ('会话标题，首条用户输入本地截取', '会话标题'),
            'active_run_id': ('当前运行ID，0为无运行；同一会话串行', '当前执行ID'),
            'tenant_id': ('租户ID，当前单公司', '租户ID'),
            'lock_version': ('配置乐观锁版本', '版本号'),
            'modify_time_stamp': ('内部更新时间UTC', '更新时间UTC'),
        },
    },
    'od_chat_message': {
        "table": ('内部Chat消息；外部兼容API不写入此表', '会话消息表'),
        "columns": {
            'conversation_id': ('会话ID，逻辑关联', '会话ID'),
            'content': ('纯文本正文，不记录在日志；删除会话时清空', '消息内容'),
            'in_context': ('上下文有效：0=否/1=是；仅成功回答参与后续上下文', '参与上下文：0=否/1=是'),
            'tenant_id': ('租户ID，当前单公司', '租户ID'),
            'lock_version': ('配置乐观锁版本', '版本号'),
            'modify_time_stamp': ('内部更新时间UTC', '更新时间UTC'),
        },
    },
    'od_chat_run': {
        "table": ('Chat运行快照，SSE重连只订阅该运行；预算以调用账本为准', '会话执行表'),
        "columns": {
            'request_key': ('提交幂等UUID，重连不重调模型', '提交幂等键'),
            'payload_digest': ('提交参数SHA256摘要，防止幂等键复用', '请求摘要'),
            'user_message_id': ('本轮用户消息ID，重新生成复用该消息', '用户消息ID'),
            'assistant_message_id': ('本次助手消息ID，保留重新生成的历史版本', '助手消息ID'),
            'model': ('用户选择的逻辑模型编码', '逻辑模型编码'),
            'actual_model': ('本次实际厂商模型，不包含密钥', '实际模型编码'),
            'attempt_id': ('模型网关调用账本ID，预占前为0', '调用计费ID'),
            'error_code': ('公开错误码，不保存厂商错误正文', '错误码'),
            'error_message': ('受控错误说明', '错误说明'),
            'tenant_id': ('租户ID，当前单公司', '租户ID'),
            'lock_version': ('配置乐观锁版本', '版本号'),
            'modify_time_stamp': ('内部更新时间UTC', '更新时间UTC'),
        },
    },
    'od_mcp_call': {
        "table": ('工具调用状态与元数据；相同幂等键不重发，不缓存结果正文', 'MCP调用记录表'),
        "columns": {
            'department_id': ('调用时直属部门ID', '部门ID快照'),
            'arguments_digest': ('规范化参数摘要，不保存正文', '参数摘要'),
            'request_id': ('平台请求追踪ID', '请求追踪ID'),
            'error_code': ('受控错误码', '错误码'),
            'elapsed_ms': ('耗时毫秒', '耗时（毫秒）'),
            'result_bytes': ('结果字节数，仅统计不保存正文', '结果字节数'),
            'tenant_id': ('租户ID，当前单公司', '租户ID'),
            'lock_version': ('配置乐观锁版本', '版本号'),
            'modify_time_stamp': ('内部更新时间UTC', '更新时间UTC'),
        },
    },
    'od_model_application': {
        "table": ('员工模型使用申请，终态后不修改审批事实', '模型使用申请表'),
        "columns": {
            'applicant_id': ('服务端绑定的员工ID', '申请人ID'),
            'applicant_name': ('申请时员工显示名称快照', '申请人姓名快照'),
            'department_id': ('申请时部门快照，不参与个人额度身份', '部门ID快照'),
            'route_id': ('申请人已知悉的发布路由ID', '路由ID'),
            'estimated_usage': ('预计使用量说明，不作为Token硬额度', '预计使用量'),
            'pending_slot': ('0=占用待审批槽；终态为本申请ID', '待审批槽：0=占用/申请ID=释放'),
            'request_key': ('提交幂等键，规范UUID', '提交幂等键'),
            'tenant_id': ('租户ID，当前单公司', '租户ID'),
            'lock_version': ('配置乐观锁版本', '版本号'),
            'modify_time_stamp': ('内部更新时间UTC', '更新时间UTC'),
        },
    },
    'od_model_approval_decision': {
        "table": ('只追加的审批决定；授权撤销不覆盖审批事实', '模型审批记录表'),
        "columns": {
            'id': ('唯一终态审批决定ID', '审批记录ID'),
            'request_key': ('审批幂等键，规范UUID', '审批幂等键'),
            'payload': ('审批入参快照，用于同幂等键载荷一致性校验', '审批参数快照'),
            'tenant_id': ('租户ID，当前单公司', '租户ID'),
            'lock_version': ('配置乐观锁版本', '版本号'),
            'modify_time_stamp': ('内部更新时间UTC', '更新时间UTC'),
        },
    },
    'od_virtual_key_command': {
        "table": ('Key领取轮换幂等记录，重试不再次返回明文', '密钥操作记录表'),
        "columns": {
            'request_key': ('命令幂等键，规范UUID', '操作幂等键'),
            'key_id': ('本命令产生的Key ID', '密钥ID'),
            'payload': ('命令参数，不含秘密', '操作参数'),
            'tenant_id': ('租户ID，当前单公司', '租户ID'),
            'lock_version': ('配置乐观锁版本', '版本号'),
            'modify_time_stamp': ('内部更新时间UTC', '更新时间UTC'),
        },
    },
    'sys_audit': {
        "table": ('身份管理共享审计，tenant_id隔离；运行账号仅追加和查询，不删除历史', '身份管理审计表'),
        "columns": {
            'action': ('服务端操作码', '操作编码'),
            'target_id': ('被操作对象ID', '对象ID'),
            'details': ('状态和角色等变更，不保存密码或会话令牌', '变更详情'),
            'tenant_id': ('租户ID，当前单公司', '租户ID'),
            'modify_time_stamp': ('内部更新时间UTC', '更新时间UTC'),
        },
    },
    'sys_department': {
        "table": ('认证服务共享部门目录，按tenant_id隔离，不按owner隔离', '部门表'),
        "columns": {
            'name': ('部门名称，最多100字符', '部门名称'),
            'parent_id': ('上级部门ID，0=顶层或上级不可见', '上级部门ID'),
            'tenant_id': ('租户ID，当前单公司', '租户ID'),
            'modify_time_stamp': ('内部更新时间UTC', '更新时间UTC'),
        },
    },
    'sys_dict_item': {
        "table": ('公司共享字典选项，整数值稳定且不能原地修改，停用项保留历史含义', '字典数据表'),
        "columns": {
            'value': ('字典项数字值，0保留未设置', '字典值'),
            'tenant_id': ('租户ID，当前单公司', '租户ID'),
            'modify_time_stamp': ('内部更新时间UTC', '更新时间UTC'),
        },
    },
    'sys_dict_type': {
        "table": ('公司共享字典类型，不覆盖后端固定状态机', '字典类型表'),
        "columns": {
            'tenant_id': ('租户ID，当前单公司', '租户ID'),
            'modify_time_stamp': ('内部更新时间UTC', '更新时间UTC'),
        },
    },
    'sys_feishu_department': {
        "table": ('飞书部门到中台部门映射，允许同名部门', '飞书部门关联表'),
        "columns": {
            'tenant_key': ('飞书外部标识，区分大小写', '飞书企业标识'),
            'open_department_id': ('飞书外部标识，区分大小写', '飞书部门标识'),
            'parent_open_department_id': ('飞书上级部门标识，空值=尚未同步层级', '飞书上级部门标识'),
            'tenant_id': ('租户ID，当前单公司', '租户ID'),
            'modify_time_stamp': ('内部更新时间UTC', '更新时间UTC'),
        },
    },
    'sys_feishu_identity': {
        "table": ('国内飞书员工与中台身份关联，不保存飞书令牌或密码', '飞书用户关联表'),
        "columns": {
            'user_id': ('中台稳定员工ID', '员工ID'),
            'app_id': ('飞书外部标识，区分大小写', '飞书应用ID'),
            'tenant_key': ('飞书外部标识，区分大小写', '飞书企业标识'),
            'open_id': ('飞书外部标识，区分大小写', '飞书用户标识'),
            'tenant_id': ('租户ID，当前单公司', '租户ID'),
            'modify_time_stamp': ('内部更新时间UTC', '更新时间UTC'),
        },
    },
    'sys_mcp_audit': {
        "table": ('MCP管理及拒绝审计', 'MCP审计表'),
        "columns": {
            'action': ('登记、发现、发布、停用及调用拒绝动作', '操作编码'),
            'details': ('状态、版本等元数据，不含凭据或工具正文', '变更详情'),
            'tenant_id': ('租户ID，当前单公司', '租户ID'),
            'lock_version': ('配置乐观锁版本', '版本号'),
            'modify_time_stamp': ('内部更新时间UTC', '更新时间UTC'),
        },
    },
    'sys_menu': {
        "table": ('公司共享导航树，仅绑定已实现路由，不执行动态组件或脚本', '菜单表'),
        "columns": {
            'parent_id': ('父菜单ID，0为根目录', '父菜单ID'),
            'path': ('已实现的前端路由，目录为空', '路由地址'),
            'icon': ('白名单图标标识', '菜单图标'),
            'sort_order': ('同级显示顺序', '显示顺序'),
            'tenant_id': ('租户ID，当前单公司', '租户ID'),
            'modify_time_stamp': ('内部更新时间UTC', '更新时间UTC'),
        },
    },
    'sys_model_access_audit': {
        "table": ('平台模型使用管理审计，只追加，不修改历史事件', '模型使用审计表'),
        "columns": {
            'action': ('发布、申请、审批、预算或撤权操作', '操作编码'),
            'request_id': ('HTTP追踪ID', '请求追踪ID'),
            'details': ('变更元数据，不包含密钥或聊天正文', '变更详情'),
            'tenant_id': ('租户ID，当前单公司', '租户ID'),
            'lock_version': ('配置乐观锁版本', '版本号'),
            'modify_time_stamp': ('内部更新时间UTC', '更新时间UTC'),
        },
    },
    'sys_model_config_audit': {
        "table": ('平台公司共享模型配置审计，运行账号仅追加和查询', '模型配置审计表'),
        "columns": {
            'resource_id': ('资源ID，0=厂商级操作', '资源ID'),
            'action': ('配置操作码，不包含凭据', '操作编码'),
            'details': ('配置变更元数据，不记录明文密钥、密文或生成正文', '变更详情'),
            'tenant_id': ('租户ID，当前单公司', '租户ID'),
            'lock_version': ('配置乐观锁版本', '版本号'),
            'modify_time_stamp': ('内部更新时间UTC', '更新时间UTC'),
        },
    },
    'sys_role': {
        "table": ('认证服务共享内置角色，动作由版本化策略定义，不接受前端自定义权限', '角色表'),
        "columns": {
            'id': ('角色：1=员工/2=部门负责人/3=资源管理员/4=平台管理员/5=审计员', '角色ID'),
            'name': ('内置角色名称', '角色名称'),
            'tenant_id': ('租户ID，当前单公司', '租户ID'),
            'modify_time_stamp': ('内部更新时间UTC', '更新时间UTC'),
        },
    },
    'sys_role_menu': {
        "table": ('共享角色菜单授权，逻辑删除后可重新启用，不代表业务操作授权', '角色菜单表'),
        "columns": {
            'tenant_id': ('租户ID，当前单公司', '租户ID'),
            'modify_time_stamp': ('内部更新时间UTC', '更新时间UTC'),
        },
    },
    'sys_role_permission': {
        "table": ('共享角色操作授权，不接收任意权限码，平台管理操作保留内置管理员边界', '角色权限表'),
        "columns": {
            'permission': ('已实现的服务端操作权限码', '权限编码'),
            'tenant_id': ('租户ID，当前单公司', '租户ID'),
            'modify_time_stamp': ('内部更新时间UTC', '更新时间UTC'),
        },
    },
    'sys_user': {
        "table": ('平台员工共享身份，由认证服务维护，不按业务owner隔离', '用户表'),
        "columns": {
            'id': ('稳定员工ID', '员工ID'),
            'username': ('本地账号，小写ASCII，最多64字符', '账号'),
            'display_name': ('员工显示名称', '姓名'),
            'status': ('账号状态：0=停用/1=启用', '账号状态：0=停用/1=启用/2=飞书未激活'),
            'admin': ('本地账号管理员：0=否/1=是，后续迁移至角色', '管理员：0=否/1=是'),
            'department_id': ('当前部门ID，0=未分配', '部门ID'),
            'session_version': ('统一会话版本，权限或部门变化后递增', '会话版本'),
            'tenant_id': ('租户ID，当前单公司', '租户ID'),
            'modify_time_stamp': ('内部更新时间UTC', '更新时间UTC'),
        },
    },
    'sys_user_business_binding': {
        "table": ('中台用户业务数据授权；共享权限配置按中台租户隔离，不属于单个货主', '用户业务账号绑定表'),
        "columns": {
            'source_digest': ('业务库目标摘要，切换数据源后原授权不自动生效', '数据源摘要'),
            'owners': ('授权货主的业务租户ID及货主ID', '货主授权列表'),
            'warehouses': ('授权仓库的业务租户ID及仓库ID', '仓库授权列表'),
            'business_user_id': ('绑定的WMS用户ID，0表示未绑定', '业务用户ID'),
            'business_tenant_id': ('绑定用户的业务租户ID', '业务租户ID'),
            'business_system': ('业务权限系统WMS或AMS', '业务系统'),
            'tenant_id': ('中台租户ID，当前单公司', '租户ID'),
            'lock_version': ('配置乐观锁版本', '版本号'),
            'modify_time_stamp': ('内部更新时间UTC', '更新时间UTC'),
        },
    },
    'sys_user_credential': {
        "table": ('本地登录凭据，由认证服务维护，与第三方身份绑定分离', '用户凭据表'),
        "columns": {
            'user_id': ('稳定员工ID', '员工ID'),
            'password_hash': ('Argon2id PHC摘要，禁止返回客户端', '密码摘要'),
            'session_version': ('改密或重置后递增使旧会话失效', '凭据会话版本'),
            'tenant_id': ('租户ID，当前单公司', '租户ID'),
            'modify_time_stamp': ('内部更新时间UTC', '更新时间UTC'),
        },
    },
    'sys_user_department': {
        "table": ('共享员工部门目录，不授予部门数据权限，无物理外键', '用户部门表'),
        "columns": {
            'user_id': ('中台稳定员工ID', '员工ID'),
            'tenant_id': ('租户ID，当前单公司', '租户ID'),
            'modify_time_stamp': ('内部更新时间UTC', '更新时间UTC'),
        },
    },
    'sys_user_managed_department': {
        "table": ('共享身份部门范围，不因负责人本人的部门归属自动扩大权限', '用户管理部门表'),
        "columns": {
            'department_id': ('明确授权的部门ID，不隐含下级部门', '管理部门ID'),
            'tenant_id': ('租户ID，当前单公司', '租户ID'),
            'modify_time_stamp': ('内部更新时间UTC', '更新时间UTC'),
        },
    },
    'sys_user_role': {
        "table": ('共享身份授权关系，变更历史记入auth_audit', '用户角色表'),
        "columns": {
            'role_id': ('内置角色ID', '角色ID'),
            'tenant_id': ('租户ID，当前单公司', '租户ID'),
            'modify_time_stamp': ('内部更新时间UTC', '更新时间UTC'),
        },
    },
}

# 沿用SHOW CREATE TABLE中的列定义，仅替换COMMENT，保留类型、默认值及更新时间属性
COLUMN_COMMENT = re.compile(r" COMMENT '(?:[^'\\]|\\.|'')*'")


def update_comments(position: int) -> None:
    connection = op.get_bind()
    for name, change in COMMENT_CHANGES.items():
        ddl = connection.exec_driver_sql(f"SHOW CREATE TABLE `{name}`").one()[1]
        definitions = {line.strip().split("`", 2)[1]: line.strip().removesuffix(",")
                       for line in ddl.splitlines() if line.startswith("  `")}
        literal = lambda value: str(sa.literal(value).compile(
            dialect=connection.dialect, compile_kwargs={"literal_binds": True}))
        clauses = ["COMMENT = " + literal(change["table"][position])]
        for column, comments in change["columns"].items():
            definition, count = COLUMN_COMMENT.subn(
                lambda match: " COMMENT " + literal(comments[position]), definitions[column], count=1)
            if count != 1:
                raise RuntimeError(f"字段注释不存在：{name}.{column}")
            clauses.append("MODIFY COLUMN " + definition)
        connection.exec_driver_sql(f"ALTER TABLE `{name}` " + ", ".join(clauses))


def upgrade() -> None:
    update_comments(1)


def downgrade() -> None:
    update_comments(0)

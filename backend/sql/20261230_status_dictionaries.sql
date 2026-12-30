-- 仅补齐缺少的内置类型和选项，保留管理员配置。数字值固定，备注标识业务原值。
START TRANSACTION;

INSERT INTO sys_dict_type (id, tenant_id, code, name, remark, create_user_name, modify_user_name)
SELECT UUID_SHORT(), 0, d.code, d.name, '内置显示字典，数字值绑定业务原值', 'platform', 'platform'
FROM (
    SELECT 'common_status' AS code, '通用启停状态' AS name
    UNION ALL SELECT 'model_connection' AS code, '模型连接状态' AS name
    UNION ALL SELECT 'model_release' AS code, '逻辑模型状态' AS name
    UNION ALL SELECT 'model_application' AS code, '模型申请状态' AS name
    UNION ALL SELECT 'model_grant' AS code, '模型授权状态' AS name
    UNION ALL SELECT 'employee_key_status' AS code, '员工密钥状态' AS name
    UNION ALL SELECT 'mcp_call_status' AS code, 'MCP 调用状态' AS name
    UNION ALL SELECT 'mcp_call_source' AS code, 'MCP 调用来源' AS name
    UNION ALL SELECT 'skill_status' AS code, 'Skill 状态' AS name
    UNION ALL SELECT 'skill_action' AS code, 'Skill 操作类型' AS name
    UNION ALL SELECT 'agent_status' AS code, 'Agent 状态' AS name
    UNION ALL SELECT 'agent_action_status' AS code, 'Agent 写操作审批状态' AS name
    UNION ALL SELECT 'chat_run_status' AS code, 'Chat 运行状态' AS name
) d
WHERE NOT EXISTS (SELECT 1 FROM sys_dict_type t WHERE t.tenant_id=0 AND t.code=d.code);

INSERT INTO sys_dict_item (id, tenant_id, type_id, value, label, sort_order, remark, create_user_name, modify_user_name)
SELECT UUID_SHORT(), 0, t.id, d.num, d.label, d.num * 10, CONCAT('业务原值 ', d.raw_code), 'platform', 'platform'
FROM (
    SELECT 'common_status' AS code, 1 AS num, '1' AS raw_code, '启用' AS label
    UNION ALL SELECT 'common_status' AS code, 2 AS num, '0' AS raw_code, '停用' AS label
    UNION ALL SELECT 'model_connection' AS code, 1 AS num, 'connected' AS raw_code, '已验证' AS label
    UNION ALL SELECT 'model_connection' AS code, 2 AS num, 'unverified' AS raw_code, '凭据待验证' AS label
    UNION ALL SELECT 'model_connection' AS code, 3 AS num, 'not_configured' AS raw_code, '未配置' AS label
    UNION ALL SELECT 'model_connection' AS code, 4 AS num, 'auth_failed' AS raw_code, '鉴权失败' AS label
    UNION ALL SELECT 'model_connection' AS code, 5 AS num, 'unavailable' AS raw_code, '请求异常' AS label
    UNION ALL SELECT 'model_connection' AS code, 6 AS num, 'disabled' AS raw_code, '已停用' AS label
    UNION ALL SELECT 'model_release' AS code, 1 AS num, 'published' AS raw_code, '已发布' AS label
    UNION ALL SELECT 'model_release' AS code, 2 AS num, 'disabled' AS raw_code, '已停用' AS label
    UNION ALL SELECT 'model_release' AS code, 3 AS num, 'unavailable' AS raw_code, '部署不可用' AS label
    UNION ALL SELECT 'model_application' AS code, 1 AS num, 'pending' AS raw_code, '待审批' AS label
    UNION ALL SELECT 'model_application' AS code, 2 AS num, 'approved' AS raw_code, '审批通过' AS label
    UNION ALL SELECT 'model_application' AS code, 3 AS num, 'rejected' AS raw_code, '已驳回' AS label
    UNION ALL SELECT 'model_application' AS code, 4 AS num, 'cancelled' AS raw_code, '已撤回' AS label
    UNION ALL SELECT 'model_grant' AS code, 1 AS num, 'active' AS raw_code, '授权有效' AS label
    UNION ALL SELECT 'model_grant' AS code, 2 AS num, 'revoked' AS raw_code, '已撤销' AS label
    UNION ALL SELECT 'model_grant' AS code, 3 AS num, 'expired' AS raw_code, '已过期' AS label
    UNION ALL SELECT 'model_grant' AS code, 4 AS num, 'suspended' AS raw_code, '已暂停' AS label
    UNION ALL SELECT 'employee_key_status' AS code, 1 AS num, 'active' AS raw_code, '有效' AS label
    UNION ALL SELECT 'employee_key_status' AS code, 2 AS num, 'revoked' AS raw_code, '已撤销' AS label
    UNION ALL SELECT 'employee_key_status' AS code, 3 AS num, 'expired' AS raw_code, '已过期' AS label
    UNION ALL SELECT 'mcp_call_status' AS code, 1 AS num, '1' AS raw_code, '执行中' AS label
    UNION ALL SELECT 'mcp_call_status' AS code, 2 AS num, '2' AS raw_code, '成功' AS label
    UNION ALL SELECT 'mcp_call_status' AS code, 3 AS num, '3' AS raw_code, '空结果' AS label
    UNION ALL SELECT 'mcp_call_status' AS code, 4 AS num, '4' AS raw_code, '拒绝' AS label
    UNION ALL SELECT 'mcp_call_status' AS code, 5 AS num, '5' AS raw_code, '超时' AS label
    UNION ALL SELECT 'mcp_call_status' AS code, 6 AS num, '6' AS raw_code, '上游失败' AS label
    UNION ALL SELECT 'mcp_call_status' AS code, 7 AS num, '7' AS raw_code, '契约异常' AS label
    UNION ALL SELECT 'mcp_call_status' AS code, 8 AS num, '8' AS raw_code, '中断，状态未知' AS label
    UNION ALL SELECT 'mcp_call_source' AS code, 1 AS num, 'manual' AS raw_code, '外部手动调用' AS label
    UNION ALL SELECT 'mcp_call_source' AS code, 2 AS num, 'chat' AS raw_code, 'Chat' AS label
    UNION ALL SELECT 'mcp_call_source' AS code, 3 AS num, 'agent' AS raw_code, 'Agent' AS label
    UNION ALL SELECT 'mcp_call_source' AS code, 4 AS num, 'direct' AS raw_code, '业务接口' AS label
    UNION ALL SELECT 'mcp_call_source' AS code, 5 AS num, 'history' AS raw_code, '历史业务调用' AS label
    UNION ALL SELECT 'skill_status' AS code, 1 AS num, '1' AS raw_code, '已发布' AS label
    UNION ALL SELECT 'skill_status' AS code, 2 AS num, '2' AS raw_code, '已停用' AS label
    UNION ALL SELECT 'skill_status' AS code, 3 AS num, '0' AS raw_code, '草稿' AS label
    UNION ALL SELECT 'skill_status' AS code, 4 AS num, 'pending' AS raw_code, '待发布' AS label
    UNION ALL SELECT 'skill_action' AS code, 1 AS num, 'skill:create' AS raw_code, '创建' AS label
    UNION ALL SELECT 'skill_action' AS code, 2 AS num, 'skill:edit' AS raw_code, '编辑草稿' AS label
    UNION ALL SELECT 'skill_action' AS code, 3 AS num, 'skill:publish' AS raw_code, '发布' AS label
    UNION ALL SELECT 'skill_action' AS code, 4 AS num, 'skill:disable' AS raw_code, '停用' AS label
    UNION ALL SELECT 'skill_action' AS code, 5 AS num, 'skill:delete' AS raw_code, '删除' AS label
    UNION ALL SELECT 'skill_action' AS code, 6 AS num, 'skill:roles' AS raw_code, '角色授权' AS label
    UNION ALL SELECT 'agent_status' AS code, 1 AS num, '1' AS raw_code, '已发布' AS label
    UNION ALL SELECT 'agent_status' AS code, 2 AS num, '2' AS raw_code, '已停用' AS label
    UNION ALL SELECT 'agent_status' AS code, 3 AS num, '0' AS raw_code, '草稿' AS label
    UNION ALL SELECT 'agent_action_status' AS code, 1 AS num, '1' AS raw_code, '待审批' AS label
    UNION ALL SELECT 'agent_action_status' AS code, 2 AS num, '2' AS raw_code, '已批准待执行' AS label
    UNION ALL SELECT 'agent_action_status' AS code, 3 AS num, '3' AS raw_code, '已拒绝' AS label
    UNION ALL SELECT 'agent_action_status' AS code, 4 AS num, '4' AS raw_code, '已失效' AS label
    UNION ALL SELECT 'agent_action_status' AS code, 5 AS num, '5' AS raw_code, '已核验成功' AS label
    UNION ALL SELECT 'agent_action_status' AS code, 6 AS num, '6' AS raw_code, '结果核验中' AS label
    UNION ALL SELECT 'chat_run_status' AS code, 1 AS num, 'created' AS raw_code, '准备中' AS label
    UNION ALL SELECT 'chat_run_status' AS code, 2 AS num, 'running' AS raw_code, '生成中' AS label
    UNION ALL SELECT 'chat_run_status' AS code, 3 AS num, 'succeeded' AS raw_code, '已完成' AS label
    UNION ALL SELECT 'chat_run_status' AS code, 4 AS num, 'failed' AS raw_code, '失败' AS label
    UNION ALL SELECT 'chat_run_status' AS code, 5 AS num, 'cancelled' AS raw_code, '已停止' AS label
    UNION ALL SELECT 'chat_run_status' AS code, 6 AS num, 'interrupted' AS raw_code, '已中断' AS label
) d
JOIN sys_dict_type t ON t.tenant_id=0 AND t.code=d.code AND t.is_deleted=0
WHERE NOT EXISTS (SELECT 1 FROM sys_dict_item i WHERE i.tenant_id=0 AND i.type_id=t.id AND i.value=d.num);

COMMIT;

-- 0025权限治理：保留既有授权，新增权限表及新字段的最小授权。
GRANT SELECT, INSERT, UPDATE ON `blm_ai_platform`.`fd_user_permission` TO 'blmai_auth'@'localhost';
GRANT SELECT, INSERT, UPDATE ON `blm_ai_platform`.`fd_permission_resource` TO 'blmai_auth'@'localhost';
GRANT SELECT, INSERT, UPDATE ON `blm_ai_platform`.`fd_resource_access` TO 'blmai_auth'@'localhost';
GRANT SELECT, INSERT, UPDATE ON `blm_ai_platform`.`fd_admin_delegation` TO 'blmai_auth'@'localhost';
GRANT SELECT, INSERT, UPDATE ON `blm_ai_platform`.`od_access_approval` TO 'blmai_auth'@'localhost';
GRANT SELECT, INSERT, UPDATE ON `blm_ai_platform`.`fd_access_group` TO 'blmai_auth'@'localhost';
GRANT SELECT, INSERT, UPDATE ON `blm_ai_platform`.`fd_client_application` TO 'blmai_auth'@'localhost';
GRANT SELECT, INSERT, UPDATE ON `blm_ai_platform`.`fd_connector` TO 'blmai_auth'@'localhost';
GRANT SELECT, INSERT, UPDATE ON `blm_ai_platform`.`fd_log_access_scope` TO 'blmai_auth'@'localhost';
GRANT SELECT, INSERT ON `blm_ai_platform`.`sys_permission_log` TO 'blmai_auth'@'localhost';
GRANT UPDATE ON `blm_ai_platform`.`sys_user_role` TO 'blmai_auth'@'localhost';
GRANT SELECT (id,name,tenant_id,is_deleted,create_user_id) ON `blm_ai_platform`.`fd_mcp_server` TO 'blmai_auth'@'localhost';
GRANT SELECT (id,name,tenant_id,is_deleted) ON `blm_ai_platform`.`fd_mcp_tool_version` TO 'blmai_auth'@'localhost';
GRANT SELECT ON `blm_ai_platform`.`fd_client_application` TO 'blmai_platform'@'localhost';
GRANT SELECT, INSERT, UPDATE ON `blm_ai_platform`.`fn_key_budget` TO 'blmai_platform'@'localhost';

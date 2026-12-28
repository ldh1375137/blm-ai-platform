-- 0029迁移后执行；不创建账号、不修改密码。正式执行须另行授权。
GRANT SELECT, INSERT, UPDATE ON `blm_ai_platform`.`fd_agent` TO 'blmai_platform'@'localhost';
GRANT SELECT, INSERT ON `blm_ai_platform`.`fd_agent_version` TO 'blmai_platform'@'localhost';
GRANT SELECT, INSERT ON `blm_ai_platform`.`sys_agent_audit` TO 'blmai_platform'@'localhost';
GRANT SELECT (id,name,tenant_id,is_deleted,create_user_id) ON `blm_ai_platform`.`fd_agent` TO 'blmai_auth'@'localhost';

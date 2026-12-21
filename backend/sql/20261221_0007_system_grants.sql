-- 系统模块授权，仅数据库管理员执行；不授予删除或DDL权限
GRANT SELECT, INSERT, UPDATE ON blm_ai_platform.auth_role TO 'blmai_auth'@'localhost';
GRANT SELECT, INSERT, UPDATE ON blm_ai_platform.fd_system_menu TO 'blmai_auth'@'localhost';
GRANT SELECT, INSERT, UPDATE ON blm_ai_platform.fd_system_role_menu TO 'blmai_auth'@'localhost';
GRANT SELECT, INSERT, UPDATE ON blm_ai_platform.fd_system_role_permission TO 'blmai_auth'@'localhost';
GRANT SELECT, INSERT, UPDATE ON blm_ai_platform.fd_system_dict_type TO 'blmai_auth'@'localhost';
GRANT SELECT, INSERT, UPDATE ON blm_ai_platform.fd_system_dict_item TO 'blmai_auth'@'localhost';

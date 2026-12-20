-- 仅在获得本机 blm_ai_platform 写入授权后由具备 GRANT OPTION 的运维账号执行
-- 先完成 20261220_0003 迁移，运行服务仍不使用 root 或迁移账号
GRANT SELECT, INSERT, UPDATE ON blm_ai_platform.auth_department TO 'blmai_auth'@'localhost';
GRANT SELECT ON blm_ai_platform.auth_role TO 'blmai_auth'@'localhost';
-- MySQL锁定读取另需写权限，仅开放无授权语义的角色名称列，不允许更改角色ID
GRANT UPDATE (name) ON blm_ai_platform.auth_role TO 'blmai_auth'@'localhost';
GRANT SELECT, INSERT, DELETE ON blm_ai_platform.auth_user_role TO 'blmai_auth'@'localhost';
GRANT SELECT, INSERT, DELETE ON blm_ai_platform.auth_managed_department TO 'blmai_auth'@'localhost';
GRANT SELECT, INSERT ON blm_ai_platform.auth_audit TO 'blmai_auth'@'localhost';

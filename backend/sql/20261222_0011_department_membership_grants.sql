-- 完成0011迁移后授予认证服务维护共享员工部门目录的权限
GRANT SELECT, INSERT, UPDATE, DELETE ON blm_ai_platform.auth_user_department TO 'blmai_auth'@'localhost';

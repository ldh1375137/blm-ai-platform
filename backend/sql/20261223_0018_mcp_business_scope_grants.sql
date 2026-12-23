-- 只作用于本机中台库，先执行0018迁移，再由授权管理员执行
-- 业务库不执行DDL、GRANT或任何数据写入
GRANT SELECT, INSERT, UPDATE ON blm_ai_platform.fd_mcp_business_scope TO 'blmai_mcp'@'localhost';

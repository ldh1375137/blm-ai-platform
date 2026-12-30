GRANT SELECT, INSERT, UPDATE, DELETE ON blm_ai_platform.sys_user_business_credential TO 'blmai_mcp'@'localhost';
GRANT SELECT (id, status, tenant_id, is_deleted) ON blm_ai_platform.sys_user TO 'blmai_mcp'@'localhost';

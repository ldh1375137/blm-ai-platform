GRANT SELECT,INSERT,DELETE ON blm_ai_platform.fd_role_ai_resource TO 'blmai_auth'@'localhost';
GRANT SELECT(id,name,tenant_id,is_deleted) ON blm_ai_platform.fd_model_product TO 'blmai_auth'@'localhost';
GRANT SELECT(id,name,tenant_id,is_deleted) ON blm_ai_platform.fd_skill TO 'blmai_auth'@'localhost';
GRANT SELECT(id,name,tenant_id,is_deleted) ON blm_ai_platform.fd_agent TO 'blmai_auth'@'localhost';
GRANT SELECT(id,name,tenant_id,is_deleted) ON blm_ai_platform.fd_mcp_server TO 'blmai_auth'@'localhost';
GRANT SELECT(id,name,tenant_id,is_deleted,server_id) ON blm_ai_platform.fd_mcp_tool_version TO 'blmai_auth'@'localhost';

-- 仅迁移管理员执行；先执行Alembic 0017，再授予MCP运行账号最小权限。
-- 平台与认证运行账号不读取MCP业务表；不执行远程工具调用。
GRANT SELECT, INSERT, UPDATE ON blm_ai_platform.fd_mcp_server TO 'blmai_mcp'@'localhost';
GRANT SELECT, INSERT, UPDATE ON blm_ai_platform.fd_mcp_tool_version TO 'blmai_mcp'@'localhost';
GRANT SELECT, INSERT, UPDATE ON blm_ai_platform.od_mcp_call TO 'blmai_mcp'@'localhost';
GRANT SELECT, INSERT ON blm_ai_platform.od_mcp_audit TO 'blmai_mcp'@'localhost';

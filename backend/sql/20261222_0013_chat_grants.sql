-- 仅迁移管理员执行；先执行Alembic 0013，再授予平台运行账号最小权限。
-- 不授予认证服务Chat正文访问权限，不执行收费调用。
GRANT SELECT, INSERT, UPDATE ON blm_ai_platform.od_chat_conversation TO 'blmai_platform'@'localhost';
GRANT SELECT, INSERT, UPDATE ON blm_ai_platform.od_chat_message TO 'blmai_platform'@'localhost';
GRANT SELECT, INSERT, UPDATE ON blm_ai_platform.od_chat_run TO 'blmai_platform'@'localhost';

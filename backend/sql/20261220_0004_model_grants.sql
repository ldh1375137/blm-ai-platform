-- 只在本机blm_ai_platform模型表迁移后由运维账号执行，运行账号不获得DDL权限
GRANT SELECT, INSERT, UPDATE ON blm_ai_platform.fd_model_provider TO 'blmai_platform'@'localhost';
GRANT SELECT, INSERT, UPDATE ON blm_ai_platform.fd_model_credential TO 'blmai_platform'@'localhost';
GRANT SELECT, INSERT, UPDATE ON blm_ai_platform.fd_model_resource TO 'blmai_platform'@'localhost';
GRANT SELECT, INSERT ON blm_ai_platform.ex_model_config_audit TO 'blmai_platform'@'localhost';

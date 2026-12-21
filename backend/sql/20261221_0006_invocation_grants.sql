-- 仅迁移管理员执行；平台运行账号不持有认证账号表权限
GRANT SELECT, INSERT, UPDATE ON blm_ai_platform.fd_virtual_key_account TO 'blmai_platform'@'localhost';
GRANT SELECT, INSERT, UPDATE ON blm_ai_platform.fd_virtual_key TO 'blmai_platform'@'localhost';
GRANT SELECT, INSERT ON blm_ai_platform.od_virtual_key_command TO 'blmai_platform'@'localhost';
GRANT SELECT, INSERT, UPDATE ON blm_ai_platform.fn_model_price_rule TO 'blmai_platform'@'localhost';
GRANT SELECT, INSERT, UPDATE ON blm_ai_platform.fn_model_subject_budget TO 'blmai_platform'@'localhost';
GRANT SELECT, INSERT, UPDATE ON blm_ai_platform.fn_model_quota_bucket TO 'blmai_platform'@'localhost';
GRANT SELECT, INSERT, UPDATE ON blm_ai_platform.od_model_usage_attempt TO 'blmai_platform'@'localhost';

-- 仅在本地迁移20261221_0005后由运维账号执行；不授予DDL、DELETE或跨服务账号表读取权限
GRANT SELECT, INSERT, UPDATE ON blm_ai_platform.fd_model_product TO 'blmai_platform'@'localhost';
GRANT SELECT, INSERT, UPDATE ON blm_ai_platform.fd_model_route TO 'blmai_platform'@'localhost';
GRANT SELECT, INSERT, UPDATE ON blm_ai_platform.fn_model_company_budget TO 'blmai_platform'@'localhost';
GRANT SELECT, INSERT, UPDATE ON blm_ai_platform.od_model_application TO 'blmai_platform'@'localhost';
GRANT SELECT, INSERT, UPDATE ON blm_ai_platform.fd_model_grant TO 'blmai_platform'@'localhost';
GRANT SELECT, INSERT, UPDATE ON blm_ai_platform.fn_model_grant_budget TO 'blmai_platform'@'localhost';
GRANT SELECT, INSERT ON blm_ai_platform.od_model_approval_decision TO 'blmai_platform'@'localhost';
GRANT SELECT, INSERT ON blm_ai_platform.ex_model_access_audit TO 'blmai_platform'@'localhost';

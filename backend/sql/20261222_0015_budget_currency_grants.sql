-- 先完成0015迁移，再给平台运行账号授予统一预算配置表的最小权限
GRANT SELECT, INSERT, UPDATE ON blm_ai_platform.fn_model_budget_currency TO 'blmai_platform'@'localhost';

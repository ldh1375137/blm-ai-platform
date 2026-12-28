-- 完成0031迁移后按环境单独授权；不创建账号或启用沙箱，不授予检查点读取权限
GRANT UPDATE (cancel_requested,modify_user_id,modify_user_name,modify_date) ON `blm_ai_platform`.`od_agent_run` TO 'blmai_platform'@'localhost';
GRANT SELECT ON `blm_ai_platform`.`od_agent_step` TO 'blmai_platform'@'localhost';

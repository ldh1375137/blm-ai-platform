-- 独立 worker 账号已准备并完成0031迁移后执行；不授予平台网关读取检查点内容的权限。
GRANT SELECT, INSERT ON `blm_ai_platform`.`od_agent_checkpoint` TO 'blmai_agent_worker'@'localhost';
GRANT SELECT, INSERT, UPDATE ON `blm_ai_platform`.`od_agent_pending_write` TO 'blmai_agent_worker'@'localhost';
GRANT SELECT, INSERT ON `blm_ai_platform`.`od_agent_step` TO 'blmai_agent_worker'@'localhost';

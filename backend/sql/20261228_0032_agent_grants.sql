-- 0032迁移后执行；worker仍不读取用户表、厂商凭据或业务授权令牌
GRANT SELECT, INSERT, UPDATE ON `blm_ai_platform`.`od_agent_operation` TO 'blmai_platform'@'localhost';
GRANT SELECT, INSERT, UPDATE ON `blm_ai_platform`.`od_agent_action` TO 'blmai_platform'@'localhost';
GRANT SELECT, INSERT ON `blm_ai_platform`.`od_agent_sandbox_receipt` TO 'blmai_platform'@'localhost';
GRANT SELECT, INSERT ON `blm_ai_platform`.`fd_agent_eval_suite` TO 'blmai_platform'@'localhost';
GRANT SELECT, INSERT, UPDATE ON `blm_ai_platform`.`od_agent_evaluation` TO 'blmai_platform'@'localhost';
GRANT UPDATE (status,error_code,deadline_at,fence_token,budget_subject_id) ON `blm_ai_platform`.`od_agent_run` TO 'blmai_platform'@'localhost';
GRANT UPDATE (status,retry_count,lock_version,next_attempt_at) ON `blm_ai_platform`.`od_agent_outbox` TO 'blmai_platform'@'localhost';

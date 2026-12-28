-- 0030迁移和worker账号准备完成后按环境执行；本文件不创建账号，不开放正式运行入口。
GRANT SELECT, INSERT ON `blm_ai_platform`.`od_agent_run` TO 'blmai_platform'@'localhost';
GRANT UPDATE (event_sequence,lock_version) ON `blm_ai_platform`.`od_agent_run` TO 'blmai_platform'@'localhost';
GRANT SELECT, INSERT ON `blm_ai_platform`.`od_agent_event` TO 'blmai_platform'@'localhost';
GRANT SELECT, INSERT ON `blm_ai_platform`.`od_agent_outbox` TO 'blmai_platform'@'localhost';
GRANT SELECT ON `blm_ai_platform`.`alembic_version` TO 'blmai_agent_worker'@'localhost';
GRANT SELECT ON `blm_ai_platform`.`fd_agent` TO 'blmai_agent_worker'@'localhost';
GRANT SELECT ON `blm_ai_platform`.`fd_agent_version` TO 'blmai_agent_worker'@'localhost';
GRANT SELECT, UPDATE ON `blm_ai_platform`.`od_agent_run` TO 'blmai_agent_worker'@'localhost';
GRANT SELECT, INSERT ON `blm_ai_platform`.`od_agent_event` TO 'blmai_agent_worker'@'localhost';
GRANT SELECT, UPDATE ON `blm_ai_platform`.`od_agent_outbox` TO 'blmai_agent_worker'@'localhost';

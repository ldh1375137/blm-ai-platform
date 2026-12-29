-- 0033 迁移完成后授予平台网关会话反馈权限
GRANT SELECT, INSERT, UPDATE ON `blm_ai_platform`.`od_chat_feedback` TO 'blmai_platform'@'localhost';

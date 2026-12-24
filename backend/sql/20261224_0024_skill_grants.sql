-- 完成0024迁移后由运维执行；仅平台服务访问Skill表，不授予认证表读取权限
-- 本脚本不创建账号、不修改密码；库名和账号沿用当前本机部署约定
GRANT SELECT, INSERT, UPDATE ON `blm_ai_platform`.`fd_skill` TO 'blmai_platform'@'localhost';
GRANT SELECT, INSERT ON `blm_ai_platform`.`fd_skill_version` TO 'blmai_platform'@'localhost';
GRANT SELECT, INSERT, UPDATE ON `blm_ai_platform`.`fd_skill_role` TO 'blmai_platform'@'localhost';
GRANT SELECT, INSERT ON `blm_ai_platform`.`sys_skill_audit` TO 'blmai_platform'@'localhost';

-- 飞书身份映射，仅由数据库管理员在完成0008迁移后执行
GRANT SELECT, INSERT, UPDATE ON blm_ai_platform.auth_feishu_identity TO 'blmai_auth'@'localhost';
GRANT SELECT, INSERT, UPDATE ON blm_ai_platform.auth_feishu_department TO 'blmai_auth'@'localhost';

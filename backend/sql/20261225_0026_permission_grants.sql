-- 多来源权限与模型访问组的增量最小授权。
GRANT SELECT ON `blm_ai_platform`.`fd_access_group` TO 'blmai_platform'@'localhost';
GRANT SELECT (id,tenant_id,is_deleted,status) ON `blm_ai_platform`.`fd_model_product` TO 'blmai_auth'@'localhost';

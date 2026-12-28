-- 保留菜单ID、路由及角色授权，将内部模型排在预算配置之后
UPDATE sys_menu SET parent_id=20,name='内部模型',sort_order=26,
    modify_date=UTC_TIMESTAMP(),modify_user_name='menu-config',lock_version=lock_version+1
WHERE tenant_id=0 AND id=102 AND path='/model-catalog' AND is_deleted=0
    AND (parent_id<>20 OR name<>'内部模型' OR sort_order<>26);

-- 欢迎页为公共登录首页，业务模块仍沿用原角色菜单、能力及对象授权
START TRANSACTION;
UPDATE sys_menu SET parent_id=0,name='欢迎页',sort_order=1,
    modify_date=UTC_TIMESTAMP(),modify_user_name='menu-config',lock_version=lock_version+1
WHERE tenant_id=0 AND id=101 AND path='/' AND is_deleted=0
    AND (parent_id<>0 OR name<>'欢迎页' OR sort_order<>1);
UPDATE sys_menu SET parent_id=0,sort_order=2,
    modify_date=UTC_TIMESTAMP(),modify_user_name='menu-config',lock_version=lock_version+1
WHERE tenant_id=0 AND id=105 AND path='/chat' AND is_deleted=0
    AND (parent_id<>0 OR sort_order<>2);
UPDATE sys_menu SET status=0,visible=0,
    modify_date=UTC_TIMESTAMP(),modify_user_name='menu-config',lock_version=lock_version+1
WHERE tenant_id=0 AND id=10 AND kind=1 AND is_deleted=0 AND (status<>0 OR visible<>0);
COMMIT;

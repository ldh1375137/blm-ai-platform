-- 在0024及菜单层级调整后执行，工作空间统一保留一个Skill管理入口
START TRANSACTION;
UPDATE sys_menu SET name='Skill管理', parent_id=10, sort_order=25,
    modify_date=UTC_TIMESTAMP(), modify_user_name='skill-menu-workspace', lock_version=lock_version+1
WHERE tenant_id=0 AND id=106 AND path='/skills' AND is_deleted=0
    AND (name<>'Skill管理' OR parent_id<>10 OR sort_order<>25);
UPDATE sys_menu SET parent_id=10, visible=0, sort_order=26,
    modify_date=UTC_TIMESTAMP(), modify_user_name='skill-menu-workspace', lock_version=lock_version+1
WHERE tenant_id=0 AND id=209 AND path='/skills/manage' AND is_deleted=0
    AND (parent_id<>10 OR visible<>0 OR sort_order<>26);
COMMIT;

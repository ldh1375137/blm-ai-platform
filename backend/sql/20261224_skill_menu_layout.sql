-- 在0024迁移后执行，仅调整Skill菜单层级与名称，保留菜单ID和角色授权
START TRANSACTION;
UPDATE sys_menu SET parent_id=0, sort_order=24, modify_date=UTC_TIMESTAMP(),
    modify_user_name='skill-menu-layout', lock_version=lock_version+1
WHERE tenant_id=0 AND id=209 AND path='/skills/manage' AND is_deleted=0
    AND (parent_id<>0 OR sort_order<>24);
UPDATE sys_menu SET name='skill中心', modify_date=UTC_TIMESTAMP(),
    modify_user_name='skill-menu-layout', lock_version=lock_version+1
WHERE tenant_id=0 AND id=106 AND path='/skills' AND is_deleted=0 AND name<>'skill中心';
COMMIT;

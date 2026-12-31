-- 合并平台 Agent 入口，保留角色菜单授权，不改变操作权限
START TRANSACTION;

UPDATE sys_role_menu src
JOIN sys_menu old_menu ON old_menu.tenant_id=0 AND old_menu.id=1002 AND old_menu.path='/agents/releases' AND old_menu.is_deleted=0
JOIN sys_menu target ON target.tenant_id=0 AND target.id=107 AND target.path='/agents' AND target.is_deleted=0
JOIN sys_role_menu dst ON dst.tenant_id=0 AND dst.role_id=src.role_id AND dst.menu_id=target.id
SET dst.is_deleted=0, dst.delete_date='1970-01-01', dst.delete_user_id=0, dst.delete_user_name='',
    dst.modify_date=UTC_TIMESTAMP(), dst.modify_user_name='agent-menu-merge', dst.lock_version=dst.lock_version+1
WHERE src.tenant_id=0 AND src.menu_id=1002 AND src.is_deleted=0 AND dst.is_deleted=1;

UPDATE sys_role_menu src
JOIN sys_menu old_menu ON old_menu.tenant_id=0 AND old_menu.id=1002 AND old_menu.path='/agents/releases' AND old_menu.is_deleted=0
JOIN sys_menu target ON target.tenant_id=0 AND target.id=107 AND target.path='/agents' AND target.is_deleted=0
LEFT JOIN sys_role_menu dst ON dst.tenant_id=0 AND dst.role_id=src.role_id AND dst.menu_id=target.id
SET src.menu_id=IF(dst.id IS NULL,107,1002), src.is_deleted=IF(dst.id IS NULL,0,1),
    src.delete_date=IF(dst.id IS NULL,src.delete_date,UTC_TIMESTAMP()),
    src.delete_user_name=IF(dst.id IS NULL,'','agent-menu-merge'),
    src.modify_date=UTC_TIMESTAMP(), src.modify_user_name='agent-menu-merge', src.lock_version=src.lock_version+1
WHERE src.tenant_id=0 AND src.menu_id=1002 AND src.is_deleted=0;

UPDATE sys_operation_resource r JOIN sys_menu m ON m.id=r.menu_id AND m.tenant_id=r.tenant_id
JOIN sys_menu c ON c.path='/agents' AND c.tenant_id=m.tenant_id AND c.is_deleted=0
SET r.menu_id=c.id,r.modify_date=UTC_TIMESTAMP(),r.modify_user_name='agent-menu',r.lock_version=r.lock_version+1
WHERE m.id=1002 AND c.id=107 AND m.tenant_id=0 AND m.path='/agents/releases' AND r.is_deleted=0;

UPDATE sys_menu old_menu
JOIN sys_menu target ON target.tenant_id=0 AND target.id=107 AND target.path='/agents' AND target.is_deleted=0
SET old_menu.is_deleted=1, old_menu.delete_date=UTC_TIMESTAMP(), old_menu.delete_user_name='agent-menu-merge',
    old_menu.modify_date=UTC_TIMESTAMP(), old_menu.modify_user_name='agent-menu-merge', old_menu.lock_version=old_menu.lock_version+1
WHERE old_menu.tenant_id=0 AND old_menu.id=1002 AND old_menu.path='/agents/releases' AND old_menu.is_deleted=0;

COMMIT;

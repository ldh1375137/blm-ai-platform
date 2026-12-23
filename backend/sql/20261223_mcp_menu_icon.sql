-- 在MCP父菜单更名后执行，统一工作台入口与左侧父菜单的插头图标
START TRANSACTION;

UPDATE fd_system_menu
SET icon='plug',lock_version=lock_version+1,
    modify_date=UTC_TIMESTAMP(),modify_user_name='local-mcp-menu-icon'
WHERE tenant_id=0 AND id=60 AND parent_id=0 AND kind=1 AND name='MCP 管理'
    AND icon='settings' AND is_deleted=0;

INSERT INTO auth_audit (id,action,target_id,details,create_user_name,modify_user_name)
SELECT UUID_SHORT(),'system:menu:icon',60,
    JSON_OBJECT('old_icon','settings','new_icon','plug'),
    'local-mcp-menu-icon','local-mcp-menu-icon'
WHERE ROW_COUNT()=1;

COMMIT;

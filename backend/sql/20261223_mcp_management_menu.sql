-- 在MCP独立导航脚本之后执行，仅更名父目录，不修改路由、子菜单或角色绑定
START TRANSACTION;

UPDATE fd_system_menu
SET name='MCP 管理',lock_version=lock_version+1,
    modify_date=UTC_TIMESTAMP(),modify_user_name='local-mcp-menu-rename'
WHERE tenant_id=0 AND id=60 AND parent_id=0 AND kind=1 AND path=''
    AND name='MCP 中心' AND is_deleted=0;

INSERT INTO auth_audit (id,action,target_id,details,create_user_name,modify_user_name)
SELECT UUID_SHORT(),'system:menu:rename',60,
    JSON_OBJECT('old_name','MCP 中心','new_name','MCP 管理','role_grants_changed',FALSE),
    'local-mcp-menu-rename','local-mcp-menu-rename'
WHERE ROW_COUNT()=1;

COMMIT;

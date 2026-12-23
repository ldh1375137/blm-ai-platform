-- 仅将现有菜单204更名，保留父目录、路由、角色授权及操作权限。
START TRANSACTION;

UPDATE fd_system_menu
SET name='成本趋势',icon='chart',lock_version=lock_version+1,
    modify_date=UTC_TIMESTAMP(),modify_user_name='local-cost-trend-menu'
WHERE tenant_id=0 AND id=204 AND parent_id=50 AND path='/invocation-settings'
    AND is_deleted=0 AND name='预算费率';

INSERT INTO auth_audit (id,action,target_id,details,create_user_name,modify_user_name)
SELECT UUID_SHORT(),'system:menu:rename',204,
    JSON_OBJECT('old_name','预算费率','new_name','成本趋势','role_grants_changed',FALSE),
    'local-cost-trend-menu','local-cost-trend-menu'
WHERE ROW_COUNT()=1;

COMMIT;

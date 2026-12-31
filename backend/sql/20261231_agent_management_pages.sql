-- 在历史菜单合并后执行。只继承导航，不新增操作或对象权限。
START TRANSACTION;
INSERT INTO sys_menu (id,parent_id,name,path,icon,kind,sort_order,status,visible,create_user_name,modify_user_name)
SELECT n.id,100,n.name,n.path,n.icon,2,n.sort_order,m.status,m.visible,'agent-pages','agent-pages'
FROM sys_menu m JOIN (
    SELECT 1003 id,'版本管理' name,'/agents/versions' path,'release' icon,20 sort_order
    UNION ALL SELECT 1004,'评测管理','/agents/evaluations','review',30
) n ON m.id=107 AND m.path='/agents' AND m.tenant_id=0 AND m.is_deleted=0
WHERE NOT EXISTS (SELECT 1 FROM sys_menu s WHERE s.id=n.id OR (s.path=n.path AND s.is_deleted=0));
INSERT INTO sys_role_menu (id,tenant_id,role_id,menu_id,create_user_name,modify_user_name)
SELECT UUID_SHORT(),0,r.role_id,m.id,'agent-pages','agent-pages'
FROM sys_role_menu r JOIN sys_menu m ON m.parent_id=100 AND m.tenant_id=0 AND m.is_deleted=0
    AND ((m.id=1003 AND m.path='/agents/versions') OR (m.id=1004 AND m.path='/agents/evaluations'))
WHERE r.menu_id=107 AND r.tenant_id=0 AND r.is_deleted=0
    AND NOT EXISTS (SELECT 1 FROM sys_role_menu x WHERE x.role_id=r.role_id AND x.menu_id=m.id AND x.tenant_id=0);
UPDATE sys_menu SET sort_order=40,modify_date=UTC_TIMESTAMP(),modify_user_name='agent-pages',lock_version=lock_version+1
WHERE id=1001 AND tenant_id=0 AND path='/agents/tasks' AND sort_order=20 AND is_deleted=0;
UPDATE sys_operation_resource SET menu_id=1003,modify_date=UTC_TIMESTAMP(),modify_user_name='agent-pages',lock_version=lock_version+1
WHERE tenant_id=0 AND menu_id=107 AND is_deleted=0 AND code='agent:publish'
AND EXISTS (SELECT 1 FROM sys_menu WHERE id=1003 AND path='/agents/versions' AND tenant_id=0 AND is_deleted=0);
COMMIT;

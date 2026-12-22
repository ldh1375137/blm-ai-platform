-- 本机菜单权限同步。只处理本次新增菜单及角色入口，不调整用户角色、操作权限、模型授权和Key。
-- 执行方应在同一事务内记录审计，并对实际变化角色的用户递增session_version。
START TRANSACTION;

INSERT INTO fd_system_menu (id,parent_id,name,path,icon,kind,sort_order,visible,status,create_user_name,modify_user_name)
VALUES (206,20,'员工用量','/team-usage','activity',2,60,1,1,'local-menu-sync','local-menu-sync'),
       (207,20,'员工密钥','/employee-keys','key',2,70,1,1,'local-menu-sync','local-menu-sync')
ON DUPLICATE KEY UPDATE parent_id=VALUES(parent_id),name=VALUES(name),path=VALUES(path),
    icon=VALUES(icon),kind=VALUES(kind),sort_order=VALUES(sort_order),visible=1,status=1,is_deleted=0,
    lock_version=lock_version+1,modify_date=UTC_TIMESTAMP(),modify_user_name='local-menu-sync';

UPDATE fd_system_role_menu SET is_deleted=1,lock_version=lock_version+1,
    modify_date=UTC_TIMESTAMP(),modify_user_name='local-menu-sync'
WHERE tenant_id=0 AND is_deleted=0 AND (
    (menu_id=101 AND role_id<>4) OR
    (menu_id=401 AND role_id=4) OR
    (menu_id=206 AND role_id NOT IN (2,4)) OR
    (menu_id=207 AND role_id<>4));

INSERT INTO fd_system_role_menu (id,role_id,menu_id,create_user_name,modify_user_name)
SELECT UUID_SHORT(),r.id,m.id,'local-menu-sync','local-menu-sync'
FROM auth_role r JOIN fd_system_menu m ON (
    (m.id=101 AND r.id=4) OR (m.id=102 AND r.id<>4) OR
    (m.id=206 AND r.id IN (2,4)) OR (m.id=207 AND r.id=4))
WHERE r.tenant_id=0 AND r.is_deleted=0 AND m.tenant_id=0 AND m.is_deleted=0
    AND NOT EXISTS (SELECT 1 FROM fd_system_role_menu rm
        WHERE rm.tenant_id=0 AND rm.role_id=r.id AND rm.menu_id=m.id AND rm.is_deleted=0)
ON DUPLICATE KEY UPDATE is_deleted=0,lock_version=fd_system_role_menu.lock_version+1,
    modify_date=UTC_TIMESTAMP(),modify_user_name='local-menu-sync';

COMMIT;

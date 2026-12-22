-- 部署代码后执行；只调整员工密钥菜单，不修改任何员工密钥。
START TRANSACTION;
INSERT INTO fd_system_menu (id, parent_id, name, path, icon, kind, sort_order, visible, status)
VALUES (207, 20, '员工密钥', '/employee-keys', 'key', 2, 70, 1, 1)
ON DUPLICATE KEY UPDATE name=VALUES(name), path=VALUES(path), icon=VALUES(icon), kind=VALUES(kind),
    parent_id=VALUES(parent_id), sort_order=VALUES(sort_order), visible=1, status=1, is_deleted=0;

INSERT INTO fd_system_role_menu (id, role_id, menu_id)
SELECT UUID_SHORT(), r.id, 207 FROM auth_role r
WHERE r.tenant_id=0 AND r.is_deleted=0 AND r.id=4
    AND NOT EXISTS (SELECT 1 FROM fd_system_role_menu rm
        WHERE rm.tenant_id=0 AND rm.role_id=r.id AND rm.menu_id=207 AND rm.is_deleted=0)
ON DUPLICATE KEY UPDATE is_deleted=0;

UPDATE fd_system_role_menu SET is_deleted=1, lock_version=lock_version+1, modify_date=UTC_TIMESTAMP()
WHERE tenant_id=0 AND role_id=4 AND menu_id=401 AND is_deleted=0;
COMMIT;

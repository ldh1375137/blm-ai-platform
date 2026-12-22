-- 部署新版本后执行一次；菜单仅授予平台管理员和部门负责人，后端另行校验用量范围
INSERT INTO fd_system_menu (id, parent_id, name, path, icon, kind, sort_order, visible, status)
VALUES (206, 20, '员工用量', '/team-usage', 'activity', 2, 60, 1, 1)
ON DUPLICATE KEY UPDATE name=VALUES(name), path=VALUES(path), icon=VALUES(icon), kind=VALUES(kind),
    parent_id=VALUES(parent_id), sort_order=VALUES(sort_order), visible=VALUES(visible), status=VALUES(status), is_deleted=0;

INSERT INTO fd_system_role_menu (id, role_id, menu_id)
SELECT UUID_SHORT(), r.id, 206 FROM auth_role r
WHERE r.tenant_id=0 AND r.is_deleted=0 AND r.id IN (2, 4)
    AND NOT EXISTS (SELECT 1 FROM fd_system_role_menu rm
        WHERE rm.tenant_id=0 AND rm.role_id=r.id AND rm.menu_id=206 AND rm.is_deleted=0)
ON DUPLICATE KEY UPDATE is_deleted=0;

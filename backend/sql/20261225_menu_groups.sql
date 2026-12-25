-- 菜单分组配置，沿用原有页面菜单ID与角色授权
INSERT INTO sys_menu (id,parent_id,name,path,icon,kind,sort_order,status,visible,create_user_name,modify_user_name)
SELECT 70,0,'权限管理','','shield',1,31,1,1,'menu-config','menu-config'
WHERE NOT EXISTS (SELECT 1 FROM sys_menu WHERE id=70);
INSERT INTO sys_menu (id,parent_id,name,path,icon,kind,sort_order,status,visible,create_user_name,modify_user_name)
SELECT 80,0,'集成管理','','plug',1,32,1,1,'menu-config','menu-config'
WHERE NOT EXISTS (SELECT 1 FROM sys_menu WHERE id=80);
UPDATE sys_menu SET parent_id=70,sort_order=10,lock_version=lock_version+1 WHERE tenant_id=0 AND is_deleted=0 AND id=303 AND path='/roles' AND parent_id=30;
UPDATE sys_menu SET parent_id=70,sort_order=20,lock_version=lock_version+1 WHERE tenant_id=0 AND is_deleted=0 AND id=304 AND path='/menus' AND parent_id=30;
UPDATE sys_menu SET parent_id=70,sort_order=30,lock_version=lock_version+1 WHERE tenant_id=0 AND is_deleted=0 AND id=310 AND path='/permissions' AND parent_id=30;
UPDATE sys_menu SET parent_id=80,sort_order=10,lock_version=lock_version+1 WHERE tenant_id=0 AND is_deleted=0 AND id=311 AND path='/connections' AND parent_id=30;
UPDATE sys_menu SET parent_id=80,sort_order=20,lock_version=lock_version+1 WHERE tenant_id=0 AND is_deleted=0 AND id=312 AND path='/client-applications' AND parent_id=30;

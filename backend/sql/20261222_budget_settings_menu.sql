-- 新增资源管理下的预算入口，沿用模型管理权限与现有模型发布角色菜单范围
-- 执行前确认菜单208及路径/budget-settings未被其他用途占用
START TRANSACTION;

INSERT INTO fd_system_menu
    (id,parent_id,name,path,icon,kind,sort_order,visible,status,create_user_name,modify_user_name)
VALUES (208,20,'预算配置','/budget-settings','settings',2,25,1,1,'local-budget-menu','local-budget-menu');

INSERT INTO fd_system_role_menu
    (id,role_id,menu_id,tenant_id,create_user_name,modify_user_name)
SELECT UUID_SHORT(),fsrm.role_id,208,fsrm.tenant_id,'local-budget-menu','local-budget-menu'
FROM fd_system_role_menu fsrm
WHERE fsrm.tenant_id=0 AND fsrm.menu_id=202 AND fsrm.is_deleted=0;

INSERT INTO auth_audit (id,action,target_id,details,create_user_name,modify_user_name)
VALUES (UUID_SHORT(),'system:menu:create',208,
    JSON_OBJECT('name','预算配置','parent_id',20,'path','/budget-settings','role_scope_copied_from',202),
    'local-budget-menu','local-budget-menu');

COMMIT;

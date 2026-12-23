-- 在旧员工用量/角色菜单同步脚本之后执行；执行前确认菜单50未被其他用途占用。
-- 仅新增父目录、移动现有菜单；子菜单ID、路由、角色授权及操作权限保留。
START TRANSACTION;

INSERT INTO fd_system_menu
    (id,parent_id,name,path,icon,kind,sort_order,visible,status,create_user_name,modify_user_name)
VALUES (50,0,'用量与成本','','chart',1,25,1,1,'local-menu-reorganize','local-menu-reorganize')
ON DUPLICATE KEY UPDATE parent_id=0,name='用量与成本',path='',icon='chart',kind=1,
    sort_order=25,visible=1,status=1,is_deleted=0,lock_version=lock_version+1,
    modify_date=UTC_TIMESTAMP(),modify_user_name='local-menu-reorganize';

UPDATE fd_system_menu
SET parent_id=50,sort_order=CASE id WHEN 104 THEN 5 WHEN 206 THEN 10 WHEN 204 THEN 20 END,
    name=CASE WHEN id=104 THEN '我的用量' ELSE name END,
    lock_version=lock_version+1,modify_date=UTC_TIMESTAMP(),modify_user_name='local-menu-reorganize'
WHERE tenant_id=0 AND is_deleted=0 AND id IN (104,204,206);

INSERT INTO auth_audit (id,action,target_id,details,create_user_name,modify_user_name)
VALUES (UUID_SHORT(),'system:menu:reorganize',50,
    JSON_OBJECT('parent_name','用量与成本','menu_ids',JSON_ARRAY(104,206,204),'role_grants_changed',FALSE),
    'local-menu-reorganize','local-menu-reorganize');

COMMIT;

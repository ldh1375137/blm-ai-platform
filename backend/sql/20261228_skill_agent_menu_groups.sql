-- 仅调整导航及继承原页面的角色菜单入口，不授予能力或对象权限
-- 执行前确认90、100、901、902、1001、1002未被其他菜单占用
START TRANSACTION;
INSERT INTO sys_menu (id,parent_id,name,path,icon,kind,sort_order,status,visible,create_user_name,modify_user_name)
SELECT 90,0,'Skill管理','','book',1,24,1,1,'menu-config','menu-config'
WHERE NOT EXISTS (SELECT 1 FROM sys_menu WHERE id=90);
INSERT INTO sys_menu (id,parent_id,name,path,icon,kind,sort_order,status,visible,create_user_name,modify_user_name)
SELECT 100,0,'Agent管理','','boxes',1,24,1,1,'menu-config','menu-config'
WHERE NOT EXISTS (SELECT 1 FROM sys_menu WHERE id=100);
UPDATE sys_menu SET parent_id=90,name='Skill配置',sort_order=10,
    modify_date=UTC_TIMESTAMP(),modify_user_name='menu-config',lock_version=lock_version+1
WHERE tenant_id=0 AND id=106 AND path='/skills' AND is_deleted=0
    AND (parent_id<>90 OR name<>'Skill配置' OR sort_order<>10);
UPDATE sys_menu SET parent_id=100,name='Agent配置',sort_order=10,
    modify_date=UTC_TIMESTAMP(),modify_user_name='menu-config',lock_version=lock_version+1
WHERE tenant_id=0 AND id=107 AND path='/agents' AND is_deleted=0
    AND (parent_id<>100 OR name<>'Agent配置' OR sort_order<>10);
INSERT INTO sys_menu (id,parent_id,name,path,icon,kind,sort_order,status,visible,create_user_name,modify_user_name)
SELECT children.id,children.parent_id,children.name,children.path,children.icon,2,children.sort_order,
    sm.status,sm.visible,'menu-config','menu-config'
FROM (
    SELECT 901 id,90 parent_id,'版本与发布' name,'/skills/releases' path,'clipboard' icon,20 sort_order,106 source_id
    UNION ALL SELECT 902,90,'操作日志','/skills/audits','audit',30,106
    UNION ALL SELECT 1001,100,'任务管理','/agents/tasks','activity',20,107
    UNION ALL SELECT 1002,100,'评测与发布','/agents/releases','clipboard',30,107
) children JOIN sys_menu sm ON sm.id=children.source_id AND sm.tenant_id=0 AND sm.is_deleted=0
WHERE NOT EXISTS (SELECT 1 FROM sys_menu existing WHERE existing.id=children.id);
INSERT INTO sys_role_menu (id,tenant_id,role_id,menu_id,create_user_name,modify_user_name)
SELECT UUID_SHORT(),srm.tenant_id,srm.role_id,children.menu_id,'menu-config','menu-config'
FROM sys_role_menu srm JOIN (
    SELECT 106 source_id,901 menu_id UNION ALL SELECT 106,902
    UNION ALL SELECT 107,1001 UNION ALL SELECT 107,1002
) children ON children.source_id=srm.menu_id
WHERE srm.tenant_id=0 AND srm.is_deleted=0
    AND NOT EXISTS (SELECT 1 FROM sys_role_menu existing
        WHERE existing.tenant_id=srm.tenant_id AND existing.role_id=srm.role_id AND existing.menu_id=children.menu_id);
COMMIT;

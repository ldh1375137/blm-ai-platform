-- MCP中心提升为父目录，保留工具菜单205的原角色范围，员工调用记录沿用该范围
-- 执行前核对60、601、602、603及四个/mcp路径未被其他用途占用
START TRANSACTION;

INSERT INTO fd_system_menu
    (id,parent_id,name,path,icon,kind,sort_order,visible,status,create_user_name,modify_user_name)
VALUES
    (60,0,'MCP 中心','','settings',1,23,1,1,'local-mcp-menu','local-mcp-menu'),
    (601,60,'服务登记','/mcp/servers','boxes',2,20,1,1,'local-mcp-menu','local-mcp-menu'),
    (602,60,'管理审计','/mcp/audits','audit',2,30,1,1,'local-mcp-menu','local-mcp-menu'),
    (603,60,'调用记录','/mcp/calls','clipboard',2,40,1,1,'local-mcp-menu','local-mcp-menu');

UPDATE fd_system_menu
SET parent_id=60,name='工具目录',path='/mcp/tools',sort_order=10,
    lock_version=lock_version+1,modify_date=UTC_TIMESTAMP(),modify_user_name='local-mcp-menu'
WHERE tenant_id=0 AND id=205 AND path='/tools' AND is_deleted=0;

INSERT INTO fd_system_role_menu
    (id,role_id,menu_id,tenant_id,create_user_name,modify_user_name)
SELECT UUID_SHORT(),fsrm.role_id,603,fsrm.tenant_id,'local-mcp-menu','local-mcp-menu'
FROM fd_system_role_menu fsrm
WHERE fsrm.tenant_id=0 AND fsrm.menu_id=205 AND fsrm.is_deleted=0;

INSERT INTO auth_audit (id,action,target_id,details,create_user_name,modify_user_name)
VALUES (UUID_SHORT(),'system:menu:mcp-split',205,
    JSON_OBJECT('parent_id',60,'tool_path','/mcp/tools','call_role_scope_copied_from',205,
        'admin_only_paths',JSON_ARRAY('/mcp/servers','/mcp/audits')),
    'local-mcp-menu','local-mcp-menu');

COMMIT;

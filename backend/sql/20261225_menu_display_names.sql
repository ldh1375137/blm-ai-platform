-- 仅更新菜单展示名称，保留路由、权限及历史迁移。
UPDATE sys_menu SET name='业务连接' WHERE path='/connections' AND name='连接管理';
UPDATE sys_menu SET name='应用接入' WHERE path='/client-applications' AND name='接入应用';

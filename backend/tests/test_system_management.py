"""系统管理真实MySQL回归；Redis使用内存替身，数据库及临时账号沿用隔离夹具"""

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path
import secrets
import hashlib
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

import httpx
import sqlalchemy as sa
from fastapi import Response
from sqlalchemy.ext.asyncio import async_sessionmaker

from test_model_access import AccessMySQLFixture
from blm_ai_platform.auth_service import feishu_directory, governance, internal, management, routes, system
from blm_ai_platform.auth_service.governance_models import delegation
from blm_ai_platform.auth_service.models import (
    auth_audit, auth_department, auth_managed_department, auth_role, auth_user_department, auth_user_role, insert_local_account,
    local_credential, metadata, platform_user, feishu_identity,
)
from blm_ai_platform.auth_service.passwords import hash_password, verify_password
from blm_ai_platform.auth_service.system_models import dict_item, dict_type, role_menu, role_permission, system_menu
from blm_ai_platform.auth_service.system_catalog import DEFAULT_MENUS
from blm_ai_platform.shared.clients import InternalServiceClient
from blm_ai_platform.shared.settings import InternalTarget, ServiceCredential
from pydantic import SecretStr
from blm_ai_platform.shared.app_factory import create_service_app
from blm_ai_platform.shared.db.connection import create_mysql_engine
from blm_ai_platform.shared.settings import ServiceSettings
from blm_ai_platform.shared.errors import AppError
from test_feishu_directory import employee, department


class MemorySessions:
    """替代Redis网络边界，不替代实际登录、密码、会话版本与权限加载"""

    def __init__(self):
        self.values = {}

    async def get(self, key):
        return self.values.get(key)

    async def set(self, key, value, **kwargs):
        self.values[key] = value

    async def getdel(self, key):
        return self.values.pop(key, None)

    async def delete(self, key):
        self.values.pop(key, None)

    def pipeline(self, transaction=True):
        store = self

        class Pipeline:
            def __init__(self):
                self.operations = []

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                pass

            def incr(self, key):
                self.operations.append(("incr", key, None))

            def expire(self, key, seconds):
                self.operations.append(("expire", key, seconds))

            def set(self, key, value, **kwargs):
                self.operations.append(("set", key, value))

            def delete(self, key):
                self.operations.append(("delete", key, None))

            async def execute(self):
                results = []
                for operation, key, value in self.operations:
                    if operation == "incr":
                        store.values[key] = store.values.get(key, 0) + 1
                        results.append(store.values[key])
                    elif operation == "set":
                        store.values[key] = value
                        results.append(True)
                    elif operation == "delete":
                        store.values.pop(key, None)
                        results.append(True)
                    else:
                        results.append(True)
                return results

        return Pipeline()


class SystemManagementMySQLTests(AccessMySQLFixture):
    @classmethod
    async def create_runtime_user(cls):
        await super().create_runtime_user()
        engine = create_mysql_engine(cls.root_settings.model_copy(update={"database": "mysql"}))
        try:
            async with engine.begin() as connection:
                for name in ("20261223_0020_current_service_grants.sql", "20261225_0025_permission_grants.sql", "20261225_0026_permission_grants.sql", "20261230_0041_role_ai_grants.sql", "20261230_0043_operation_resource_grants.sql"):
                    source = (Path(__file__).resolve().parents[1] / "sql" / name).read_text(encoding="utf-8")
                    for line in source.splitlines():
                        if line.startswith("GRANT ") and "'blmai_auth'@'localhost'" in line:
                            sql = line.replace("blm_ai_platform.", f"`{cls.database}`.")
                            sql = sql.replace("`blm_ai_platform`.", f"`{cls.database}`.")
                            sql = sql.replace("'blmai_auth'@'localhost'", f"'{cls.runtime_user}'@'localhost'")
                            await connection.execute(sa.text(sql.rstrip(";")))
                for table in (platform_user, local_credential):
                    await connection.execute(sa.text(
                        f"GRANT SELECT, INSERT, UPDATE ON `{cls.database}`.{table.name} TO '{cls.runtime_user}'@'localhost'"))
        finally:
            await engine.dispose()

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.password = secrets.token_urlsafe(20)
        cls.password_hash = hash_password(cls.password)

        async def snapshot():
            engine = create_mysql_engine(cls.root_settings.model_copy(update={"database": cls.database}))
            try:
                async with engine.connect() as connection:
                    return {table.name: [dict(row) for row in (await connection.execute(sa.select(table))).mappings()]
                            for table in metadata.sorted_tables}
            finally:
                await engine.dispose()

        cls.seed = asyncio.run(snapshot())

    async def asyncSetUp(self):
        self.root_engine = create_mysql_engine(self.root_settings.model_copy(update={"database": self.database}))
        self.addAsyncCleanup(self.root_engine.dispose)
        async with self.root_engine.begin() as connection:
            for table in reversed(metadata.sorted_tables):
                await connection.execute(table.delete())
            for table in metadata.sorted_tables:
                if self.seed[table.name]:
                    await connection.execute(table.insert(), self.seed[table.name])
        factory = async_sessionmaker(self.root_engine, expire_on_commit=False)
        async with factory() as session:
            self.admin = await insert_local_account(session, "test_admin", "测试管理员", self.password_hash, admin=True)
            self.employee = await insert_local_account(session, "test_employee", "测试员工", self.password_hash)
            for user_id in (self.admin, self.employee):
                await session.execute(feishu_identity.insert().values(id=user_id, user_id=user_id,
                    app_id="cli_fixture", tenant_key="fixture", open_id="ou_" + str(user_id)))
            await session.execute(delegation.insert().values(id=self.admin, admin_user_id=self.admin,
                subjects=[str(self.employee)], departments=[], roles=["*"], permissions=["*"], resources=[],
                valid_until=datetime(2999, 1, 1), status=1, reason="隔离审批夹具"))
            await session.commit()
        self.engine = create_mysql_engine(self.root_settings.model_copy(update={
            "database": self.database, "username": self.runtime_user, "password": self.runtime_password,
        }))
        self.addAsyncCleanup(self.engine.dispose)
        self.app = create_service_app("auth-service", description="isolated system management", settings=ServiceSettings(
            service_name="auth-service", environment="test", storage_required=False, log_level="ERROR",
            feishu_app_id="cli_fixture", feishu_tenant_key="fixture"))
        self.app.include_router(routes.router)
        self.app.include_router(management.router)
        self.app.include_router(system.router)
        self.app.include_router(governance.router)
        self.app.include_router(feishu_directory.router)
        self.app.state.storage = SimpleNamespace(session_factory=async_sessionmaker(self.engine, expire_on_commit=False),
            redis=MemorySessions(), redis_key=lambda value: "test:" + value)
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app, raise_app_exceptions=False), base_url="http://test")
        self.addAsyncCleanup(self.client.aclose)
        self.cookies = {}
        await self.login("admin")
        await self.login("employee")

    async def login(self, user):
        factory = async_sessionmaker(self.engine, expire_on_commit=False)
        async with factory() as session:
            account = await routes.load_account(session, platform_user.c.id == getattr(self, user))
        token = secrets.token_urlsafe(32)
        key = "test:session:" + hashlib.sha256(token.encode()).hexdigest()
        await self.app.state.storage.redis.set(key, f"{account.id}:{account.session_version}")
        self.cookies[user] = token
        return routes.UserResponse.from_account(account).model_dump()

    async def request(self, method, path, user="admin", body=None, headers=None):
        return await self.client.request(method, "/api/v1" + path, json=body, headers={
            "Origin": "http://test", "X-Requested-With": "XMLHttpRequest", "Cookie": "blm_session=" + self.cookies[user],
            **(headers or {}),
        })

    def role_body(self, **changes):
        return dict(name="字典维护员", code="dictionary_editor", status=1, remark="隔离配置", version=1,
                    permissions=["system:dict:manage"], menu_ids=[102, 305], **changes)

    def menu_body(self, row, **changes):
        return {key: row[key] for key in ("name", "status", "version", "parent_id", "path", "icon", "kind", "sort_order", "visible")} | changes

    async def new_role(self):
        role = self.accept(await self.request("POST", "/system/roles",
            body=self.role_body() | {"version": 0}), 201)["id"]
        return role

    async def assign_role(self, role, managed_department_ids=()):
        self.accept(await self.request("PUT", f"/users/{self.employee}/roles", body={
            "role_ids": [1, role], "managed_department_ids": list(managed_department_ids), "version": 0}), 204)
        await self.login("employee")

    def accept(self, response, status=200):
        self.assertEqual(response.status_code, status, response.text)
        return response.json() if status != 204 else None

    async def test_login_reads_database_permissions_and_cookie(self):
        person = self.accept(await self.request("GET", "/me", "employee"))
        self.assertEqual(person["role_ids"], [1])
        self.assertEqual(set(person["permissions"]), {"user:read", "department:read"})
        self.assertFalse(person["admin"])
        admin = self.accept(await self.request("GET", "/me"))
        self.assertIn("system:menu:manage", admin["permissions"])

    async def test_local_login_rejects_invalid_credentials(self):
        response = await self.request("POST", "/auth/local/login", body={"username": "test_employee", "password": "wrong"})
        self.accept(response, 401)

    async def test_employee_cannot_configure_roles_menus_or_dictionary(self):
        for endpoint in ("roles", "menus", "dictionary-types", "catalog"):
            self.accept(await self.request("GET", "/system/" + endpoint, "employee"), 403)
        self.accept(await self.request("POST", "/system/roles", "employee", self.role_body()), 403)

    async def test_employee_navigation_excludes_admin_pages(self):
        rows = self.accept(await self.request("GET", "/system/navigation", "employee"))
        paths = {row["path"] for row in rows}
        self.assertIn("/", paths)
        self.assertIn("/model-catalog", paths)
        self.assertNotIn("/models", paths)
        self.assertNotIn("/menus", paths)
        admin_paths = {row["path"] for row in self.accept(await self.request("GET", "/system/navigation"))}
        self.assertIn("/", admin_paths)
        self.assertIn("/api-keys", admin_paths)

    async def test_model_navigation_and_role_menu(self):
        rows = self.accept(await self.request("GET", "/system/navigation"))
        model_entries = [row for row in rows if row["path"] == "/model-catalog"]
        self.assertEqual([row["name"] for row in model_entries], ["逻辑模型"])
        self.assertNotIn("/model-publishing", {row["path"] for row in rows})
        paths = {r["path"]: str(r["parent_id"]) for r in rows}
        self.assertNotIn("/approvals", paths)
        self.assertNotIn("/permissions", paths)
        for name in ("/roles","/menus","/resources"):
            self.assertEqual(paths[name], "30")

    async def test_new_menu_visibility_enforces_roles_even_with_extra_grants(self):
        async with self.root_engine.begin() as connection:
            for i, parent, name, path, icon, kind, order in DEFAULT_MENUS:
                if i in (50, 206, 207):
                    await connection.execute(system_menu.insert().values(id=i, parent_id=parent, name=name,
                        path=path, icon=icon, kind=kind, sort_order=order))
                    await connection.execute(role_menu.insert().values(id=900000+i, role_id=1, menu_id=i))
        rows = self.accept(await self.request("GET", "/system/navigation", "employee"))
        self.assertNotIn("/employee-keys", {row["path"] for row in rows})
        self.assertNotIn("/team-usage", {row["path"] for row in rows})
        rows = self.accept(await self.request("GET", "/system/navigation"))
        self.assertTrue({"/employee-keys", "/team-usage"}.issubset({row["path"] for row in rows}))
        self.assertIn("/client-applications", {row["path"] for row in rows})
        self.assertNotIn("/applications", {row["path"] for row in rows})
        async with self.root_engine.begin() as connection:
            await connection.execute(auth_user_role.update().where(auth_user_role.c.user_id == self.employee).values(role_id=2))
            await connection.execute(role_menu.insert().values(id=9002062, role_id=2, menu_id=206))
        await self.login("employee")
        rows = self.accept(await self.request("GET", "/system/navigation", "employee"))
        self.assertIn("/team-usage", {row["path"] for row in rows})

    async def test_welcome_navigation_preserves_grants_and_marks_only_authorized_entries(self):
        source = (Path(__file__).resolve().parents[1] / "sql" / "20261228_welcome_navigation.sql").read_text(encoding="utf-8")
        statements = [value.strip() for value in '\n'.join(line for line in source.splitlines()
            if not line.startswith('--')).split(';') if value.strip() not in ('', 'START TRANSACTION', 'COMMIT')]
        async with self.root_engine.begin() as connection:
            grants = [dict(row) for row in (await connection.execute(sa.select(role_menu))).mappings()]
            for _ in range(2):
                for statement in statements:
                    await connection.execute(sa.text(statement))
            self.assertEqual(grants, [dict(row) for row in (await connection.execute(sa.select(role_menu))).mappings()])
            await connection.execute(role_menu.update().where(role_menu.c.role_id == 1,
                role_menu.c.menu_id.in_([101, 105])).values(is_deleted=1))
        rows = self.accept(await self.request("GET", "/system/navigation", "employee"))
        home = next(row for row in rows if row['path'] == '/')
        self.assertEqual((home['name'], home['parent_id'], home['welcome_entry']), ('欢迎页', '0', False))
        self.assertNotIn('10', {row['id'] for row in rows})
        self.assertTrue(all(not row['welcome_entry'] or row['id'] in {'30', '102'} for row in rows))
        self.assertNotIn('/chat', {row['path'] for row in rows})
        async with self.root_engine.begin() as connection:
            await connection.execute(role_menu.update().where(role_menu.c.role_id == 1,
                role_menu.c.menu_id == 105).values(is_deleted=0))
        rows = self.accept(await self.request("GET", "/system/navigation", "employee"))
        self.assertTrue(next(row['welcome_entry'] for row in rows if row['path'] == '/chat'))
        self.accept(await self.request("GET", "/system/menus", "employee"), 403)
        admin_rows = self.accept(await self.request("GET", "/system/navigation"))
        self.assertTrue(all(row['welcome_entry'] == (int(row['id']) in {30, 60, 80, 90, 100, 102, 105}) for row in admin_rows))
        async with self.root_engine.begin() as connection:
            await connection.execute(system_menu.update().where(system_menu.c.id == 105).values(visible=0))
        rows = self.accept(await self.request("GET", "/system/navigation", "employee"))
        self.assertNotIn('/chat', {row['path'] for row in rows})

    async def test_host_metrics_permission_and_capacity(self):
        self.accept(await self.request("GET", "/system/host-metrics", "employee"), 403)
        metrics = self.accept(await self.request("GET", "/system/host-metrics"))
        self.assertTrue(0 <= metrics["cpu_percent"] <= 100)
        self.assertGreater(metrics["uptime_seconds"], 0)
        for name in ("memory", "disk"):
            item = metrics[name]
            self.assertTrue(0 <= item["available"] <= item["total"])
            self.assertTrue(0 <= item["percent"] <= 100)

    async def test_employee_role_can_use_welcome_without_admin_capabilities(self):
        body = self.role_body() | {"menu_ids": [101], "permissions": [], "version": 0}
        role = self.accept(await self.request("POST", "/system/roles", body=body), 201)['id']
        async with self.root_engine.begin() as connection:
            await connection.execute(auth_user_role.update().where(auth_user_role.c.user_id == self.employee).values(role_id=role))
        await self.login("employee")
        rows = self.accept(await self.request("GET", "/system/navigation", "employee"))
        self.assertIn('/', {row['path'] for row in rows})
        self.accept(await self.request("GET", "/system/menus", "employee"), 403)

    async def test_skill_agent_menu_split_preserves_grants_and_requires_current_capabilities(self):
        source = (Path(__file__).resolve().parents[1] / 'sql' / '20261228_skill_agent_menu_groups.sql').read_text(encoding='utf-8')
        statements = [value.strip() for value in '\n'.join(line for line in source.splitlines()
            if not line.startswith('--')).split(';') if value.strip() not in ('', 'START TRANSACTION', 'COMMIT')]
        async with self.root_engine.begin() as connection:
            for menu_id, path in ((106, '/skills'), (107, '/agents')):
                values = dict(parent_id=10, name='原有入口', path=path, icon='book', kind=2, sort_order=25, status=1, visible=1)
                if await connection.scalar(sa.select(system_menu.c.id).where(system_menu.c.id == menu_id)):
                    await connection.execute(system_menu.update().where(system_menu.c.id == menu_id).values(**values))
                else:
                    await connection.execute(system_menu.insert().values(id=menu_id, **values))
                if not await connection.scalar(sa.select(role_menu.c.id).where(role_menu.c.role_id == 1, role_menu.c.menu_id == menu_id)):
                    await connection.execute(role_menu.insert().values(id=9100000+menu_id, role_id=1, menu_id=menu_id))
            for statement in statements:
                await connection.execute(sa.text(statement))
            count = await connection.scalar(sa.select(sa.func.count()).select_from(role_menu))
            for statement in statements:
                await connection.execute(sa.text(statement))
            self.assertEqual(await connection.scalar(sa.select(sa.func.count()).select_from(role_menu)), count)
            merge = (Path(__file__).resolve().parents[1] / 'sql' / '20261230_skill_menu_merge.sql').read_text(encoding='utf-8')
            await connection.execute(role_menu.update().where(role_menu.c.role_id == 1, role_menu.c.menu_id == 106).values(is_deleted=1))
            for _ in range(2):
                for statement in merge.split('START TRANSACTION;')[1].split('COMMIT;')[0].split(';'):
                    if statement.strip():
                        await connection.execute(sa.text(statement))
            merge_agent = (Path(__file__).resolve().parents[1] / 'sql' / '20261231_agent_version_menu.sql').read_text(encoding='utf-8')
            await connection.execute(role_menu.update().where(role_menu.c.role_id == 1, role_menu.c.menu_id == 107).values(is_deleted=1))
            for _ in range(2):
                for statement in merge_agent.split('START TRANSACTION;')[1].split('COMMIT;')[0].split(';'):
                    if statement.strip():
                        await connection.execute(sa.text(statement))
            pages = (Path(__file__).resolve().parents[1] / 'sql' / '20261231_agent_management_pages.sql').read_text(encoding='utf-8')
            for _ in range(2):
                for statement in pages.split('START TRANSACTION;')[1].split('COMMIT;')[0].split(';'):
                    if statement.strip():
                        await connection.execute(sa.text(statement))
        paths = {row['path'] for row in self.accept(await self.request('GET', '/system/navigation', 'employee'))}
        self.assertFalse({'/skills', '/agents', '/agents/versions', '/agents/evaluations', '/agents/tasks', '/agents/releases'} & paths)
        async with self.root_engine.begin() as connection:
            for index, permission in enumerate(('skill:read', 'agent:read')):
                await connection.execute(role_permission.insert().values(id=9200000+index, role_id=1, permission=permission))
        await self.login('employee')
        rows = self.accept(await self.request('GET', '/system/navigation', 'employee'))
        by_id = {int(row['id']): row for row in rows}
        self.assertNotIn(901, by_id)
        self.assertNotIn(902, by_id)
        self.assertNotIn(1002, by_id)
        for parent, children in ((90, (106,)), (100, (107, 1003, 1004, 1001))):
            self.assertEqual(int(by_id[parent]['parent_id']), 0)
            self.assertTrue(all(int(by_id[child]['parent_id']) == parent for child in children))
        self.accept(await self.request('GET', '/system/menus', 'employee'), 403)
        async with self.root_engine.begin() as connection:
            await connection.execute(role_menu.update().where(role_menu.c.role_id == 1, role_menu.c.menu_id == 1002).values(is_deleted=1))
            await connection.execute(system_menu.update().where(system_menu.c.id == 90).values(status=0))
        paths = {row['path'] for row in self.accept(await self.request('GET', '/system/navigation', 'employee'))}
        self.assertIn('/agents/tasks', paths)
        self.assertNotIn('/agents/releases', paths)
        self.assertFalse({'/skills', '/skills/releases', '/skills/audits'} & paths)

    async def test_internal_employee_key_owners_requires_admin_session_and_service_scope(self):
        secret = SecretStr(secrets.token_urlsafe(32))
        self.app.state.settings = self.app.state.settings.model_copy(update={"trusted_callers": {
            "platform-gateway": ServiceCredential(secret=secret, scopes={"auth:session:inspect"})}})
        self.app.include_router(internal.router)
        settings = ServiceSettings(service_name="platform-gateway", environment="test", storage_required=False,
            internal_targets={"auth-service": InternalTarget(url="http://test", secret=secret, scopes={"auth:session:inspect"})})
        client = InternalServiceClient(settings, self.client)
        owners = await client.get_key_owners(SecretStr(self.cookies["admin"]), [self.employee])
        self.assertEqual(owners[0].user_id, str(self.employee))
        self.assertTrue(owners[0].display_name)
        with self.assertRaises(AppError):
            await client.get_key_owners(SecretStr(self.cookies["employee"]), [self.admin])
        response = await self.client.post("/internal/v1/auth/session/key-owners", json={"user_ids": [self.employee]})
        self.accept(response, 401)

    async def test_operation_resource_lifecycle(self):
        path = "/system/resources"
        body = dict(name="查看库存报表", code="stock:report:read", menu_id=301, version=0, status=1, remark="报表")
        self.accept(await self.request("POST", path, "employee", body), 403)
        key = self.accept(await self.request("POST", path, body=body), 201)["id"]
        self.accept(await self.request("POST", path, body=body), 409)
        self.accept(await self.request("PUT", path+"/"+key, body=body | {"code":"stock:write"}), 422)
        self.accept(await self.request("PUT", path+"/"+key, body=body | {"menu_id":30}), 422)
        self.accept(await self.request("PUT", path+"/"+key, body=body | {"menu_id":302, "name":"库存报表"}))
        self.accept(await self.request("PUT", path+"/"+key, body=body), 409)
        items = self.accept(await self.request("GET", path+"?menu_id=302&keyword=stock&status=1"))
        self.assertEqual(items["total"], 1)
        self.assertEqual(items["items"][0]["name"], "库存报表")
        self.accept(await self.request("DELETE", path+"/"+key+"?version=1"), 204)
        self.assertEqual(self.accept(await self.request("GET", path+"?keyword=stock"))["total"], 0)

    async def test_operation_resource_revocation(self):
        path = "/system/resources"
        body = dict(name="报表", code="stock:report", menu_id=301, version=0, status=1)
        key = self.accept(await self.request("POST", path, body=body), 201)["id"]
        role_body = self.role_body() | {"version":0, "permissions":["stock:report"]}
        role = self.accept(await self.request("POST", "/system/roles", body=role_body), 201)["id"]
        await self.assign_role(role)
        self.assertIn("stock:report", self.accept(await self.request("GET","/me","employee"))["permissions"])
        self.accept(await self.request("DELETE", path+"/"+key+"?version=0"), 409)
        self.accept(await self.request("PUT", path+"/"+key, body=body | {"status":0}))
        self.assertNotIn("stock:report", self.accept(await self.request("GET","/me","employee"))["permissions"])
        self.accept(await self.request("POST", "/system/roles", body=role_body | {"code":"second_role"}), 422)
        self.accept(await self.request("PUT", path+"/"+key, body=body | {"version":1}))
        self.assertIn("stock:report", self.accept(await self.request("GET","/me","employee"))["permissions"])

    async def test_audit_page_matches_filtered_records(self):
        path = "/identity-audits?action=system:resource:save"
        records = self.accept(await self.request("GET", path))
        result = self.accept(await self.request("GET", path+"&with_total=true"))
        self.assertEqual(result["items"], records)
        self.assertEqual(result["page_size"], 10)
        self.assertEqual(len(records), min(10, result["total"]))

    async def test_operation_core_protected(self):
        path = "/system/resources"
        result = self.accept(await self.request("GET", path))
        self.assertEqual(len(result["items"]), 10)
        self.assertGreater(result["total"], 10)
        second = self.accept(await self.request("GET", path+"?page=2"))["items"]
        self.assertEqual(len(second), 10)
        self.assertFalse({r["id"] for r in second} & {r["id"] for r in result["items"]})
        row = self.accept(await self.request("GET", path+"?keyword=kb:download"))["items"][0]
        self.assertEqual(row["name"], "下载知识库文件")
        self.accept(await self.request("GET", path, "employee"), 403)
        row = self.accept(await self.request("GET", path+"?keyword=system:resource:manage"))["items"][0]
        body = {k:row[k] for k in ("version","code","name","menu_id")}
        self.accept(await self.request("PUT", path+"/"+row["id"], body=body | {"status":0}), 409)
        self.accept(await self.request("DELETE", path+"/"+row["id"]+"?version=0"), 409)

    async def test_role_create_assign(self):
        baseline = self.accept(await self.request("GET", "/me", "employee"))
        role = await self.new_role()
        old = self.cookies["employee"]
        await self.assign_role(role)
        person = self.accept(await self.request("GET", "/me", "employee"))
        self.assertEqual(set(person["role_ids"]), {1, role})
        self.assertEqual(set(person["permissions"]), set(baseline["permissions"]) | {"system:dict:manage"})
        self.accept(await self.request("GET", "/me", "employee", headers={"Cookie": "blm_session=" + old}), 401)
        paths = {row["path"] for row in self.accept(await self.request("GET", "/system/navigation", "employee"))}
        self.assertTrue({"/", "/model-catalog", "/dictionaries"} <= paths)
        self.accept(await self.request("GET", "/system/dictionary-types", "employee"))
        self.accept(await self.request("GET", "/system/roles", "employee"), 403)

    async def test_role_disable_revokes_session_and_removes_access(self):
        baseline = self.accept(await self.request("GET", "/me", "employee"))
        role = await self.new_role()
        await self.assign_role(role)
        self.accept(await self.request("PUT", f"/system/roles/{role}", body=self.role_body() | {"status": 0, "version": 0}))
        self.accept(await self.request("GET", "/me", "employee"), 401)
        person = await self.login("employee")
        self.assertEqual(person["permissions"], baseline["permissions"])
        self.assertEqual(person["role_ids"], [1])
        self.accept(await self.request("GET", "/system/dictionary-types", "employee"), 403)

    async def test_role_replacement_uses_upsert_without_delete_grant(self):
        role = await self.new_role()
        self.accept(await self.request("PUT", f"/system/roles/{role}", body=self.role_body() | {
            "permissions": ["user:read"], "menu_ids": [102, 301], "version": 0}))
        self.accept(await self.request("PUT", f"/system/roles/{role}", body=self.role_body()))
        async with self.root_engine.connect() as connection:
            rows = (await connection.execute(sa.select(role_permission.c.permission).where(
                role_permission.c.role_id == role, role_permission.c.is_deleted == 0))).scalars().all()
        self.assertEqual(rows, ["system:dict:manage"])

    async def test_role_rejects_admin_actions_unknown_actions_and_missing_home(self):
        for changes in ({"permissions": ["user:manage"]}, {"permissions": ["unknown"]},
                        {"menu_ids": [305], "permissions": []},
                        {"menu_ids": [101, 999999], "permissions": []}, {"permissions": ["audit:read", "audit:read"]}):
            self.accept(await self.request("POST", "/system/roles", body=self.role_body() | {"version": 0} | changes), 422)

    async def test_role_encoding_conflict_immutable_code_and_stale_version(self):
        role = await self.new_role()
        self.accept(await self.request("POST", "/system/roles", body=self.role_body() | {"permissions": [], "version": 0}), 409)
        self.accept(await self.request("PUT", f"/system/roles/{role}", body=self.role_body() | {"code": "another", "version": 0}), 422)
        self.accept(await self.request("PUT", f"/system/roles/{role}", body=self.role_body() | {"version": 9}), 409)

    async def test_builtin_role_and_administrator_permissions_are_protected(self):
        rows = self.accept(await self.request("GET", "/system/roles"))
        for role in (1, 4):
            row = next(row for row in rows if row["id"] == role)
            body = {key: row[key] for key in ("name", "code", "status", "remark", "permissions", "menu_ids", "version")}
            self.accept(await self.request("PUT", f"/system/roles/{role}", body=body | {"status": 0}), 403 if role == 4 else 409)
            if role == 4:
                self.accept(await self.request("PUT", f"/system/roles/{role}", body=body | {"permissions": []}), 403)

    async def test_assign_disabled_or_missing_role_rejected(self):
        role = await self.new_role()
        self.accept(await self.request("PUT", f"/system/roles/{role}", body=self.role_body() | {"status": 0, "version": 0}))
        for value in (role, 999999):
            self.accept(await self.request("PUT", f"/users/{self.employee}/roles", body={
                "role_ids": [value], "version": 0}), 422)

    async def test_role_ai_links(self):
        catalog = self.accept(await self.request("GET", "/system/catalog"))
        tool = next(v for v in catalog["ai_resources"] if v.get("parent"))
        body = self.role_body() | {"version": 0, "ai_resources":[tool["key"]]}
        self.accept(await self.request("POST", "/system/roles", body=body), 422)
        body["ai_resources"].append(tool["parent"])
        role = self.accept(await self.request("POST", "/system/roles", body=body), 201)["id"]
        await self.assign_role(role)
        person = self.accept(await self.request("GET", "/me", "employee"))
        self.assertIn(tool["key"].split(":",1)[1], [r["resource_id"] for r in person["resource_access"]])
        self.assertIn("credential:use", person["permissions"])

    async def test_menu_edit_updates_navigation_and_audit(self):
        rows = self.accept(await self.request("GET", "/system/menus"))
        row = next(row for row in rows if row["id"] == "205")
        body = self.menu_body(row, name="工具中心", sort_order=88)
        self.accept(await self.request("PUT", "/system/menus/205", body=body))
        current = self.accept(await self.request("GET", "/system/navigation"))
        self.assertEqual(next(item for item in current if item["id"] == "205")["name"], "工具中心")
        self.accept(await self.request("PUT", "/system/menus/205", body=body), 409)
        async with self.root_engine.connect() as connection:
            self.assertEqual(await connection.scalar(sa.select(sa.func.count()).select_from(auth_audit).where(
                auth_audit.c.action == "system:menu:save")), 1)

    async def test_hidden_or_disabled_parent_suppresses_descendants(self):
        rows = self.accept(await self.request("GET", "/system/menus"))
        row = next(row for row in rows if row["id"] == "20")
        self.accept(await self.request("PUT", "/system/menus/20", body=self.menu_body(row, visible=0)))
        paths = {item["path"] for item in self.accept(await self.request("GET", "/system/navigation"))}
        self.assertNotIn("/tools", paths)
        self.assertNotIn("/models", paths)

    async def test_menu_cycles_and_protected_routes_are_rejected(self):
        rows = self.accept(await self.request("GET", "/system/menus"))
        row = next(row for row in rows if row["id"] == "20")
        self.accept(await self.request("PUT", "/system/menus/20", body=self.menu_body(row, parent_id=20)), 422)
        row = next(row for row in rows if row["id"] == "304")
        self.accept(await self.request("PUT", "/system/menus/304", body=self.menu_body(row, visible=0)), 409)

    async def test_unknown_route_icon_and_duplicate_page_are_rejected(self):
        rows = self.accept(await self.request("GET", "/system/menus"))
        body = self.menu_body(next(row for row in rows if row["id"] == "205"))
        for changes in ({"path": "https://external.invalid"}, {"icon": "arbitrary-script"}, {"parent_id": 101}):
            self.accept(await self.request("POST", "/system/menus", body=body | changes), 422)
        self.accept(await self.request("POST", "/system/menus", body=body), 409)

    async def test_directory_create_and_prevent_conversion_with_children(self):
        body = dict(name="新目录", status=1, version=0, parent_id=20, path="", icon="menu", kind=1, sort_order=1, visible=1)
        directory = self.accept(await self.request("POST", "/system/menus", body=body), 201)["id"]
        self.accept(await self.request("POST", "/system/menus", body=body | {"parent_id": directory}), 201)
        self.accept(await self.request("PUT", f"/system/menus/{directory}", body=body | {"kind": 2, "path": "/tools"}), 409)

    async def test_dictionary_type_item_persistence_and_enabled_lookup(self):
        body = dict(name="测试字典", code="test_dictionary", status=1, remark="", version=0)
        type_id = self.accept(await self.request("POST", "/system/dictionary-types", body=body), 201)["id"]
        item = dict(label="普通", value=1, sort_order=10, status=1, remark="", version=0)
        item_id = self.accept(await self.request("POST", f"/system/dictionary-types/{type_id}/items", body=item), 201)["id"]
        lookup = "/system/dictionaries/test_dictionary"
        self.assertEqual(self.accept(await self.request("GET", lookup, "employee")), [{"label": "普通", "value": 1}])
        self.accept(await self.request("PUT", f"/system/dictionary-types/{type_id}/items/{item_id}", body=item | {"status": 0}))
        self.assertEqual(self.accept(await self.request("GET", lookup, "employee")), [])
        self.accept(await self.request("PUT", f"/system/dictionary-types/{type_id}/items/{item_id}", body=item | {"version": 1}))
        self.accept(await self.request("PUT", f"/system/dictionary-types/{type_id}", body=body | {"status": 0}))
        self.assertEqual(self.accept(await self.request("GET", lookup, "employee")), [])

    async def test_dictionary_uniqueness_immutable_values_version_and_rollback(self):
        body = dict(label="唯一值", value=88, sort_order=0, status=1, remark="", version=0)
        endpoint = "/system/dictionary-types/1/items"
        item_id = self.accept(await self.request("POST", endpoint, body=body), 201)["id"]
        self.accept(await self.request("POST", endpoint, body=body), 409)
        self.accept(await self.request("PUT", endpoint + "/" + item_id, body=body | {"value": 89}), 422)
        self.accept(await self.request("PUT", endpoint + "/" + item_id, body=body | {"version": 8}), 409)
        self.accept(await self.request("POST", endpoint, body=body | {"value": 0}), 422)
        self.accept(await self.request("POST", "/system/dictionary-types/999999/items", body=body), 404)
        async with self.root_engine.connect() as connection:
            self.assertEqual(await connection.scalar(sa.select(sa.func.count()).select_from(auth_audit).where(
                auth_audit.c.action == "system:dictionary:item:save")), 1)

    async def test_delegated_dictionary_writer_and_revoked_permission(self):
        role = await self.new_role()
        await self.assign_role(role)
        body = dict(name="受托字典", code="delegated", status=1, remark="", version=0)
        self.accept(await self.request("POST", "/system/dictionary-types", "employee", body), 201)
        self.accept(await self.request("PUT", f"/system/roles/{role}", body=self.role_body() | {"permissions": [], "version": 0}))
        self.accept(await self.request("POST", "/system/dictionary-types", "employee", body | {"code": "revoked"}), 401)
        await self.login("employee")
        self.accept(await self.request("POST", "/system/dictionary-types", "employee", body | {"code": "revoked"}), 403)

    async def test_manual_identity_mutations_are_removed(self):
        for method, path in [("POST", "/users"), ("PUT", f"/users/{self.employee}"),
            ("POST", f"/users/{self.employee}/password"),
            ("POST", "/departments"), ("PUT", "/departments/10")]:
            response = await self.request(method, path, body={})
            self.assertIn(response.status_code, {404, 405}, response.text)

    async def test_employee_and_admin_change_password_keep_current_and_revoke_other_sessions(self):
        for user in ("employee", "admin"):
            old_cookie = self.cookies[user]
            response = await self.request("POST", "/auth/local/password", user, {
                "current_password": self.password, "new_password": "synthetic-changed-password"})
            self.accept(response, 204)
            new_cookie = response.cookies["blm_session"]
            self.assertNotEqual(new_cookie, old_cookie)
            self.accept(await self.request("GET", "/me", user, headers={"Cookie": "blm_session=" + old_cookie}), 401)
            self.cookies[user] = new_cookie
            self.accept(await self.request("GET", "/me", user))
            async with self.root_engine.connect() as connection:
                credential = (await connection.execute(sa.select(local_credential).where(
                    local_credential.c.user_id == getattr(self, user)))).mappings().one()
                self.assertTrue(verify_password("synthetic-changed-password", credential["password_hash"]))
                self.assertFalse(verify_password(self.password, credential["password_hash"]))
                self.assertIsNotNone(credential["password_changed_at"])
            self.accept(await self.request("POST", "/auth/local/login", user, {
                "username": "test_" + user, "password": self.password}), 401)
            self.accept(await self.request("POST", "/auth/local/login", user, {
                "username": "test_" + user, "password": "synthetic-changed-password"}))

    async def test_wrong_current_password_preserves_session_and_credential(self):
        self.accept(await self.request("POST", "/auth/local/password", "employee", {
            "current_password": "synthetic-wrong", "new_password": "synthetic-new"}), 400)
        self.accept(await self.request("GET", "/me", "employee"))
        async with self.root_engine.connect() as connection:
            digest = await connection.scalar(sa.select(local_credential.c.password_hash).where(
                local_credential.c.user_id == self.employee))
            self.assertTrue(verify_password(self.password, digest))

    async def test_feishu_default_password_initializes_once_and_profile_advertises_login(self):
        async with self.root_engine.begin() as connection:
            await connection.execute(local_credential.delete().where(local_credential.c.user_id == self.employee))
        profile = self.accept(await self.request("GET", "/me/profile", "employee"))
        self.assertIn("账号密码", profile["login_methods"])
        self.accept(await self.request("POST", "/auth/local/login", "employee", {
            "username": "test_employee", "password": "synthetic-wrong"}), 401)
        async with self.root_engine.connect() as connection:
            self.assertEqual(await connection.scalar(sa.select(sa.func.count()).select_from(local_credential).where(
                local_credential.c.user_id == self.employee)), 0)
        for _ in range(2):
            self.accept(await self.request("POST", "/auth/local/login", "employee", {
                "username": "test_employee", "password": "test_employee"}))
        async with self.root_engine.connect() as connection:
            credentials = (await connection.execute(sa.select(local_credential).where(
                local_credential.c.user_id == self.employee))).mappings().all()
            self.assertEqual(len(credentials), 1)
            self.assertTrue(verify_password("test_employee", credentials[0]["password_hash"]))
            self.assertEqual(await connection.scalar(sa.select(sa.func.count()).select_from(auth_audit).where(
                auth_audit.c.action == "auth:password:initialize")), 1)

    async def test_feishu_can_change_default_password_before_first_password_login(self):
        async with self.root_engine.begin() as connection:
            await connection.execute(local_credential.delete().where(local_credential.c.user_id == self.employee))
        response = await self.request("POST", "/auth/local/password", "employee", {
            "current_password": "test_employee", "new_password": "synthetic-first-change"})
        self.accept(response, 204)
        self.cookies["employee"] = response.cookies["blm_session"]
        self.accept(await self.request("GET", "/me", "employee"))
        self.accept(await self.request("POST", "/auth/local/login", "employee", {
            "username": "test_employee", "password": "test_employee"}), 401)
        self.accept(await self.request("POST", "/auth/local/login", "employee", {
            "username": "test_employee", "password": "synthetic-first-change"}))

    async def test_default_password_never_overwrites_existing_disabled_or_deleted_credential(self):
        for changes in ({}, {"status": 0}, {"is_deleted": 1}):
            async with self.root_engine.begin() as connection:
                await connection.execute(local_credential.update().where(local_credential.c.user_id == self.employee)
                    .values(status=1, is_deleted=0))
                if changes:
                    await connection.execute(local_credential.update().where(local_credential.c.user_id == self.employee).values(**changes))
            self.accept(await self.request("POST", "/auth/local/login", "employee", {
                "username": "test_employee", "password": "test_employee"}), 401)
            async with self.root_engine.connect() as connection:
                digest = await connection.scalar(sa.select(local_credential.c.password_hash).where(
                    local_credential.c.user_id == self.employee))
                self.assertEqual(digest, self.password_hash)

    async def test_inactive_employee_or_feishu_binding_cannot_initialize_password(self):
        async with self.root_engine.begin() as connection:
            await connection.execute(local_credential.delete().where(local_credential.c.user_id == self.employee))
        for status, binding_status in ((0, 1), (2, 1), (1, 0)):
            async with self.root_engine.begin() as connection:
                await connection.execute(platform_user.update().where(platform_user.c.id == self.employee).values(status=status))
                await connection.execute(feishu_identity.update().where(feishu_identity.c.user_id == self.employee).values(status=binding_status))
            self.accept(await self.request("POST", "/auth/local/login", "employee", {
                "username": "test_employee", "password": "test_employee"}), 401)
        async with self.root_engine.connect() as connection:
            self.assertEqual(await connection.scalar(sa.select(sa.func.count()).select_from(local_credential).where(
                local_credential.c.user_id == self.employee)), 0)

    async def test_cross_origin_write_rejected(self):
        self.accept(await self.request("POST", "/system/roles", body=self.role_body(),
            headers={"Origin": "https://external.invalid"}), 403)

    def directory_snapshot(self, users=None):
        return feishu_directory.DirectorySnapshot.model_validate(dict(departments={
            "od-parent": department("od-parent", "0"), "od-child": department(),
        }, users=users if users is not None else {"ou_new": employee("ou_new")}))

    async def sync_directory(self, snapshot=None, user="admin", headers=None):
        self.app.state.settings = ServiceSettings.model_validate(
            self.app.state.settings.model_dump() | {"feishu_app_secret": "synthetic-secret"})
        with patch.object(feishu_directory, "fetch_directory", new=AsyncMock(
                return_value=snapshot or self.directory_snapshot())):
            return await self.request("POST", "/auth/feishu/directory/sync", user=user, headers=headers)

    async def test_directory_sync_creates_hierarchy_and_employee_once_without_password(self):
        first = self.accept(await self.sync_directory())
        self.assertEqual(first["created_users"], 1)
        second = self.accept(await self.sync_directory())
        self.assertEqual((second["created_users"], second["updated_users"]), (0, 0))
        depts = self.accept(await self.request("GET", "/departments"))
        self.assertEqual(len(depts), 2)
        self.assertEqual(len([row for row in depts if row["parent_id"] == "0"]), 1)
        child = next(row for row in depts if row["parent_id"] != "0")
        self.assertIn(child["parent_id"], {row["id"] for row in depts})
        async with self.root_engine.connect() as connection:
            user_id = await connection.scalar(sa.select(feishu_identity.c.user_id).where(feishu_identity.c.open_id == "ou_new"))
            self.assertEqual(await connection.scalar(sa.select(sa.func.count()).select_from(local_credential)
                .where(local_credential.c.user_id == user_id)), 0)
            self.assertEqual(list((await connection.scalars(sa.select(auth_user_role.c.role_id)
                .where(auth_user_role.c.user_id == user_id))).all()), [1])
            self.assertEqual(await connection.scalar(sa.select(platform_user.c.admin).where(platform_user.c.id == self.admin)), 1)

    async def test_directory_department_change_revokes_old_session_and_preserves_roles(self):
        snapshot = self.directory_snapshot({"ou_" + str(self.employee): employee("ou_" + str(self.employee))})
        self.assertEqual(self.accept(await self.sync_directory(snapshot))["updated_users"], 1)
        self.accept(await self.request("GET", "/me", user="employee"), 401)
        async with self.root_engine.connect() as connection:
            self.assertEqual(list((await connection.scalars(sa.select(auth_user_role.c.role_id)
                .where(auth_user_role.c.user_id == self.employee))).all()), [1])
            self.assertNotEqual(await connection.scalar(sa.select(platform_user.c.department_id)
                .where(platform_user.c.id == self.employee)), 0)

    async def test_directory_freeze_disables_but_missing_employee_is_preserved(self):
        snapshot = self.directory_snapshot({"ou_" + str(self.employee): employee("ou_" + str(self.employee), is_frozen=True)})
        result = self.accept(await self.sync_directory(snapshot))
        self.assertEqual((result["disabled_users"], result["missing_users"]), (1, 1))
        self.accept(await self.request("GET", "/me", user="employee"), 401)
        self.accept(await self.request("GET", "/me"))
        repeated = self.accept(await self.sync_directory(snapshot))
        self.assertEqual(repeated["disabled_users"], 0)

    async def test_directory_reactivation_restores_status_without_new_role_assignment(self):
        key = "ou_" + str(self.employee)
        self.accept(await self.sync_directory(self.directory_snapshot({key: employee(key, is_resigned=True)})))
        self.accept(await self.sync_directory(self.directory_snapshot({key: employee(key)})))
        async with self.root_engine.connect() as connection:
            self.assertEqual(await connection.scalar(sa.select(platform_user.c.status).where(platform_user.c.id == self.employee)), 1)
            self.assertEqual(list((await connection.scalars(sa.select(auth_user_role.c.role_id)
                .where(auth_user_role.c.user_id == self.employee))).all()), [1])

    async def test_directory_read_failure_leaves_no_departments_or_sync_audit(self):
        self.app.state.settings = ServiceSettings.model_validate(self.app.state.settings.model_dump() | {"feishu_app_secret": "synthetic-secret"})
        with patch.object(feishu_directory, "fetch_directory", new=AsyncMock(side_effect=AppError(
                502, "feishu_permission_denied", "合成权限不足"))):
            self.accept(await self.request("POST", "/auth/feishu/directory/sync"), 502)
        async with self.root_engine.connect() as connection:
            self.assertEqual(await connection.scalar(sa.select(sa.func.count()).select_from(auth_department)), 0)
            self.assertEqual(await connection.scalar(sa.select(sa.func.count()).select_from(auth_audit)
                .where(auth_audit.c.action == "feishu:directory:sync")), 0)

    async def test_directory_write_failure_rolls_back_whole_snapshot(self):
        with patch.object(feishu_directory, "audit_change", new=AsyncMock(side_effect=AppError(
                503, "synthetic_write_failure", "合成写入失败"))):
            self.accept(await self.sync_directory(), 503)
        async with self.root_engine.connect() as connection:
            self.assertEqual(await connection.scalar(sa.select(sa.func.count()).select_from(auth_department)), 0)
            self.assertEqual(await connection.scalar(sa.select(sa.func.count()).select_from(feishu_identity)
                .where(feishu_identity.c.open_id == "ou_new")), 0)

    async def test_directory_only_platform_admin_and_same_origin_can_sync(self):
        with patch.object(feishu_directory, "fetch_directory", new=AsyncMock()) as fetch:
            self.accept(await self.request("POST", "/auth/feishu/directory/sync", user="employee"), 403)
            self.accept(await self.request("POST", "/auth/feishu/directory/sync",
                headers={"Origin": "https://external.invalid"}), 403)
        fetch.assert_not_awaited()

    async def test_directory_disabled_identity_is_not_reenabled(self):
        async with self.root_engine.begin() as connection:
            await connection.execute(feishu_identity.update().where(feishu_identity.c.user_id == self.employee).values(status=0))
        key = "ou_" + str(self.employee)
        result = self.accept(await self.sync_directory(self.directory_snapshot({key: employee(key)})))
        self.assertEqual((result["skipped_users"], result["updated_users"]), (1, 0))

    async def test_directory_tree_masks_parent_outside_employee_scope(self):
        self.accept(await self.sync_directory())
        departments = self.accept(await self.request("GET", "/departments"))
        child = int(next(row for row in departments if row["parent_id"] != "0")["id"])
        async with self.root_engine.begin() as connection:
            await connection.execute(auth_user_role.insert().values(id=secrets.randbelow(2**63 - 1) + 1,
                user_id=self.employee, role_id=2))
            await connection.execute(auth_managed_department.insert().values(id=secrets.randbelow(2**63 - 1) + 1,
                user_id=self.employee, department_id=child))
        await self.login("employee")
        visible = self.accept(await self.request("GET", "/departments", user="employee"))
        self.assertEqual(len(visible), 1)
        self.assertEqual((visible[0]["parent_id"], visible[0]["parent_outside_scope"]), ("0", True))

    async def test_directory_rechecks_administrator_after_fetch(self):
        self.app.state.settings = ServiceSettings.model_validate(
            self.app.state.settings.model_dump() | {"feishu_app_secret": "synthetic-secret"})

        async def fetch(settings):
            async with self.root_engine.begin() as connection:
                await connection.execute(platform_user.update().where(platform_user.c.id == self.admin)
                    .values(session_version=platform_user.c.session_version + 1))
            return self.directory_snapshot()

        with patch.object(feishu_directory, "fetch_directory", side_effect=fetch):
            self.accept(await self.request("POST", "/auth/feishu/directory/sync"), 403)
        async with self.root_engine.connect() as connection:
            self.assertEqual(await connection.scalar(sa.select(sa.func.count()).select_from(auth_department)), 0)

    async def test_directory_unactivated_employee_is_listed_updated_and_enabled_only_after_sync(self):
        key = "ou_pending"
        snapshot = self.directory_snapshot({key: employee(key, is_activated=False)})
        result = self.accept(await self.sync_directory(snapshot))
        self.assertEqual((result["created_users"], result["skipped_users"]), (1, 0))
        people = self.accept(await self.request("GET", "/users"))["items"]
        pending = next(row for row in people if row["status"] == 2)
        self.assertNotEqual(pending["department_id"], "0")
        self.assertEqual(pending["role_ids"], [1])
        self.assertEqual(self.accept(await self.sync_directory(snapshot))["updated_users"], 0)
        snapshot.users[key].name = "更新后的未激活员工"
        self.assertEqual(self.accept(await self.sync_directory(snapshot))["updated_users"], 1)
        factory = self.app.state.storage.session_factory
        async with factory() as session:
            with self.assertRaises(AppError) as failure:
                await internal.inspect_key_owner(int(pending["id"]), session, Response(), SimpleNamespace(app=self.app))
            self.assertEqual(failure.exception.code, "principal_unavailable")
        self.accept(await self.sync_directory(self.directory_snapshot({key: employee(key)})))
        async with factory() as session:
            enabled = await internal.inspect_key_owner(int(pending["id"]), session, Response(), SimpleNamespace(app=self.app))
            self.assertEqual(enabled.id, pending["id"])
            self.assertEqual(list((await session.scalars(sa.select(auth_user_role.c.role_id)
                .where(auth_user_role.c.user_id == int(pending["id"]))))), [1])
        self.assertEqual(self.accept(await self.sync_directory(self.directory_snapshot({key: employee(key)})))["created_users"], 0)

    async def test_directory_unactivated_existing_employee_revokes_web_password_and_key_access(self):
        key = "ou_" + str(self.employee)
        result = self.accept(await self.sync_directory(self.directory_snapshot({key: employee(key, is_activated=False)})))
        self.assertEqual(result["updated_users"], 1)
        self.accept(await self.request("GET", "/me", user="employee"), 401)
        self.accept(await self.request("POST", "/auth/local/login", body={
            "username": "test_employee", "password": self.password}), 401)
        async with self.app.state.storage.session_factory() as session:
            self.assertEqual(await session.scalar(sa.select(platform_user.c.status)
                .where(platform_user.c.id == self.employee)), 2)
            with self.assertRaises(AppError) as failure:
                await internal.inspect_key_owner(self.employee, session, Response(), SimpleNamespace(app=self.app))
            self.assertEqual(failure.exception.code, "principal_unavailable")

    async def test_directory_frozen_unactivated_employee_stays_disabled(self):
        key = "ou_" + str(self.employee)
        result = self.accept(await self.sync_directory(self.directory_snapshot({
            key: employee(key, is_activated=False, is_frozen=True),
            "ou_frozen_new": employee("ou_frozen_new", is_activated=False, is_frozen=True)})))
        self.assertEqual((result["disabled_users"], result["created_users"], result["skipped_users"]), (1, 0, 1))
        async with self.root_engine.connect() as connection:
            self.assertEqual(await connection.scalar(sa.select(platform_user.c.status)
                .where(platform_user.c.id == self.employee)), 0)

    async def test_multi_department_and_ancestor_filter_return_each_employee_once(self):
        snapshot = self.directory_snapshot({
            "ou_multi": employee("ou_multi", ["od-parent", "od-child", "od-child"]),
            "ou_pending": employee("ou_pending", ["od-child"], is_activated=False),
        })
        self.assertEqual(self.accept(await self.sync_directory(snapshot))["created_users"], 2)
        departments = self.accept(await self.request("GET", "/departments"))
        parent = next(d for d in departments if d["parent_id"] == "0")
        child = next(d for d in departments if d["parent_id"] != "0")
        for dept in (parent, child):
            data = self.accept(await self.request("GET", "/users?department_id=" + dept["id"]))
            self.assertEqual(data["total"], 2)
            multi = next(u for u in data["items"] if len(u["department_ids"]) == 2)
            self.assertEqual(multi["department_id"], parent["id"])
            self.assertEqual(set(multi["department_ids"]), {parent["id"], child["id"]})
            self.assertEqual(sum(u["status"] == 2 for u in data["items"]), 1)
        limited = self.accept(await self.request("GET", "/users?department_id=" + parent["id"], user="employee"))
        self.assertEqual(limited["total"], 0)
        await self.assign_role(2, [parent["id"]])
        managed = self.accept(await self.request("GET", "/users?department_id=" + parent["id"], user="employee"))
        self.assertEqual(managed["total"], 1)
        self.assertEqual(managed["items"][0]["department_id"], parent["id"])
        second = self.accept(await self.sync_directory(snapshot))
        self.assertEqual((second["created_users"], second["updated_users"]), (0, 0))

    async def test_secondary_department_removal_preserves_primary_scope_and_session(self):
        snapshot = self.directory_snapshot({"ou_multi": employee("ou_multi", ["od-parent", "od-child"])})
        self.accept(await self.sync_directory(snapshot))
        departments = self.accept(await self.request("GET", "/departments"))
        child = next(d for d in departments if d["parent_id"] != "0")
        async with self.root_engine.connect() as connection:
            before = (await connection.execute(sa.select(platform_user).where(
                platform_user.c.username.startswith("fs_")))).mappings().one()
        snapshot.users["ou_multi"].department_ids = ["od-parent"]
        self.assertEqual(self.accept(await self.sync_directory(snapshot))["updated_users"], 1)
        self.assertEqual(self.accept(await self.request("GET", "/users?department_id=" + child["id"]))["total"], 0)
        async with self.root_engine.connect() as connection:
            after = (await connection.execute(sa.select(platform_user).where(
                platform_user.c.id == before["id"]))).mappings().one()
            self.assertEqual(after["session_version"], before["session_version"])
            self.assertEqual(after["department_id"], before["department_id"])
            self.assertEqual(await connection.scalar(sa.select(sa.func.count()).select_from(auth_user_department)
                .where(auth_user_department.c.user_id == before["id"])), 1)

    async def test_feishu_login_preserves_all_department_memberships(self):
        from blm_ai_platform.auth_service import feishu
        snapshot = self.directory_snapshot({"ou_" + str(self.employee): employee(
            "ou_" + str(self.employee), ["od-parent", "od-child"])})
        self.accept(await self.sync_directory(snapshot))
        profile = snapshot.users["ou_" + str(self.employee)]
        identity = feishu.FeishuUser(open_id=profile.open_id, tenant_key="fixture", name=profile.name)
        async with async_sessionmaker(self.engine, expire_on_commit=False)() as session:
            await feishu.synchronize_employee(session, self.app.state.settings, identity, profile,
                [(d, snapshot.departments[d].name) for d in profile.department_ids])
        async with self.root_engine.connect() as connection:
            self.assertEqual(await connection.scalar(sa.select(sa.func.count()).select_from(auth_user_department)
                .where(auth_user_department.c.user_id == self.employee)), 2)

    async def test_role_resource_union_and_revocation(self):
        from blm_ai_platform.auth_service import role_ai
        from blm_ai_platform.shared.authorization import resource_allowed

        keys = ["model:701", "skill:702", "agent:703", "mcp_server:704", "tool:704:read"]
        catalog = [dict(key=key) for key in keys]
        catalog[-1]["parent"] = keys[-2]
        with patch.object(role_ai, "options", AsyncMock(return_value=catalog)):
            body = self.role_body() | {"version":0, "ai_resources":keys}
            role = self.accept(await self.request("POST", "/system/roles", body=body), 201)["id"]
            await self.assign_role(role)
            actor = SimpleNamespace(**self.accept(await self.request("GET", "/me", "employee")))
            for kind, key, action in [("model","701","invoke"), ("skill","702","use"),
                    ("agent","703","run"), ("mcp_server","704","use_credential"), ("tool","704:read","call")]:
                self.assertTrue(resource_allowed(actor, kind, key, action))
                self.assertFalse(resource_allowed(actor, kind, key+"9", action))
            self.accept(await self.request("PUT", f"/system/roles/{role}", body=body | {"ai_resources":keys[:1]}))
            after = SimpleNamespace(**await self.login("employee"))
            self.assertTrue(resource_allowed(after, "model", "701", "invoke"))
            self.assertFalse(resource_allowed(after, "tool", "704:read", "call"))
            self.assertFalse(resource_allowed(after, "agent", "703", "run"))

    async def test_role_delete_protects_members_and_builtin(self):
        role = await self.new_role()
        await self.assign_role(role)
        self.accept(await self.request("DELETE", f"/system/roles/{role}?version=0"), 409)
        self.accept(await self.request("DELETE", "/system/roles/4?version=0"), 403)
        self.accept(await self.request("PUT", f"/users/{self.employee}/roles",
            body={"role_ids":[1], "version":1}), 204)
        self.accept(await self.request("DELETE", f"/system/roles/{role}?version=0"), 204)
        self.assertNotIn(role, [r["id"] for r in self.accept(await self.request("GET", "/system/roles"))])


if __name__ == "__main__":
    unittest.main()

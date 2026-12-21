"""系统管理真实MySQL回归；Redis使用内存替身，数据库及临时账号沿用隔离夹具"""

import asyncio
from pathlib import Path
import secrets
from types import SimpleNamespace
import unittest

import httpx
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import async_sessionmaker

from test_model_access import AccessMySQLFixture
from blm_ai_platform.auth_service import management, routes, system
from blm_ai_platform.auth_service.models import (
    auth_audit, auth_role, auth_user_role, insert_local_account, local_credential, metadata, platform_user,
)
from blm_ai_platform.auth_service.passwords import hash_password
from blm_ai_platform.auth_service.system_models import dict_item, dict_type, role_menu, role_permission, system_menu
from blm_ai_platform.shared.app_factory import create_service_app
from blm_ai_platform.shared.db.connection import create_mysql_engine
from blm_ai_platform.shared.settings import ServiceSettings


class MemorySessions:
    """替代Redis网络边界，不替代实际登录、密码、会话版本与权限加载"""

    def __init__(self):
        self.values = {}

    async def get(self, key):
        return self.values.get(key)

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
                for name in ("20261220_0003_identity_grants.sql", "20261221_0007_system_grants.sql"):
                    source = (Path(__file__).resolve().parents[1] / "sql" / name).read_text(encoding="utf-8")
                    for line in source.splitlines():
                        if line.startswith("GRANT "):
                            sql = line.replace("blm_ai_platform.", f"`{cls.database}`.")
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
            await session.commit()
        self.engine = create_mysql_engine(self.root_settings.model_copy(update={
            "database": self.database, "username": self.runtime_user, "password": self.runtime_password,
        }))
        self.addAsyncCleanup(self.engine.dispose)
        self.app = create_service_app("auth-service", description="isolated system management", settings=ServiceSettings(
            service_name="auth-service", environment="test", storage_required=False, log_level="ERROR"))
        self.app.include_router(routes.router)
        self.app.include_router(management.router)
        self.app.include_router(system.router)
        self.app.state.storage = SimpleNamespace(session_factory=async_sessionmaker(self.engine, expire_on_commit=False),
            redis=MemorySessions(), redis_key=lambda value: "test:" + value)
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app, raise_app_exceptions=False), base_url="http://test")
        self.addAsyncCleanup(self.client.aclose)
        self.cookies = {}
        await self.login("admin")
        await self.login("employee")

    async def login(self, user):
        response = await self.client.post("/api/v1/auth/local/login", json={"username": "test_" + user, "password": self.password},
            headers={"Origin": "http://test", "X-Requested-With": "XMLHttpRequest", "Cookie": ""})
        self.accept(response)
        self.cookies[user] = response.cookies["blm_session"]
        return response.json()

    async def request(self, method, path, user="admin", body=None, headers=None):
        return await self.client.request(method, "/api/v1" + path, json=body, headers={
            "Origin": "http://test", "X-Requested-With": "XMLHttpRequest", "Cookie": "blm_session=" + self.cookies[user],
            **(headers or {}),
        })

    def role_body(self, **changes):
        return dict(name="字典维护员", code="dictionary_editor", status=1, remark="隔离配置", version=0,
                    permissions=["system:dict:manage"], menu_ids=[101, 305], **changes)

    def menu_body(self, row, **changes):
        return {key: row[key] for key in ("name", "status", "version", "parent_id", "path", "icon", "kind", "sort_order", "visible")} | changes

    async def new_role(self):
        return self.accept(await self.request("POST", "/system/roles", body=self.role_body()), 201)["id"]

    async def assign_role(self, role):
        self.accept(await self.request("PUT", f"/users/{self.employee}/roles", body={
            "role_ids": [role], "managed_department_ids": [], "version": 0}), 204)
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

    async def test_invalid_password_is_rejected(self):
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
        self.assertNotIn("/models", paths)
        self.assertNotIn("/menus", paths)
        self.assertEqual(len(self.accept(await self.request("GET", "/system/navigation"))), 22)

    async def test_role_create_assign_persists_and_revokes_old_session(self):
        role = await self.new_role()
        old = self.cookies["employee"]
        await self.assign_role(role)
        person = self.accept(await self.request("GET", "/me", "employee"))
        self.assertEqual(person["role_ids"], [role])
        self.assertEqual(person["permissions"], ["system:dict:manage"])
        self.accept(await self.request("GET", "/me", "employee", headers={"Cookie": "blm_session=" + old}), 401)
        paths = {row["path"] for row in self.accept(await self.request("GET", "/system/navigation", "employee"))}
        self.assertEqual(paths, {"", "/", "/dictionaries"})
        self.accept(await self.request("GET", "/system/dictionary-types", "employee"))
        self.accept(await self.request("GET", "/system/roles", "employee"), 403)

    async def test_role_disable_revokes_session_and_removes_access(self):
        role = await self.new_role()
        await self.assign_role(role)
        self.accept(await self.request("PUT", f"/system/roles/{role}", body=self.role_body() | {"status": 0}))
        self.accept(await self.request("GET", "/me", "employee"), 401)
        person = await self.login("employee")
        self.assertEqual(person["permissions"], [])
        self.assertEqual(person["role_ids"], [])
        self.accept(await self.request("GET", "/system/dictionary-types", "employee"), 403)

    async def test_role_replacement_uses_upsert_without_delete_grant(self):
        role = await self.new_role()
        self.accept(await self.request("PUT", f"/system/roles/{role}", body=self.role_body() | {
            "permissions": ["user:read"], "menu_ids": [101, 301]}))
        self.accept(await self.request("PUT", f"/system/roles/{role}", body=self.role_body() | {"version": 1}))
        async with self.root_engine.connect() as connection:
            rows = (await connection.execute(sa.select(role_permission.c.permission).where(
                role_permission.c.role_id == role, role_permission.c.is_deleted == 0))).scalars().all()
        self.assertEqual(rows, ["system:dict:manage"])

    async def test_role_rejects_admin_actions_unknown_actions_and_missing_home(self):
        for changes in ({"permissions": ["user:manage"]}, {"permissions": ["unknown"]}, {"menu_ids": [305]},
                        {"menu_ids": [101, 999999]}, {"permissions": ["audit:read", "audit:read"]}):
            self.accept(await self.request("POST", "/system/roles", body=self.role_body() | changes), 422)

    async def test_role_encoding_conflict_immutable_code_and_stale_version(self):
        role = await self.new_role()
        self.accept(await self.request("POST", "/system/roles", body=self.role_body()), 409)
        self.accept(await self.request("PUT", f"/system/roles/{role}", body=self.role_body() | {"code": "another"}), 422)
        self.accept(await self.request("PUT", f"/system/roles/{role}", body=self.role_body() | {"version": 9}), 409)

    async def test_builtin_role_and_administrator_permissions_are_protected(self):
        rows = self.accept(await self.request("GET", "/system/roles"))
        for role in (1, 4):
            row = next(row for row in rows if row["id"] == role)
            body = {key: row[key] for key in ("name", "code", "status", "remark", "permissions", "menu_ids", "version")}
            self.accept(await self.request("PUT", f"/system/roles/{role}", body=body | {"status": 0}), 409)
            if role == 4:
                self.accept(await self.request("PUT", f"/system/roles/{role}", body=body | {"permissions": []}), 409)

    async def test_assign_disabled_or_missing_role_rejected(self):
        role = await self.new_role()
        self.accept(await self.request("PUT", f"/system/roles/{role}", body=self.role_body() | {"status": 0}))
        for value in (role, 999999):
            self.accept(await self.request("PUT", f"/users/{self.employee}/roles", body={
                "role_ids": [value], "managed_department_ids": [], "version": 0}), 422)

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
        self.accept(await self.request("PUT", f"/system/roles/{role}", body=self.role_body() | {"permissions": []}))
        self.accept(await self.request("POST", "/system/dictionary-types", "employee", body | {"code": "revoked"}), 401)
        await self.login("employee")
        self.accept(await self.request("POST", "/system/dictionary-types", "employee", body | {"code": "revoked"}), 403)

    async def test_short_password_create_login_change_and_old_session_revocation(self):
        response = self.accept(await self.request("POST", "/users", body={
            "username": "short_password", "display_name": "短密码员工", "password": "x"}), 201)
        self.assertFalse(response["admin"])
        logged = await self.request("POST", "/auth/local/login", body={"username": "short_password", "password": "x"})
        self.accept(logged)
        token = logged.cookies["blm_session"]
        self.accept(await self.request("POST", "/auth/local/password", body={"current_password": "x", "new_password": "y"},
            headers={"Cookie": "blm_session=" + token}), 204)
        self.accept(await self.request("GET", "/me", headers={"Cookie": "blm_session=" + token}), 401)
        self.accept(await self.request("POST", "/auth/local/login", body={"username": "short_password", "password": "y"}))

    async def test_cross_origin_write_rejected(self):
        self.accept(await self.request("POST", "/system/roles", body=self.role_body(),
            headers={"Origin": "https://external.invalid"}), 403)


if __name__ == "__main__":
    unittest.main()

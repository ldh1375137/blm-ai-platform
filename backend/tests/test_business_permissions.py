"""AMS绑定与实时权限的隔离验收，不连接或修改真实业务库"""

from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, MagicMock, patch

from pydantic import ValidationError

from blm_ai_platform.mcp_gateway import business, wms_database as source
from blm_ai_platform.shared.browser_auth import BrowserPrincipal
from blm_ai_platform.shared.errors import AppError


DIGEST = "a" * 64


def actor(admin=False):
    return BrowserPrincipal(id="201", username="fixture", display_name="合成用户", admin=admin)


def database(row=None):
    result = MagicMock()
    result.mappings.return_value.one_or_none.return_value = row
    return SimpleNamespace(execute=AsyncMock(return_value=result), rollback=AsyncMock(), commit=AsyncMock())


def request():
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(settings=object())))


def scope_input(**changes):
    return business.ScopeInput.model_validate(dict(dict(version=2, source_digest=DIGEST,
        binding={"id": "301"}, confirmed=True), **changes))


def stored(**changes):
    return dict(dict(id=201, business_user_id=301, source_digest=DIGEST, lock_version=2), **changes)


class ScopeInputTests(TestCase):
    def test_rejects_manual_resources_tenant_and_system(self):
        for key, value in [("owners", []), ("warehouses", []), ("tenant_id", "1"), ("system", "OMS")]:
            with self.subTest(key=key), self.assertRaises(ValidationError):
                scope_input(**{key: value})

    def test_binding_rejects_client_tenant_and_system(self):
        for key in ("tenant_id", "system"):
            with self.subTest(key=key), self.assertRaises(ValidationError):
                business.ScopeInput.model_validate(dict(version=0, source_digest=DIGEST,
                    binding={"id": "301", key: "1"}, confirmed=True))


class BindingTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.config = patch.object(business, "source_settings", return_value=(object(), DIGEST))
        self.config.start()
        self.addCleanup(self.config.stop)

    async def test_unbound_employee_and_platform_admin_receive_no_resources(self):
        for admin in (False, True):
            with self.subTest(admin=admin), patch.object(business, "user_scope", new_callable=AsyncMock) as resolve:
                result = await business.effective_scope(database(), object(), actor(admin))
                self.assertFalse(result["all_resources"])
                self.assertFalse(result["owners_all"])
                self.assertFalse(result["warehouses_all"])
                self.assertEqual(result["owners"], [])
                self.assertEqual(result["warehouses"], [])
                resolve.assert_not_awaited()

    async def test_changed_source_preserves_identity_but_does_not_resolve_permissions(self):
        with patch.object(business, "user_scope", new_callable=AsyncMock) as resolve:
            result = await business.effective_scope(database(stored(source_digest="b" * 64)), object(), actor(True))
            self.assertTrue(result["source_changed"])
            self.assertEqual(result["binding"], {"id": "301"})
            self.assertFalse(result["all_resources"])
            resolve.assert_not_awaited()

    async def test_inactive_identity_preserves_binding_and_fails_closed(self):
        with patch.object(business, "user_scope", new_callable=AsyncMock,
            side_effect=AppError(403, "business_user_inactive", "绑定账号停用")):
            result = await business.effective_scope(database(stored()), object(), actor(True))
            self.assertEqual(result["binding_error"], "绑定账号停用")
            self.assertEqual(result["binding"], {"id": "301"})
            self.assertFalse(result["all_resources"])

    async def test_upstream_outage_is_not_reported_as_empty_permissions(self):
        with patch.object(business, "user_scope", new_callable=AsyncMock,
            side_effect=AppError(503, "wms_database_unavailable", "不可用")):
            with self.assertRaises(AppError) as caught:
                await business.effective_scope(database(stored()), object(), actor())
            self.assertEqual(caught.exception.status_code, 503)

    async def test_platform_admin_uses_bound_business_permissions_without_override(self):
        resolved = dict(owners_all=False, warehouses_all=False, all_resources=False, business_tenant_id=7,
            owners=[{"id": "11", "tenant_id": "7"}], warehouses=[])
        with patch.object(business, "user_scope", new_callable=AsyncMock, return_value=resolved):
            result = await business.effective_scope(database(stored()), object(), actor(True))
            self.assertFalse(result["owners_all"])
            self.assertEqual(result["owners"], resolved["owners"])
            self.assertNotIn("business_tenant_id", result)

    async def test_employee_cannot_manage_bindings_or_preview_other_accounts(self):
        db, req = database(), request()
        operations = [business.accounts(actor(), req), business.account_scope(301, actor(), req),
            business.user_binding(201, actor(), db, req),
            business.save_scope(201, scope_input(), actor(), db, req),
            business.bindings(actor(), db, req, ["201"])]
        for operation in operations:
            with self.assertRaises(AppError) as caught:
                await operation
            self.assertEqual(caught.exception.code, "mcp_admin_required")
        db.execute.assert_not_awaited()

    async def test_save_rejects_changed_source_before_database_write(self):
        db = database(stored())
        body = business.ScopeInput(version=2, source_digest="b" * 64, binding=None, confirmed=True)
        with patch.object(business, "target_principal", new_callable=AsyncMock):
            with self.assertRaises(AppError) as caught:
                await business.save_scope(201, body, actor(True), db, request())
        self.assertEqual(caught.exception.code, "business_source_changed")
        db.execute.assert_not_awaited()
        db.commit.assert_not_awaited()

    async def test_stale_version_uses_row_lock_and_never_writes_or_commits(self):
        db = database(stored(lock_version=3))
        with patch.object(business, "target_principal", new_callable=AsyncMock), \
            patch.object(business, "user_scope", new_callable=AsyncMock, return_value={"business_tenant_id": 7}):
            with self.assertRaises(AppError) as caught:
                await business.save_scope(201, scope_input(), actor(True), db, request())
        self.assertEqual(caught.exception.code, "business_scope_changed")
        self.assertEqual(db.execute.await_count, 1)
        self.assertIn("FOR UPDATE", str(db.execute.await_args.args[0]))
        db.commit.assert_not_awaited()

    async def test_save_rechecks_business_identity_instead_of_trusting_preview(self):
        db = database(stored())
        with patch.object(business, "target_principal", new_callable=AsyncMock), \
            patch.object(business, "user_scope", new_callable=AsyncMock,
                side_effect=AppError(403, "business_user_inactive", "已停用")) as resolve:
            with self.assertRaises(AppError):
                await business.save_scope(201, scope_input(), actor(True), db, request())
        resolve.assert_awaited_once()
        db.execute.assert_not_awaited()

    async def test_binding_update_audits_and_commits_with_new_version(self):
        db = database(stored())
        with patch.object(business, "target_principal", new_callable=AsyncMock), \
            patch.object(business, "user_scope", new_callable=AsyncMock, return_value={"business_tenant_id": 7}), \
            patch.object(business, "audit_action", new_callable=AsyncMock) as audit:
            result = await business.save_scope(201, scope_input(), actor(True), db, request())
        self.assertEqual(result, {"version": 3})
        values = db.execute.await_args.args[0].compile().params
        self.assertEqual(values["business_system"], "AMS")
        self.assertEqual(values["business_user_id"], 301)
        self.assertEqual(values["business_tenant_id"], 7)
        audit.assert_awaited_once()
        db.commit.assert_awaited_once()


class BusinessCursor:
    """按固定业务查询返回合成数据，记录SQL以核对租户和资源限制"""

    def __init__(self):
        self.calls = []
        self.rows = []
        self.user_status = 0
        self.roles = []
        self.post_roles = []
        self.menu_roles = []
        self.system_roles = []
        self.resource_ids = []
        self.permissions = []
        self.owner_ids = [11]
        self.warehouse_ids = [21]
        self.systems = [dict(id=9, tenant_id=7, is_data_permission=1)]
        self.definitions = [dict(id=1, resource_code="owner_id", resource_status=0),
            dict(id=2, resource_code="warehouse_id", resource_status=0)]

    async def execute(self, sql, params=None):
        self.calls.append((sql, params))
        if "FROM sys_systems_info" in sql:
            self.rows = self.systems
        elif "FROM sys_user WHERE" in sql:
            self.rows = [] if self.user_status is None else [dict(id=301, user_name="synthetic",
                nick_name="合成账号", status=self.user_status)]
        elif "FROM sys_role sr" in sql:
            self.rows = self.roles
        elif "FROM sys_user_post" in sql:
            self.rows = self.post_roles
        elif "FROM sys_role_menu" in sql:
            self.rows = [dict(role_id=value) for value in self.menu_roles]
        elif "FROM sys_role_system" in sql:
            self.rows = [dict(role_id=value) for value in self.system_roles]
        elif "FROM sys_role_data_resource" in sql:
            self.rows = [dict(data_resource_id=value) for value in self.resource_ids]
        elif "FROM sys_role_data_permission" in sql:
            self.rows = self.permissions
        elif "FROM sys_data_resource" in sql:
            self.rows = self.definitions
        elif "FROM sys_user_owner" in sql:
            self.rows = [dict(owner_id=value) for value in self.owner_ids]
        elif "FROM sys_user_warehouse" in sql:
            self.rows = [dict(warehouse_id=value) for value in self.warehouse_ids]
        elif "AS id FROM md_owner" in sql:
            self.rows = [dict(id=value) for value in self.owner_ids if value == 11]
        elif "AS id FROM md_warehouse" in sql:
            self.rows = [dict(id=value) for value in self.warehouse_ids if value == 21]
        elif "COUNT(*)" in sql:
            self.rows = [dict(total=1)]
        elif "AS code" in sql:
            self.rows = [dict(tenant_id=7, id=11, code="synthetic", name="合成资源", status=0)]
        else:
            raise AssertionError(f"Unexpected business SQL: {sql}")

    async def fetchall(self):
        return self.rows

    async def fetchone(self):
        return self.rows[0] if self.rows else None


class ResourceTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.cursor = BusinessCursor()

        @asynccontextmanager
        async def connection(*args):
            yield self.cursor

        self.connection = patch.object(source, "readonly_connection", connection)
        self.connection.start()
        self.addCleanup(self.connection.stop)

    def bound(self, **changes):
        return dict(dict(binding={"id": "301"}, source_changed=False, source_digest=DIGEST), **changes)

    async def test_unbound_and_changed_source_cannot_query_catalog(self):
        for scope in (self.bound(binding=None), self.bound(source_changed=True)):
            with self.subTest(scope=scope), self.assertRaises(AppError) as caught:
                await source.resource_page(object(), "owner", 1, "", scope)
            self.assertEqual(caught.exception.code, "business_binding_required")
        self.assertEqual(self.cursor.calls, [])

    async def test_normal_user_queries_only_granted_resources_in_ams_tenant(self):
        result = await source.resource_page(object(), "owner", 1, "abc%_", self.bound())
        self.assertEqual(result["total"], 1)
        sql, params = self.cursor.calls[-1]
        self.assertIn("tenant_id=%s", sql)
        self.assertIn("owner_id IN (%s)", sql)
        self.assertEqual(params, [7, "11", "abc=%=_%", "abc=%=_%", 20, 0])

    async def test_revocation_is_rechecked_on_next_query_without_cached_preview(self):
        await source.resource_page(object(), "owner", 1, "", self.bound())
        self.cursor.owner_ids = []
        self.cursor.calls.clear()
        result = await source.resource_page(object(), "owner", 1, "", self.bound())
        self.assertEqual(result["items"], [])
        self.assertFalse(any("COUNT(*)" in sql for sql, _ in self.cursor.calls))

    async def test_inactive_or_missing_business_user_blocks_catalog(self):
        for status in (1, None):
            self.cursor.user_status = status
            with self.subTest(status=status), self.assertRaises(AppError) as caught:
                await source.resource_page(object(), "owner", 1, "", self.bound())
            self.assertEqual(caught.exception.code, "business_user_inactive")

    async def test_business_admin_still_has_tenant_constraint(self):
        self.cursor.roles = [dict(id=5, role_key="superadmin", role_type=0)]
        await source.resource_page(object(), "owner", 1, "", self.bound())
        sql, params = self.cursor.calls[-1]
        self.assertIn("tenant_id=%s", sql)
        self.assertNotIn("owner_id IN", sql)
        self.assertEqual(params, [7, 20, 0])

    async def test_cross_tenant_or_invalid_resource_ids_are_filtered(self):
        self.cursor.owner_ids = [11, 99]
        result = await source.resolve_user_scope(self.cursor, {"id": "301"})
        self.assertEqual(result["owners"], [{"tenant_id": "7", "id": "11"}])
        sql, params = next((sql, params) for sql, params in self.cursor.calls if "AS id FROM md_owner" in sql)
        self.assertIn("tenant_id=%s", sql)
        self.assertEqual(params, [7, 11, 99])

    async def test_disabled_or_ambiguous_ams_policy_fails_closed(self):
        for systems in ([], [dict(id=9, tenant_id=7, is_data_permission=0)], self.cursor.systems * 2):
            self.cursor.systems = systems
            with self.subTest(systems=systems), self.assertRaises(AppError) as caught:
                await source.resolve_user_scope(self.cursor, {"id": "301"})
            self.assertEqual(caught.exception.code, "business_policy_unavailable")

    async def test_missing_or_invalid_resource_policy_fails_closed(self):
        for definitions in ([], [dict(id=1, resource_code="owner_id", resource_status=2),
            dict(id=2, resource_code="warehouse_id", resource_status=0)]):
            self.cursor.definitions = definitions
            with self.subTest(definitions=definitions), self.assertRaises(AppError):
                await source.resolve_user_scope(self.cursor, {"id": "301"})

    async def test_warehouse_query_uses_warehouse_grants(self):
        await source.resource_page(object(), "warehouse", 2, "", self.bound())
        sql, params = self.cursor.calls[-1]
        self.assertIn("warehouse_id IN (%s)", sql)
        self.assertEqual(params, [7, "21", 20, 20])

    async def test_data_role_requires_ams_system_association(self):
        self.cursor.roles = [dict(id=5, role_key="data", role_type=1)]
        self.cursor.owner_ids = []
        result = await source.resolve_user_scope(self.cursor, {"id": "301"})
        self.assertEqual(result["owners"], [])
        sql, params = next((sql, params) for sql, params in self.cursor.calls if "FROM sys_role_system" in sql)
        self.assertIn("srs.sys_id=%s", sql)
        self.assertEqual(params, [9, 5])
        self.assertFalse(any("FROM sys_role_data_permission" in sql for sql, _ in self.cursor.calls))

    async def test_ams_data_role_grants_are_merged_and_filtered(self):
        self.cursor.roles = [dict(id=5, role_key="data", role_type=1)]
        self.cursor.system_roles = [5]
        self.cursor.resource_ids = [1]
        self.cursor.permissions = [dict(data_resource_id=1, data_permission_code="11"),
            dict(data_resource_id=1, data_permission_code="99")]
        result = await source.resolve_user_scope(self.cursor, {"id": "301"})
        self.assertEqual(result["owners"], [{"tenant_id": "7", "id": "11"}])
        self.assertFalse(result["owners_all"])

    async def test_post_admin_requires_menu_association(self):
        self.cursor.post_roles = [dict(id=5, role_key="admin", role_type=0, post_role_type=0)]
        result = await source.resolve_user_scope(self.cursor, {"id": "301"})
        self.assertFalse(result["business_admin"])
        self.cursor.menu_roles = [5]
        result = await source.resolve_user_scope(self.cursor, {"id": "301"})
        self.assertTrue(result["business_admin"])

    async def test_invalid_role_resource_encoding_fails_closed(self):
        self.cursor.roles = [dict(id=5, role_key="data", role_type=1)]
        self.cursor.system_roles = [5]
        self.cursor.resource_ids = [1]
        self.cursor.permissions = [dict(data_resource_id=1, data_permission_code="all")]
        with self.assertRaises(AppError) as caught:
            await source.resolve_user_scope(self.cursor, {"id": "301"})
        self.assertEqual(caught.exception.code, "business_policy_invalid")

"""飞书与本地登录协议及手工维护入口关闭回归，不访问真实飞书或业务数据库"""

import hashlib
import json
import unittest
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit
from unittest.mock import AsyncMock, MagicMock, patch

import httpx

from test_system_management import MemorySessions
from blm_ai_platform.auth_service import feishu, management, routes
from blm_ai_platform.auth_service.models import auth_user_role, feishu_identity, local_credential, platform_user
from blm_ai_platform.shared.app_factory import create_service_app
from blm_ai_platform.shared.errors import AppError
from blm_ai_platform.shared.settings import ServiceSettings


class FeishuAuthTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.settings = ServiceSettings(service_name="auth-service", environment="test", storage_required=False,
            log_level="ERROR", feishu_app_id="cli_fixture", feishu_app_secret="synthetic-secret",
            feishu_tenant_key="fixture-tenant")
        self.app = create_service_app("auth-service", description="isolated feishu", settings=self.settings)
        for router in (routes.router, feishu.router, management.router):
            self.app.include_router(router)
        self.redis = MemorySessions()
        self.session = AsyncMock()

        async def database():
            yield self.session

        self.app.dependency_overrides[routes.get_db_session] = database
        self.app.state.storage = SimpleNamespace(redis=self.redis, redis_key=lambda value: "fixture:" + value)
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url="http://127.0.0.1:5137")
        self.addAsyncCleanup(self.client.aclose)
        self.account = routes.Account(id=101, username="fs_101", display_name="合成员工", status=1,
            admin=False, credential_status=1, session_version=1, department_id=0, role_ids=[1],
            permissions=["user:read", "department:read"], managed_department_ids=[])

    async def begin(self, **body):
        return await self.client.post("/api/v1/auth/feishu/authorize", json=body,
            headers={"X-Requested-With": "XMLHttpRequest", "Origin": "http://127.0.0.1:5137"})

    async def state(self):
        response = await self.begin(return_to="/organization")
        self.assertEqual(response.status_code, 200, response.text)
        return parse_qs(urlsplit(response.json()["url"]).query)["state"][0]

    async def test_authorize_is_bound_to_cookie_and_pkce_without_exposing_secret(self):
        response = await self.begin(return_to="/")
        self.assertEqual(response.status_code, 200)
        parsed = urlsplit(response.json()["url"])
        self.assertEqual(parsed.hostname, "accounts.feishu.cn")
        parameters = parse_qs(parsed.query)
        self.assertEqual(parameters["client_id"], ["cli_fixture"])
        self.assertEqual(parameters["target_tenant"], ["fixture-tenant"])
        self.assertEqual(parameters["code_challenge_method"], ["S256"])
        self.assertIn("HttpOnly", response.headers["set-cookie"])
        self.assertIn("SameSite=lax", response.headers["set-cookie"])
        self.assertNotIn("synthetic-secret", response.text)
        saved = json.loads(self.redis.values["fixture:feishu-state:" + hashlib.sha256(parameters["state"][0].encode()).hexdigest()])
        self.assertNotIn(saved["verifier"], response.text)

    async def test_authorize_rejects_external_return_destination(self):
        self.assertEqual((await self.begin(return_to="https://external.example")).status_code, 422)
        self.assertEqual(self.redis.values, {})

    async def test_authorize_rejects_cross_origin(self):
        response = await self.client.post("/api/v1/auth/feishu/authorize", json={},
            headers={"X-Requested-With": "XMLHttpRequest", "Origin": "https://external.example"})
        self.assertEqual(response.status_code, 403)

    async def test_authorize_requires_configuration(self):
        self.app.state.settings = self.settings.model_copy(update={"feishu_app_secret": None})
        self.assertEqual((await self.begin()).status_code, 503)

    async def test_local_lan_callback_is_used_in_authorization_url(self):
        callback = self.settings.feishu_redirect_uri
        self.app.state.settings = self.settings.model_copy(update={"environment": "local", "feishu_redirect_uri": callback})
        response = await self.begin()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(parse_qs(urlsplit(response.json()["url"]).query)["redirect_uri"], [callback])

    async def test_other_http_callback_hosts_are_rejected(self):
        self.app.state.settings = self.settings.model_copy(update={"feishu_redirect_uri":
            "http://external.example/api/v1/auth/feishu/callback"})
        self.assertEqual((await self.begin()).status_code, 503)

    async def test_production_requires_https_callback(self):
        self.app.state.settings = self.settings.model_copy(update={"environment": "production"})
        self.assertEqual((await self.begin()).status_code, 503)

    async def test_callback_rejects_missing_or_mismatched_state_without_contacting_feishu(self):
        with patch.object(feishu, "login_profile", new=AsyncMock()) as profile:
            response = await self.client.get("/api/v1/auth/feishu/callback?state=wrong&code=synthetic-code")
        self.assertEqual(response.status_code, 303)
        self.assertIn("invalid_oauth_state", response.headers["location"])
        profile.assert_not_awaited()

    async def test_callback_issues_cookie_and_consumes_state_only_once(self):
        state = await self.state()
        with patch.object(feishu, "login_profile", new=AsyncMock(return_value=(None, None, []))), \
             patch.object(feishu, "synchronize_employee", new=AsyncMock(return_value=self.account)):
            response = await self.client.get("/api/v1/auth/feishu/callback", params={"state": state, "code": "synthetic-code"})
            self.assertEqual(response.status_code, 303)
            self.assertEqual(response.headers["location"], "/organization")
            self.assertIn("HttpOnly", response.headers["set-cookie"])
            token = response.cookies["blm_session"]
            self.assertEqual(self.redis.values["fixture:session:" + hashlib.sha256(token.encode()).hexdigest()], "101:1")
            replay = await self.client.get("/api/v1/auth/feishu/callback", params={"state": state, "code": "synthetic-code"})
            self.assertIn("invalid_oauth_state", replay.headers["location"])

    async def test_callback_cancelled_authorization_never_exchanges_code(self):
        state = await self.state()
        with patch.object(feishu, "login_profile", new=AsyncMock()) as profile:
            response = await self.client.get("/api/v1/auth/feishu/callback", params={"state": state, "error": "access_denied"})
        self.assertIn("invalid_oauth_callback", response.headers["location"])
        profile.assert_not_awaited()

    async def test_callback_failure_never_exposes_upstream_body_or_tokens(self):
        state = await self.state()
        with patch.object(feishu, "login_profile", new=AsyncMock(side_effect=AppError(502, "feishu_unavailable", "synthetic-private-body"))):
            response = await self.client.get("/api/v1/auth/feishu/callback", params={"state": state, "code": "synthetic-code"})
        self.assertNotIn("synthetic-private-body", str(response.headers))
        self.assertNotIn("blm_session", response.cookies)
        self.session.rollback.assert_awaited()

    async def test_permission_failure_redirects_with_safe_error_code(self):
        state = await self.state()
        with patch.object(feishu, "login_profile", new=AsyncMock(side_effect=AppError(
                502, "feishu_permission_denied", "synthetic-private-body"))):
            response = await self.client.get("/api/v1/auth/feishu/callback",
                params={"state": state, "code": "synthetic-code"})
        self.assertIn("feishu_error=feishu_permission_denied", response.headers["location"])
        self.assertNotIn("synthetic-private-body", str(response.headers))
        self.assertNotIn("blm_session", response.cookies)
        self.session.rollback.assert_awaited()

    async def local_login(self, account):
        result = MagicMock()
        result.mappings.return_value.one_or_none.side_effect = [
            {"status": account.status, "session_version": account.session_version},
            {"password_hash": account.password_hash.get_secret_value(), "status": account.local_status,
             "tenant_id": 0, "is_deleted": 0},
        ]
        self.session.execute.return_value = result
        with patch.object(routes, "load_account", new=AsyncMock(return_value=account)):
            return await self.client.post("/api/v1/auth/local/login",
                json={"username": "local_fixture", "password": "synthetic-local-password"},
                headers={"X-Requested-With": "XMLHttpRequest"})

    async def test_local_login_without_feishu_configuration_issues_session_and_keeps_roles(self):
        from pydantic import SecretStr
        self.app.state.settings = self.settings.model_copy(update={"feishu_app_secret": None})
        account = self.account.model_copy(update={"username": "local_fixture", "local_status": 1,
            "password_hash": SecretStr(routes.hash_password("synthetic-local-password"))})
        response = await self.local_login(account)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn("HttpOnly", response.headers["set-cookie"])
        self.assertEqual(response.json()["role_ids"], [1])
        self.assertNotIn("password_hash", response.json())
        with patch.object(routes, "load_account", new=AsyncMock(return_value=account)):
            self.assertEqual((await self.client.get("/api/v1/me")).status_code, 200)
        await self.client.post("/api/v1/auth/logout", headers={"X-Requested-With": "XMLHttpRequest"})
        self.assertFalse(any(key.startswith("fixture:session:") for key in self.redis.values))

    async def test_local_login_rejects_missing_password_disabled_user_and_disabled_credential(self):
        from pydantic import SecretStr
        valid_hash = SecretStr(routes.hash_password("synthetic-local-password"))
        for updates in ({}, {"local_status": 1, "password_hash": SecretStr(routes.hash_password("wrong-password"))},
                        {"local_status": 0, "password_hash": valid_hash},
                        {"local_status": 1, "password_hash": valid_hash, "status": 0},
                        {"local_status": 1, "password_hash": valid_hash, "credential_status": 0}):
            response = await self.local_login(self.account.model_copy(update=updates))
            self.assertEqual(response.status_code, 401, response.text)
            self.assertNotIn("blm_session", response.cookies)

    async def test_local_session_version_change_revokes_existing_session(self):
        from pydantic import SecretStr
        account = self.account.model_copy(update={"local_status": 1,
            "password_hash": SecretStr(routes.hash_password("synthetic-local-password"))})
        self.assertEqual((await self.local_login(account)).status_code, 200)
        with patch.object(routes, "load_account", new=AsyncMock(return_value=account.model_copy(update={"session_version": 2}))):
            self.assertEqual((await self.client.get("/api/v1/me")).status_code, 401)
        self.assertFalse(any(key.startswith("fixture:session:") for key in self.redis.values))

    async def test_local_login_requires_same_origin_header(self):
        response = await self.client.post("/api/v1/auth/local/login", json={"username": "fixture", "password": "fixture"})
        self.assertEqual(response.status_code, 403)

    async def test_manual_staff_department_endpoints_are_unavailable(self):
        for method, path in [
            ("POST", "/users"), ("PUT", "/users/101"), ("POST", "/users/101/password"),
            ("POST", "/departments"), ("PUT", "/departments/10")]:
            response = await self.client.request(method, "/api/v1" + path, json={},
                headers={"X-Requested-With": "XMLHttpRequest"})
            self.assertIn(response.status_code, {404, 405}, path)

    async def test_self_password_change_requires_login(self):
        response = await self.client.post("/api/v1/auth/local/password",
            json={"current_password": "synthetic-old", "new_password": "synthetic-new"},
            headers={"X-Requested-With": "XMLHttpRequest"})
        self.assertEqual(response.status_code, 401)


class FeishuProfileTests(unittest.IsolatedAsyncioTestCase):
    async def profile(self, tenant="fixture", employee_id="ou_fixture", inactive=False, department_id="od-fixture"):
        settings = ServiceSettings(service_name="auth-service", environment="test", storage_required=False,
            feishu_app_id="cli_fixture", feishu_app_secret="synthetic-secret", feishu_tenant_key="fixture")
        requests = []

        def handler(request):
            requests.append(request)
            path = request.url.path
            if path.endswith("oauth/token"):
                return httpx.Response(200, json={"access_token": "synthetic-user-token"})
            if path.endswith("user_info"):
                return httpx.Response(200, json={"code": 0, "data": {"open_id": "ou_fixture", "tenant_key": tenant, "name": "合成"}})
            if path.endswith("internal"):
                return httpx.Response(200, json={"code": 0, "tenant_access_token": "synthetic-tenant-token"})
            if "/users/" in path:
                return httpx.Response(200, json={"code": 0, "data": {"user": {"open_id": employee_id, "name": "合成",
                    "department_ids": [department_id], "status": {"is_activated": True, "is_frozen": False,
                        "is_resigned": inactive, "is_exited": False}}}})
            return httpx.Response(200, json={"code": 0, "data": {"department": {"open_department_id": department_id,
                "name": "合成部门", "status": {"is_deleted": False}}}})

        client_type = httpx.AsyncClient
        def client(**kwargs):
            return client_type(transport=httpx.MockTransport(handler), **kwargs)
        with patch.object(feishu.httpx, "AsyncClient", side_effect=client):
            result = await feishu.login_profile(settings, "synthetic-code", "synthetic-verifier")
        return result, requests

    async def test_profile_uses_official_endpoints_and_application_contact_token(self):
        (identity, profile, departments), requests = await self.profile()
        self.assertEqual(identity.open_id, profile.open_id)
        self.assertEqual(departments, [("od-fixture", "合成部门")])
        self.assertTrue(all(request.url.host == "open.feishu.cn" for request in requests))
        self.assertEqual(requests[3].headers["Authorization"], "Bearer synthetic-tenant-token")
        self.assertEqual(json.loads(requests[0].content)["code_verifier"], "synthetic-verifier")

    async def test_other_tenant_is_rejected(self):
        with self.assertRaises(AppError) as caught:
            await self.profile(tenant="other")
        self.assertEqual(caught.exception.code, "feishu_tenant_mismatch")

    async def test_profile_mismatched_open_id_is_rejected(self):
        with self.assertRaises(AppError) as caught:
            await self.profile(employee_id="ou_other")
        self.assertEqual(caught.exception.code, "invalid_feishu_identity")

    async def test_inactive_employee_does_not_require_department_access_before_disabling(self):
        (_, profile, departments), requests = await self.profile(inactive=True)
        self.assertTrue(profile.status.is_resigned)
        self.assertEqual(departments, [])
        self.assertFalse(any("/departments/" in request.url.path for request in requests))

    async def test_department_id_cannot_modify_api_path(self):
        with self.assertRaises(AppError) as caught:
            await self.profile(department_id="od-unsafe?other=1")
        self.assertEqual(caught.exception.code, "invalid_feishu_department")

    async def test_upstream_error_body_is_sanitized(self):
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda request:
            httpx.Response(403, json={"private": "synthetic-secret"}))) as client:
            with self.assertRaises(AppError) as caught:
                await feishu.feishu_request(client, "GET", "authen/v1/user_info")
        self.assertNotIn("synthetic-secret", str(caught.exception))


    async def test_permission_errors_are_identified_without_exposing_response(self):
        for status in (200, 400):
            with self.subTest(status=status):
                async with httpx.AsyncClient(transport=httpx.MockTransport(lambda request:
                    httpx.Response(status, json={"code": 99991672, "msg": "synthetic-secret"}))) as client:
                    with self.assertRaises(AppError) as caught:
                        await feishu.feishu_request(client, "GET", "contact/v3/users/ou_fixture")
                self.assertEqual(caught.exception.code, "feishu_permission_denied")
                self.assertNotIn("synthetic-secret", str(caught.exception))


class FeishuProvisioningTests(unittest.IsolatedAsyncioTestCase):
    """核对同步事务的写入计划，实际MySQL锁及约束仍需隔离数据库验证"""

    async def provision(self, *, administrator="", existing=None, employee=None, inactive=False, departments=None):
        settings = ServiceSettings(service_name="auth-service", environment="test", storage_required=False,
            feishu_app_id="cli_fixture", feishu_tenant_key="fixture", feishu_bootstrap_admin_open_id=administrator)
        identity = feishu.FeishuUser(open_id="ou_fixture", tenant_key="fixture", name="合成")
        profile = feishu.EmployeeProfile(open_id="ou_fixture", name="合成", department_ids=[],
            status=dict(is_activated=True, is_frozen=False, is_resigned=inactive, is_exited=False))
        session = AsyncMock()
        statements = []

        async def execute(statement, parameters=None):
            statements.append(statement)
            result = MagicMock()
            if statement.is_select:
                source = statement.get_final_froms()[0]
                if source is platform_user:
                    result.mappings.return_value.one_or_none.return_value = employee
                elif source is feishu_identity:
                    result.mappings.return_value.one_or_none.return_value = existing
            return result

        session.execute.side_effect = execute
        session.scalar.return_value = 10
        session.scalars.return_value = MagicMock()
        session.scalars.return_value.all.return_value = []
        account = SimpleNamespace(id=101, role_ids=[1])
        with patch.object(feishu, "load_account", new=AsyncMock(return_value=account)), \
             patch.object(feishu, "audit_change", new=AsyncMock()):
            try:
                await feishu.synchronize_employee(session, settings, identity, profile, departments or [])
            except AppError as failure:
                return session, statements, failure
        return session, statements, None

    def inserts(self, statements, table):
        return [statement.compile().params for statement in statements if statement.is_insert and statement.table is table]

    async def test_first_login_provisions_employee_only_and_no_password(self):
        session, statements, failure = await self.provision()
        self.assertIsNone(failure)
        self.assertEqual([row["role_id"] for row in self.inserts(statements, auth_user_role)], [1])
        self.assertEqual(self.inserts(statements, platform_user)[0]["admin"], 0)
        self.assertEqual(self.inserts(statements, local_credential), [])
        session.commit.assert_awaited_once()

    async def test_explicit_admin_is_granted_only_when_creating_identity(self):
        _, statements, failure = await self.provision(administrator="ou_fixture")
        self.assertIsNone(failure)
        self.assertEqual([row["role_id"] for row in self.inserts(statements, auth_user_role)], [1, 4])
        self.assertEqual(self.inserts(statements, platform_user)[0]["admin"], 1)

    async def test_other_employee_never_receives_bootstrap_admin(self):
        _, statements, _ = await self.provision(administrator="ou_someone_else")
        self.assertEqual([row["role_id"] for row in self.inserts(statements, auth_user_role)], [1])

    async def test_existing_employee_keeps_roles_and_unchanged_sessions(self):
        _, statements, failure = await self.provision(administrator="ou_fixture",
            existing=dict(user_id=101, status=1, is_deleted=0), employee=dict(display_name="合成", department_id=0, status=1))
        self.assertIsNone(failure)
        self.assertEqual(self.inserts(statements, auth_user_role), [])
        self.assertFalse(any(statement.is_update and statement.table is platform_user for statement in statements))

    async def test_department_change_increments_session_version_without_changing_roles(self):
        _, statements, failure = await self.provision(existing=dict(user_id=101, status=1, is_deleted=0),
            employee=dict(display_name="合成", department_id=20, status=1), departments=[("od_fixture", "合成部门")])
        self.assertIsNone(failure)
        changes = [statement for statement in statements if statement.is_update and statement.table is platform_user]
        self.assertEqual(changes[0].compile().params["department_id"], 10)
        self.assertIn(f"session_version=({platform_user.name}.session_version +", str(changes[0]))
        self.assertEqual(self.inserts(statements, auth_user_role), [])

    async def test_inactive_employee_is_disabled_before_login_rejected(self):
        session, statements, failure = await self.provision(inactive=True, existing=dict(user_id=101, status=1, is_deleted=0))
        self.assertEqual(failure.code, "feishu_employee_unavailable")
        changes = [statement for statement in statements if statement.is_update and statement.table is platform_user]
        self.assertEqual(changes[0].compile().params["status"], 0)
        session.commit.assert_awaited_once()

    async def test_activated_profile_cannot_enable_pending_employee_before_directory_sync(self):
        session, statements, failure = await self.provision(existing=dict(user_id=101, status=1, is_deleted=0),
            employee=dict(display_name="合成", department_id=0, status=2))
        self.assertEqual(failure.code, "feishu_employee_pending_sync")
        self.assertFalse(any(statement.is_update and statement.table is platform_user for statement in statements))
        session.commit.assert_not_awaited()

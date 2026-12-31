"""个人Key与调用计量回归：隔离MySQL、真实路由和厂商适配，HTTP仅使用MockTransport"""

import asyncio
import hashlib
import json
import secrets
from types import SimpleNamespace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from cryptography.fernet import Fernet
import httpx
from pydantic import SecretStr, ValidationError
import sqlalchemy as sa

from test_model_access import AccessMySQLFixture
from blm_ai_platform.auth_service import internal as auth_internal
from blm_ai_platform.platform_gateway import invocation
from blm_ai_platform.platform_gateway.access_models import company_budget, grant_budget, model_grant
from blm_ai_platform.platform_gateway.credentials import encrypt_credential
from blm_ai_platform.platform_gateway.invocation_models import (
    budget_currency, key_command, metadata, price_rule, quota_bucket, subject_budget, usage_attempt, virtual_key,
)
from blm_ai_platform.platform_gateway.invocation_schemas import CompletionInput, KeyInput, PriceInput
from blm_ai_platform.platform_gateway.model_client import ModelClient
from blm_ai_platform.platform_gateway.models import model_credential, model_resource
from blm_ai_platform.auth_service.governance_models import key_budget
from blm_ai_platform.shared.errors import AppError
from blm_ai_platform.shared.db.connection import create_mysql_engine
from blm_ai_platform.shared.app_factory import create_service_app
from blm_ai_platform.shared.clients import InternalServiceClient
from blm_ai_platform.shared.db.dependencies import get_db_session
from blm_ai_platform.shared.settings import InternalTarget, ServiceCredential, ServiceSettings


def completion_body(**changes):
    return dict(model="fixture-chat", messages=[dict(role="user", content="synthetic input")], max_tokens=16, **changes)


class InvocationInputTests(TestCase):
    def test_text_subset_accepts_system_user_assistant_messages(self):
        body = CompletionInput.model_validate({**completion_body(), "messages": [
            dict(role="system", content="instruction"), dict(role="user", content="question"),
            dict(role="assistant", content="answer"), dict(role="user", content="follow up"),
        ]})
        self.assertEqual(len(body.messages), 4)

    def test_unsupported_client_features_are_rejected(self):
        for values in ({"tools": []}, {"n": 2}, {"temperature": 0.5}, {"user_id": "999"}):
            with self.subTest(fields=list(values)), self.assertRaises(ValidationError):
                CompletionInput.model_validate({**completion_body(), **values})

    def test_literal_values_cannot_be_replaced_with_boolean_or_numeric_equivalents(self):
        for values in ({"n": True}, {"n": 1.0}, {"stream": 0}, {"stream": "false"}, {"max_tokens": True}):
            with self.subTest(fields=list(values)), self.assertRaises(ValidationError):
                CompletionInput.model_validate({**completion_body(), **values})

    def test_explicit_output_limit_is_required(self):
        body = completion_body()
        del body["max_tokens"]
        with self.assertRaises(ValidationError):
            CompletionInput.model_validate(body)

    def test_message_count_and_utf8_limits_are_enforced(self):
        for messages in ([], [dict(role="user", content="x")] * 33,
                         [dict(role="user", content="中" * 11000)],
                         [dict(role="user", content="x" * 16001)]):
            with self.subTest(count=len(messages)), self.assertRaises(ValidationError):
                CompletionInput.model_validate({**completion_body(), "messages": messages})

    def test_tools_and_multimodal_messages_are_not_accepted_as_text(self):
        for message in (dict(role="tool", content="x"), dict(role="user", content=[dict(type="text", text="x")])):
            with self.subTest(role=message["role"]), self.assertRaises(ValidationError):
                CompletionInput.model_validate({**completion_body(), "messages": [message]})

    def test_key_expiry_requires_timezone_and_uuid(self):
        for values in ({"valid_until": "2027-01-01T12:00:00"}, {"request_key": "invalid"}):
            body = dict(action="issue", version=0, request_key=str(uuid4()), valid_until="2027-01-01T12:00:00Z")
            with self.subTest(fields=list(values)), self.assertRaises(ValidationError):
                KeyInput.model_validate({**body, **values})

    def test_prices_require_decimal_strings_and_allow_automatic_reservation(self):
        body = dict(currency="CNY", input_per_million="2", output_per_million="4", reserve_per_call="1",
                    max_output_tokens=16, status=1, source="synthetic fixture", version=0)
        self.assertEqual(PriceInput.model_validate({**body, "reserve_per_call": "0"}).reserve_per_call, Decimal("0"))
        for values in ({"reserve_per_call": "-1"}, {"input_per_million": 0.1}, {"max_output_tokens": 0}):
            with self.subTest(fields=list(values)), self.assertRaises(ValidationError):
                PriceInput.model_validate({**body, **values})


class KeyPrincipalTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        secret = SecretStr(secrets.token_urlsafe(32))
        self.settings = ServiceSettings(service_name="platform-gateway", environment="test", storage_required=False,
            internal_targets={"auth-service": InternalTarget(url="http://auth.test", secret=secret,
                                                             scopes={"auth:principal:inspect"})})
        auth_settings = ServiceSettings(service_name="auth-service", environment="test", storage_required=False,
            log_level="ERROR", trusted_callers={"platform-gateway": ServiceCredential(
                secret=secret, scopes={"auth:principal:inspect"})})
        self.app = create_service_app("auth-service", description="key principal fixture", settings=auth_settings)
        self.app.include_router(auth_internal.principal_router)

        async def session():
            yield object()

        self.app.dependency_overrides[get_db_session] = session
        self.account = SimpleNamespace(id=201, username="fixture", display_name="fixture employee", admin=False,
            department_id=10, role_ids=[1], permissions=[], managed_department_ids=[], status=1, credential_status=1,
            user_type=1, environment=1, resource_access=[], log_access=[], permission_sources=[],
            management_user_ids=[], management_department_ids=[])
        loader = patch.object(auth_internal, "load_account", new=AsyncMock(return_value=self.account))
        loader.start()
        self.addCleanup(loader.stop)
        self.http = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url="http://auth.test")
        self.addAsyncCleanup(self.http.aclose)
        self.client = InternalServiceClient(self.settings, self.http)

    async def test_dedicated_service_scope_works_without_browser_cookie(self):
        result = await self.client.get_key_principal(201)
        self.assertEqual(result.id, "201")
        self.assertEqual(result.department_id, "10")
        self.assertFalse(result.admin)

    async def test_disabled_user_is_rejected_by_actual_internal_route(self):
        self.account.status = 0
        with self.assertRaises(AppError) as caught:
            await self.client.get_key_principal(201)
        self.assertEqual(caught.exception.status_code, 401)

    async def test_missing_dedicated_scope_is_rejected_before_request(self):
        target = self.settings.internal_targets["auth-service"].model_copy(update={"scopes": frozenset({"auth:session:inspect"})})
        client = InternalServiceClient(self.settings.model_copy(update={"internal_targets": {"auth-service": target}}), self.http)
        with self.assertRaises(AppError) as caught:
            await client.get_key_principal(201)
        self.assertEqual(caught.exception.code, "service_scope_denied")

    async def test_returned_principal_must_match_requested_user(self):
        with self.assertRaises(AppError) as caught:
            await self.client.get_key_principal(202)
        self.assertEqual(caught.exception.code, "invalid_identity_response")


class InvocationMySQLTests(AccessMySQLFixture):
    fixture_permissions = {4: ["model:read", "model:edit", "model:publish", "model:subscription:review",
        "budget:manage", "key:manage", "cost:read"], 1: ["model:read", "model:invoke", "key:manage"]}

    @classmethod
    async def create_runtime_user(cls):
        await super().create_runtime_user()
        engine = create_mysql_engine(cls.root_settings.model_copy(update={"database": cls.database}))
        try:
            async with engine.begin() as db:
                for name in ("20261225_0025_permission_grants.sql", "20261225_0026_permission_grants.sql"):
                    for line in (Path(__file__).resolve().parents[1] / "sql" / name).read_text(encoding="utf-8").splitlines():
                        if line.startswith("GRANT ") and "'blmai_platform'@'localhost'" in line:
                            await db.execute(sa.text(line.rstrip(";").replace("`blm_ai_platform`", f"`{cls.database}`")
                                .replace("'blmai_platform'", f"'{cls.runtime_user}'")))
        finally:
            await engine.dispose()

    async def asyncSetUp(self):
        await super().asyncSetUp()
        for uid in (101, 102):
            self.identity.people[uid].log_access = [dict(data_kind="cost", users=["*"], departments=["10", "20"])]
        async with self.root_engine.begin() as connection:
            for table in reversed(metadata.sorted_tables):
                await connection.execute(table.delete())
            await connection.execute(budget_currency.insert().values(id=1, currency=1))
        master = SecretStr(Fernet.generate_key().decode())
        self.app.state.settings = self.app.state.settings.model_copy(update={"model_credentials_master_key": master})
        await self.modify(model_resource.update().values(thinking_mode=2, context_window=32768, debug_max_tokens=16))
        await self.modify(model_credential.insert().values(id=1001, provider_id=11,
            ciphertext=encrypt_credential(master, SecretStr("fixture-provider-key")), encryption_version=1, status=1))
        async def principal(user_id):
            if self.identity.target_unavailable:
                raise AppError(503, "identity_service_unavailable", "fixture identity unavailable")
            if user_id in self.identity.disabled or user_id not in self.identity.people:
                raise AppError(401, "principal_unavailable", "fixture principal disabled")
            return self.identity.people[user_id]

        self.identity.get_key_principal = principal
        await self.prepare_invocation_access()
        for scope, subject in ((2, "10"), (3, "201")):
            self.accept(await self.request("PUT", "/admin/invocation-budgets", 101, dict(
                scope=scope, subject_id=subject, currency="CNY", monthly_limit="50", status=1,
                reason="synthetic budget", version=0)))
        self.accept(await self.request("PUT", f"/admin/invocation-prices/{self.product['route_id']}", 101, dict(
            currency="CNY", input_per_million="2", output_per_million="4", reserve_per_call="1",
            max_output_tokens=16, status=1, source="synthetic rate fixture", version=0)))

        self.calls = []
        self.vendor_status = 200
        self.vendor_usage = dict(prompt_tokens=100, completion_tokens=10, total_tokens=110)
        self.vendor_timeout = False
        self.started = None
        self.release = None

        async def provider(request):
            self.calls.append(request)
            if self.started:
                self.started.set()
                await self.release.wait()
            if self.vendor_timeout:
                raise httpx.ReadTimeout("synthetic timeout", request=request)
            return httpx.Response(self.vendor_status, json=dict(model="fixture-model", choices=[dict(
                index=0, message=dict(role="assistant", content="synthetic answer"), finish_reason="stop")],
                usage=self.vendor_usage))

        upstream = httpx.AsyncClient(transport=httpx.MockTransport(provider))
        self.addAsyncCleanup(upstream.aclose)
        self.app.state.model_client = ModelClient(upstream)
        self.key_body = self.new_key_body()
        self.key_result = self.accept(await self.request("POST", "/virtual-key", body=self.key_body))
        self.secret = self.key_result["secret"]

    async def prepare_invocation_access(self):
        self.identity.people[201].resource_access.append(dict(resource_type="model",
            resource_id=str(self.product["id"]), action="invoke", environment=1))
        # 保留历史额度，验证其仅约束用量，不能替代角色授权。
        await self.modify(model_grant.insert().values(id=81, application_id=81, user_id=201,
            product_id=int(self.product["id"]), route_id=int(self.product["route_id"]), status=1,
            valid_until=datetime(2999, 1, 1)))
        await self.modify(grant_budget.insert().values(id=82, grant_id=81, currency=1, monthly_limit=50))

    def new_key_body(self, action="issue", version=0):
        return dict(action=action, version=version, request_key=str(uuid4()),
                    valid_until=(datetime.now(UTC) + timedelta(days=7)).replace(microsecond=0).isoformat())

    async def invoke(self, body=None, request_key=None, key=None):
        return await self.client.post("/v1/chat/completions", json=body or completion_body(), headers={
            "Authorization": "Bearer " + (key or self.secret), "Idempotency-Key": request_key or str(uuid4()),
        })

    async def rows(self, table):
        async with self.root_engine.connect() as connection:
            return [dict(row) for row in (await connection.execute(sa.select(table))).mappings()]

    async def models(self, key=None):
        return await self.client.get("/v1/models", headers={"Authorization": "Bearer " + (key or self.secret)})

    async def pending(self):
        self.vendor_timeout = True
        self.accept(await self.invoke(), 504)
        self.vendor_timeout = False
        return (await self.rows(usage_attempt))[0]

    async def reconcile_attempt(self, row, amount="0"):
        return await self.request("POST", f"/admin/model-usage/{row['id']}/reconcile", 101,
            dict(version=row["lock_version"], cost_amount=amount, reason="synthetic provider evidence"))

    async def test_key_plaintext_is_not_stored_or_returned_by_metadata(self):
        keys = await self.rows(virtual_key)
        self.assertEqual(len(keys), 1)
        self.assertTrue(keys[0]["secret_digest"] == hashlib.sha256(self.secret.encode()).hexdigest())
        data = self.accept(await self.request("GET", "/virtual-key"))
        self.assertFalse(self.secret in str(data))
        self.assertNotIn("secret_digest", data["key"])
        self.assertEqual(len(await self.rows(key_command)), 1)
        self.assertIn("no-store", (await self.request("GET", "/virtual-key")).headers["cache-control"])

    async def test_reveal_is_retired_even_with_valid_proof(self):
        self.identity.consume_key_reveal = AsyncMock()
        response = await self.request("POST", "/virtual-key/reveal", body={"proof": "a" * 43})
        self.assertEqual(self.accept(response, 410)["error"]["code"], "key_reveal_retired")
        self.assertNotIn(self.secret, response.text)
        self.identity.consume_key_reveal.assert_not_awaited()
        self.assertNotIn(self.secret, str(await self.rows(key_command)))
        self.identity.consume_key_reveal.side_effect = AppError(403, "key_reveal_verification_required", "fixture")
        self.accept(await self.request("POST", "/virtual-key/reveal", body={"proof": "a" * 43}), 410)

    async def test_reveal_rejects_old_hash_only_and_revoked_keys(self):
        self.identity.consume_key_reveal = AsyncMock()
        await self.modify(virtual_key.update().values(secret_ciphertext=None))
        response = await self.request("POST", "/virtual-key/reveal", body={"proof": "a" * 43})
        self.assertEqual(self.accept(response, 410)["error"]["code"], "key_reveal_retired")
        self.accept(await self.request("POST", "/virtual-key/revoke", body={"version": 1}))
        response = await self.request("POST", "/virtual-key/reveal", body={"proof": "b" * 43})
        self.assertEqual(self.accept(response, 410)["error"]["code"], "key_reveal_retired")
        self.assertTrue(all(row["secret_ciphertext"] is None for row in await self.rows(virtual_key)))

    async def test_employee_key_filters_owner_last_call_and_stale_revocation(self):
        self.accept(await self.invoke())
        data = self.accept(await self.request("GET", "/admin/virtual-keys?status=active&user_id=201", 101))
        self.assertEqual(data["total"], 1)
        item = data["items"][0]
        self.assertEqual(item["employee"]["display_name"], "测试员工201")
        self.assertIsNotNone(item["last_used_at"])
        self.assertNotIn("secret_ciphertext", str(item))
        prefix = item["key"]["public_id"][:8]
        self.assertEqual(self.accept(await self.request("GET", f"/admin/virtual-keys?public_id={prefix}", 101))["total"], 1)
        for suffix in ("user_id=202", "status=expired", "status=revoked", "page=2"):
            self.assertEqual(self.accept(await self.request("GET", "/admin/virtual-keys?" + suffix, 101))["items"], [])
        for suffix in ("user_id=0", "public_id=invalid!", "status=invalid"):
            self.accept(await self.request("GET", "/admin/virtual-keys?" + suffix, 101), 422)
        self.accept(await self.request("POST", "/admin/virtual-keys/201/revoke", 101, {"version": 0, "reason": "fixture"}), 409)
        self.accept(await self.request("POST", "/admin/virtual-keys/201/revoke", 101, {"version": item["version"], "reason": "fixture"}))
        self.assertEqual(self.accept(await self.request("GET", "/admin/virtual-keys?status=revoked", 101))["total"], 1)
        self.assertEqual(len(await self.rows(model_grant)), 1)

    async def test_department_usage_enforces_explicit_departments_and_role(self):
        self.accept(await self.invoke())
        self.accept(await self.request("GET", "/department/model-usage", 201), 403)
        self.accept(await self.request("GET", "/department/model-usage", 203), 403)
        self.identity.people[203] = self.identity.people[203].model_copy(update={"managed_department_ids": ["10"],
            "permissions": ["cost:read"], "log_access": [dict(data_kind="cost", users=[], departments=["10"])]})
        self.identity.tokens[self.cookies[203]] = self.identity.people[203]
        self.assertEqual(self.accept(await self.request("GET", "/department/model-usage", 203))["total"], 1)
        await self.modify(usage_attempt.update().values(department_id=20))
        self.assertEqual(self.accept(await self.request("GET", "/department/model-usage", 203))["total"], 0)
        self.assertEqual(self.accept(await self.request("GET", "/admin/model-usage", 101))["total"], 1)

    async def test_trend_query_accepts_url_days_and_rejects_invalid_filters(self):
        for days in (7, 30):
            for currency in ("CNY", "USD"):
                data = self.accept(await self.request("GET", f"/admin/model-usage/trend?days={days}&currency={currency}", 101))
                self.assertEqual((data["days"], data["currency"], len(data["points"])), (days, currency, days))
                self.assertTrue(all(point["calls"] == 0 for point in data["points"]))
                self.accept(await self.request("GET", f"/admin/model-usage?days={days}&currency={currency}", 101))
        for suffix in ("days=8", "days=abc", "currency=EUR"):
            for path in ("/admin/model-usage", "/admin/model-usage/trend"):
                self.accept(await self.request("GET", path + "?" + suffix, 101), 422)
        self.accept(await self.request("GET", "/admin/model-usage/trend", 201), 403)

    async def test_usage_trend_aggregates_all_pages_and_keeps_currencies_separate(self):
        today = (datetime.now(UTC) + timedelta(hours=8)).date()
        stamp = datetime.combine(today, datetime.min.time()) - timedelta(hours=8)
        rows = [dict(id=8000+i, user_id=201, department_id=10, request_key=str(uuid4()), currency=1,
            status=2, prompt_tokens=10, completion_tokens=2, cost_amount=Decimal("0.125"), create_date=stamp)
            for i in range(21)]
        rows.extend([
            dict(id=8100, user_id=201, department_id=10, request_key=str(uuid4()), currency=1,
                 status=1, reserved_amount=Decimal("3"), cost_amount=Decimal("99"), create_date=stamp),
            dict(id=8101, user_id=201, department_id=10, request_key=str(uuid4()), currency=2,
                 status=3, cost_amount=Decimal("7"), create_date=stamp),
            dict(id=8102, user_id=201, department_id=10, request_key=str(uuid4()), currency=1,
                 status=2, cost_amount=Decimal("9"), create_date=stamp-timedelta(days=8)),
        ])
        async with self.root_engine.begin() as connection:
            for row in rows:
                row["source_currency"] = row["currency"]
                await connection.execute(usage_attempt.insert().values(**row))
        data = self.accept(await self.request("GET", "/admin/model-usage/trend?days=7&currency=CNY", 101))
        point = data["points"][-1]
        self.assertEqual((point["date"], point["calls"], point["input_tokens"], point["output_tokens"]), (str(today), 22, 210, 42))
        self.assertEqual(Decimal(point["cost"]), Decimal("2.625"))
        self.assertEqual(Decimal(point["cumulative_cost"]), Decimal("2.625"))
        self.assertEqual((Decimal(point["pending"]), point["pending_calls"]), (Decimal("3"), 1))
        self.assertTrue(all(point["calls"] == 0 for point in data["points"][:-1]))
        page = self.accept(await self.request("GET", "/admin/model-usage?days=7&currency=CNY", 101))
        self.assertEqual((page["total"], len(page["items"])), (22, 10))
        usd = self.accept(await self.request("GET", "/admin/model-usage/trend?days=7&currency=USD", 101))
        self.assertEqual((usd["points"][-1]["calls"], Decimal(usd["points"][-1]["cost"])), (1, Decimal("7")))
        monthly = self.accept(await self.request("GET", "/admin/model-usage/trend?days=30&currency=CNY", 101))
        self.assertEqual(Decimal(monthly["points"][-1]["cumulative_cost"]), Decimal("11.625"))

    async def test_trend_day_boundary_and_explicit_department_scope(self):
        today = (datetime.now(UTC) + timedelta(hours=8)).date()
        stamp = datetime.combine(today, datetime.min.time()) - timedelta(hours=8)
        for i, department_id, created in ((8200, 10, stamp-timedelta(seconds=1)), (8201, 10, stamp),
                (8202, 20, stamp), (8203, 10, stamp+timedelta(days=1))):
            await self.modify(usage_attempt.insert().values(id=i, user_id=201, department_id=department_id,
                request_key=str(uuid4()), currency=1, source_currency=1, status=2, cost_amount=Decimal("1"), create_date=created))
        self.accept(await self.request("GET", "/department/model-usage/trend?days=7", 201), 403)
        self.accept(await self.request("GET", "/department/model-usage/trend?days=7", 203), 403)
        self.identity.people[203] = self.identity.people[203].model_copy(update={"managed_department_ids": ["10"],
            "permissions": ["cost:read"], "log_access": [dict(data_kind="cost", users=[], departments=["10"])]})
        self.identity.tokens[self.cookies[203]] = self.identity.people[203]
        data = self.accept(await self.request("GET", "/department/model-usage/trend?days=7&currency=CNY", 203))
        self.assertEqual([point["calls"] for point in data["points"][-2:]], [1, 1])
        self.assertEqual(self.accept(await self.request("GET", "/department/model-usage?days=7&currency=CNY", 203))["total"], 2)
        self.assertEqual(self.accept(await self.request("GET", "/admin/model-usage?days=7&currency=CNY", 101))["total"], 3)
        self.accept(await self.request("GET", "/department/model-usage/trend?days=8", 203), 422)

    async def test_identical_key_command_does_not_reveal_secret_again(self):
        replay = self.accept(await self.request("POST", "/virtual-key", body=self.key_body))
        self.assertTrue(replay["replayed"])
        self.assertIsNone(replay["secret"])
        self.assertEqual(len(await self.rows(virtual_key)), 1)
        self.accept(await self.request("POST", "/virtual-key", body={**self.key_body, "version": 99}), 409)

    async def test_concurrent_rotation_has_only_one_winner(self):
        body = self.new_key_body("rotate", 1)
        one, two = await asyncio.gather(self.request("POST", "/virtual-key", body=body),
            self.request("POST", "/virtual-key", body={**body, "request_key": str(uuid4())}))
        self.assertEqual(sorted([one.status_code, two.status_code]), [200, 409])
        self.assertEqual(sum(row["status"] == 1 for row in await self.rows(virtual_key)), 1)
        self.accept(await self.models(), 401)

    async def test_rotation_preserves_usage_and_invalidates_previous_key(self):
        self.accept(await self.invoke())
        before = await self.rows(quota_bucket)
        rotated = self.accept(await self.request("POST", "/virtual-key", body=self.new_key_body("rotate", 1)))
        self.accept(await self.models(), 401)
        self.accept(await self.models(rotated["secret"]))
        self.assertEqual(await self.rows(quota_bucket), before)

    async def test_self_revocation_and_admin_revocation_are_enforced(self):
        self.accept(await self.request("POST", "/virtual-key/revoke", body=dict(version=1)))
        self.accept(await self.models(), 401)
        rotated = self.accept(await self.request("POST", "/virtual-key", body=self.new_key_body("rotate", 2)))
        self.accept(await self.request("POST", "/admin/virtual-keys/201/revoke", 202,
            dict(version=3, reason="not an admin")), 403)
        self.accept(await self.request("POST", "/admin/virtual-keys/201/revoke", 101,
            dict(version=3, reason="fixture admin revocation")))
        self.accept(await self.models(rotated["secret"]), 401)

    async def test_expired_key_and_disabled_principal_cannot_call(self):
        self.identity.disabled.add(201)
        self.accept(await self.invoke(), 401)
        self.identity.disabled.clear()
        await self.modify(virtual_key.update().values(valid_until=datetime.now(UTC).replace(tzinfo=None) - timedelta(days=1)))
        self.accept(await self.invoke(), 401)
        self.assertFalse(self.calls)

    async def test_identity_unavailability_fails_closed_without_reservation(self):
        self.identity.target_unavailable = True
        self.accept(await self.invoke(), 503)
        self.assertFalse(await self.rows(usage_attempt))
        self.assertFalse(self.calls)

    async def test_key_cannot_replace_admin_browser_session(self):
        response = await self.client.get("/api/v1/admin/model-usage", headers={"Authorization": "Bearer " + self.secret})
        self.accept(response, 401)
        self.accept(await self.request("GET", "/admin/virtual-keys", 201), 403)
        data = self.accept(await self.request("GET", "/admin/virtual-keys", 101))
        self.assertEqual(data["total"], 1)
        self.assertFalse(self.secret in str(data))
        self.assertNotIn("secret_digest", data["items"][0]["key"])

    async def test_models_require_authorization_budget_rate_and_supported_mode(self):
        self.assertEqual(len(self.accept(await self.models())["data"]), 1)
        for statement, restore in (
            (price_rule.update().values(status=0), price_rule.update().values(status=1)),
            (subject_budget.update().values(status=0), subject_budget.update().values(status=1)),
            (model_resource.update().values(thinking_mode=1), model_resource.update().values(thinking_mode=2)),
        ):
            await self.modify(statement)
            self.assertEqual(self.accept(await self.models())["data"], [])
            await self.modify(restore)
        self.identity.people[201].resource_access = []
        self.assertEqual(self.accept(await self.models())["data"], [])
        self.assertFalse(self.calls)

    async def test_success_settles_same_cost_in_five_layers_once(self):
        result = self.accept(await self.invoke())
        self.assertEqual(result["model"], "fixture-chat")
        self.assertEqual(result["usage"], self.vendor_usage)
        buckets = await self.rows(quota_bucket)
        self.assertEqual(len(buckets), 5)
        self.assertEqual({row["scope"] for row in buckets}, {1, 2, 3, 4, 6})
        self.assertEqual({row["used_amount"] for row in buckets}, {Decimal("0.000240")})
        self.assertEqual({row["reserved_amount"] for row in buckets}, {Decimal("0")})
        usage = (await self.rows(usage_attempt))[0]
        self.assertEqual(usage["status"], 2)
        self.assertEqual(usage["prompt_tokens"], 100)
        self.assertEqual(len(self.calls), 1)
        self.assertFalse("synthetic input" in str(usage))
        self.assertFalse("synthetic answer" in str(usage))

    async def test_duplicate_uuid_never_repeats_vendor_request(self):
        request_key = str(uuid4())
        self.accept(await self.invoke(request_key=request_key))
        self.accept(await self.invoke(request_key=request_key), 409)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(len(await self.rows(usage_attempt)), 1)

    async def test_missing_uuid_is_generated_and_unsupported_inputs_do_not_reach_vendor(self):
        response = await self.client.post("/v1/chat/completions", json=completion_body(),
            headers={"Authorization": "Bearer " + self.secret})
        self.accept(response)
        self.assertEqual(len(self.calls), 1)
        self.calls.clear()
        for changes in ({"n": 2}, {"max_tokens": 17}, {"tools": "invalid"}):
            self.accept(await self.invoke(body={**completion_body(), **changes}), 403 if "max_tokens" in changes else 422)
        self.assertFalse(self.calls)
        self.assertEqual(len(await self.rows(usage_attempt)), 1)

    async def test_company_budget_failure_rolls_back_reservation(self):
        await self.modify(company_budget.update().values(monthly_limit=Decimal("0.000001")))
        self.accept(await self.invoke(), 429)
        self.assertFalse(await self.rows(quota_bucket))
        self.assertFalse(self.calls)

    async def test_department_budget_failure_rolls_back_earlier_company_reservation(self):
        await self.modify(subject_budget.update().where(subject_budget.c.scope == 2).values(monthly_limit=Decimal("0.000001")))
        self.accept(await self.invoke(), 429)
        self.assertFalse(await self.rows(quota_bucket))
        self.assertFalse(self.calls)

    async def test_user_budget_failure_rolls_back_earlier_reservations(self):
        await self.modify(subject_budget.update().where(subject_budget.c.scope == 3).values(monthly_limit=Decimal("0.000001")))
        self.accept(await self.invoke(), 429)
        self.assertFalse(await self.rows(quota_bucket))
        self.assertFalse(self.calls)

    async def test_grant_budget_failure_rolls_back_all_prior_layers(self):
        await self.modify(grant_budget.update().values(monthly_limit=Decimal("0.000001")))
        self.accept(await self.invoke(), 429)
        self.assertFalse(await self.rows(quota_bucket))
        self.assertFalse(self.calls)

    async def test_current_department_is_checked_instead_of_application_snapshot(self):
        person = self.identity.people[201]
        self.identity.people[201] = person.model_copy(update={"department_id": "20"})
        self.accept(await self.invoke(), 403)
        self.assertFalse(self.calls)

    async def test_timeout_preserves_reservation_and_is_not_automatically_retried(self):
        row = await self.pending()
        self.assertEqual(row["status"], 1)
        self.assertEqual(row["error_code"], "model_timeout")
        self.assertEqual(len(self.calls), 1)
        buckets = await self.rows(quota_bucket)
        self.assertEqual({row["reserved_amount"] for row in buckets}, {Decimal("0.001176")})
        self.assertEqual({row["used_amount"] for row in buckets}, {Decimal("0")})

    async def test_upstream_failure_keeps_pending_reservation(self):
        self.vendor_status = 503
        self.accept(await self.invoke(), 502)
        self.assertEqual((await self.rows(usage_attempt))[0]["error_code"], "model_server_error")
        self.assertEqual({row["reserved_amount"] for row in await self.rows(quota_bucket)}, {Decimal("0.001176")})

    async def test_inconsistent_usage_preserves_tokens_for_reconciliation(self):
        self.vendor_usage["total_tokens"] = 999
        self.accept(await self.invoke(), 502)
        row = (await self.rows(usage_attempt))[0]
        self.assertEqual(row["error_code"], "invalid_model_usage")
        self.assertEqual(row["prompt_tokens"], 100)

    async def test_reservation_overrun_suspends_price_and_does_not_release_hold(self):
        self.vendor_usage.update(prompt_tokens=1000, total_tokens=1010)
        self.accept(await self.invoke(), 502)
        self.assertEqual((await self.rows(price_rule))[0]["status"], 0)
        row = (await self.rows(usage_attempt))[0]
        self.assertEqual(row["error_code"], "reservation_bound_exceeded")
        self.assertEqual(row["completion_tokens"], 10)
        self.assertEqual({row["reserved_amount"] for row in await self.rows(quota_bucket)}, {Decimal("0.001176")})
        self.accept(await self.invoke(), 403)
        self.assertEqual(len(self.calls), 1)

    async def test_settlement_failure_keeps_original_hold_for_manual_recovery(self):
        with patch.object(invocation, "settle", side_effect=AppError(503, "fixture_settlement_failure", "fixture failure")):
            self.accept(await self.invoke(), 503)
        self.assertEqual({row["reserved_amount"] for row in await self.rows(quota_bucket)}, {Decimal("0.001176")})
        self.assertEqual((await self.rows(usage_attempt))[0]["status"], 1)

    async def test_manual_reconciliation_releases_hold_only_once(self):
        row = await self.pending()
        self.accept(await self.reconcile_attempt(row, "0.25"))
        self.accept(await self.reconcile_attempt(row, "0.25"), 409)
        self.assertEqual({row["reserved_amount"] for row in await self.rows(quota_bucket)}, {Decimal("0")})
        self.assertEqual({row["used_amount"] for row in await self.rows(quota_bucket)}, {Decimal("0.25")})
        self.assertEqual((await self.rows(usage_attempt))[0]["status"], 3)

    async def test_manual_reconciliation_rejects_fresh_inflight_and_nonadmin(self):
        row = await self.pending()
        await self.modify(usage_attempt.update().values(error_code=""))
        self.accept(await self.reconcile_attempt(row), 409)
        self.accept(await self.request("POST", f"/admin/model-usage/{row['id']}/reconcile", 202,
            dict(version=row["lock_version"], cost_amount="0", reason="fixture")), 403)

    async def test_usage_list_is_owner_scoped(self):
        await self.pending()
        self.assertEqual(self.accept(await self.request("GET", "/model-usage"))["total"], 1)
        self.assertEqual(self.accept(await self.request("GET", "/model-usage", 202))["total"], 0)
        self.assertEqual(self.accept(await self.request("GET", "/admin/model-usage", 101))["total"], 1)
        self.accept(await self.request("GET", "/admin/model-usage", 201), 403)

    async def test_inflight_limit_rejects_second_request_without_forwarding(self):
        self.started, self.release = asyncio.Event(), asyncio.Event()
        task = asyncio.create_task(self.invoke())
        try:
            await asyncio.wait_for(self.started.wait(), 5)
            self.accept(await self.invoke(), 429)
        finally:
            self.release.set()
            result = await task
        self.accept(result)
        self.assertEqual(len(self.calls), 1)

    async def test_role_authorization_uses_current_published_route(self):
        current = self.accept(await self.request("POST", "/admin/model-products/publish", 101, dict(
            code="fixture-chat", name="new version", resource_id="112", data_policy="synthetic data", version=1,
            price=dict(currency="CNY", input_per_million="2", output_per_million="4", max_output_tokens=16,
                       source="synthetic rate"))))
        self.accept(await self.invoke())
        self.assertEqual((await self.rows(usage_attempt))[0]["route_id"], int(current["route_id"]))
        self.assertEqual(json.loads(self.calls[0].content)["model"], "fixture-alternative")

    async def test_responses_compaction_returns_explicit_not_implemented(self):
        result = await self.client.post("/v1/responses/compact", json={}, headers={"Authorization": "Bearer " + self.secret})
        self.accept(result, 501)
        self.assertFalse(self.calls)

    async def test_departments_and_user_budgets_cannot_be_edited_by_employee(self):
        self.accept(await self.request("PUT", "/admin/invocation-budgets", 201, dict(scope=3, subject_id="201",
            currency="CNY", monthly_limit="500", status=1, reason="fixture", version=1)), 403)
        self.accept(await self.request("PUT", f"/admin/invocation-prices/{self.product['route_id']}", 201, dict(
            currency="CNY", input_per_million="1", output_per_million="1", reserve_per_call="1",
            max_output_tokens=16, status=1, source="fixture", version=1)), 403)

    async def test_noninteger_vendor_token_counts_are_not_silently_coerced(self):
        await self.modify(key_budget.update().values(max_concurrency=3))
        for value, total in ((True, 11), ("100", 110), (100.0, 110)):
            with self.subTest(kind=type(value).__name__):
                self.vendor_usage.update(prompt_tokens=value, total_tokens=total)
                self.accept(await self.invoke(), 502)
        self.assertEqual({row["status"] for row in await self.rows(usage_attempt)}, {1})

    async def test_renewal_preserves_stable_employee_model_monthly_consumption(self):
        self.accept(await self.invoke())
        before = await self.rows(quota_bucket)
        await self.modify(model_grant.update().values(valid_until=datetime(2999, 2, 1)))
        self.assertEqual(await self.rows(quota_bucket), before)
        self.accept(await self.invoke())
        self.assertEqual(len(await self.rows(quota_bucket)), 5)
        self.assertEqual({row["used_amount"] for row in await self.rows(quota_bucket)}, {Decimal("0.000480")})

    async def test_new_month_does_not_overwrite_old_month_buckets(self):
        self.accept(await self.invoke())
        await self.modify(quota_bucket.update().values(period_start=datetime(2000, 1, 1)))
        self.accept(await self.invoke())
        rows = await self.rows(quota_bucket)
        self.assertEqual(len(rows), 10)
        self.assertEqual(len({row["period_start"] for row in rows}), 2)
        self.assertEqual({row["used_amount"] for row in rows}, {Decimal("0.000240")})

    async def test_primary_http_failure_falls_back_with_independent_mysql_ledgers(self):
        await self.modify(key_budget.update().values(max_concurrency=2))
        price = dict(currency="CNY", input_per_million="2", output_per_million="4",
            max_output_tokens=16, source="synthetic fallback rate")
        self.product = self.accept(await self.request("POST", "/admin/model-products/publish", 101, dict(
            code="fixture-chat", name="主备隔离验收", resource_id="111", version=1,
            data_policy="仅发送合成测试数据", price=price, fallback=dict(resource_id="112", price=price))))

        async def provider(request):
            self.calls.append(request)
            model = json.loads(request.content)["model"]
            if model == "fixture-model":
                return httpx.Response(503, json=dict(error=dict(message="synthetic outage")))
            return httpx.Response(200, json=dict(model=model, choices=[dict(index=0,
                message=dict(role="assistant", content="backup answer"), finish_reason="stop")], usage=self.vendor_usage))

        async with httpx.AsyncClient(transport=httpx.MockTransport(provider)) as client:
            self.app.state.model_client = ModelClient(client)
            response = await self.invoke()
        self.accept(response)
        self.assertEqual(response.headers["x-blm-fallback"], "true")
        self.assertEqual([json.loads(call.content)["model"] for call in self.calls],
            ["fixture-model", "fixture-alternative"])
        attempts = await self.rows(usage_attempt)
        self.assertEqual(len(attempts), 2)
        primary = next(row for row in attempts if row["error_code"] == "model_server_error")
        backup = next(row for row in attempts if row["status"] == 2)
        self.assertEqual(primary["status"], 1)
        self.assertEqual(backup["price_snapshot"]["routing"]["root_attempt_id"], str(primary["id"]))
        self.assertEqual(backup["price_snapshot"]["routing"]["fallback_reason"], "model_server_error")
        buckets = await self.rows(quota_bucket)
        self.assertEqual({row["reserved_amount"] for row in buckets}, {primary["reserved_amount"]})
        self.assertEqual({row["used_amount"] for row in buckets}, {backup["cost_amount"]})

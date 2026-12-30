"""使用申请与审批回归；真实MySQL用例只创建和清理独立随机测试库"""

import asyncio
import json
import os
from pathlib import Path
import re
import secrets
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from alembic import command
from alembic.config import Config
import httpx
from pydantic import SecretStr, ValidationError
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import async_sessionmaker

from blm_ai_platform.platform_gateway import access
from blm_ai_platform.platform_gateway import currency
from blm_ai_platform.platform_gateway.invocation_models import budget_currency
from blm_ai_platform.platform_gateway.access_models import (
    access_audit, company_budget, grant_budget, metadata, model_application, model_decision,
    model_grant, model_product, model_route,
)
from blm_ai_platform.platform_gateway.access_schemas import ApplicationInput, DecisionInput, PublishInput
from blm_ai_platform.platform_gateway.models import metadata as resource_metadata, model_provider, model_resource
from blm_ai_platform.platform_gateway.invocation import router as invocation_router, compat_router
from blm_ai_platform.platform_gateway.routes import router as provider_router
from blm_ai_platform.shared.app_factory import create_service_app
from blm_ai_platform.shared.browser_auth import BrowserPrincipal
from blm_ai_platform.shared.db.schema import EXPECTED_SCHEMA_REVISION
from blm_ai_platform.shared.db.connection import create_mysql_engine
from blm_ai_platform.shared.errors import AppError
from blm_ai_platform.shared.clients import KeyOwnerInfo
from blm_ai_platform.shared.settings import MySQLSettings, ServiceSettings


def application_payload(product_id=1, route_id=2, **changes):
    values = dict(product_id=str(product_id), route_id=str(route_id), requested_monthly_budget="100.000000",
                  currency="CNY", valid_until=(datetime.now(UTC) + timedelta(days=30)).replace(microsecond=0).isoformat(),
                  reason="隔离测试用途", estimated_usage="每天约十次", request_key=str(uuid4()))
    return {**values, **changes}


class AccessInputTests(unittest.TestCase):
    def test_budget_accepts_cent_precision(self):
        body = ApplicationInput.model_validate(application_payload(requested_monthly_budget="0.01"))
        self.assertEqual(body.requested_monthly_budget, Decimal("0.01"))

    def test_money_rejects_floating_point_input(self):
        with self.assertRaises(ValidationError):
            ApplicationInput.model_validate(application_payload(requested_monthly_budget=0.1))

    def test_money_rejects_nonpositive_and_nonfinite_values(self):
        for value in ("0", "-1", "NaN", "Infinity"):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                ApplicationInput.model_validate(application_payload(requested_monthly_budget=value))

    def test_money_rejects_precision_and_database_overflow(self):
        for value in ("0.001", "1000000000000000000"):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                ApplicationInput.model_validate(application_payload(requested_monthly_budget=value))

    def test_timezone_is_required_and_normalized_to_utc(self):
        body = ApplicationInput.model_validate(application_payload(valid_until="2027-01-01T08:00:00+08:00"))
        self.assertEqual(body.valid_until, datetime(2027, 1, 1, tzinfo=UTC))
        with self.assertRaises(ValidationError):
            ApplicationInput.model_validate(application_payload(valid_until="2027-01-01T08:00:00"))

    def test_applicant_and_tenant_cannot_be_supplied_by_client(self):
        for field in ("applicant_id", "tenant_id", "department_id"):
            with self.subTest(field=field), self.assertRaises(ValidationError):
                ApplicationInput.model_validate(application_payload(**{field: "999"}))

    def test_approval_requires_budget_and_expiry(self):
        with self.assertRaises(ValidationError):
            DecisionInput.model_validate(dict(decision="approve", reason="审核", version=0, request_key=str(uuid4())))

    def test_rejection_cannot_include_grant_terms(self):
        with self.assertRaises(ValidationError):
            DecisionInput.model_validate(dict(decision="reject", reason="审核", version=0,
                                             request_key=str(uuid4()), approved_monthly_budget="10"))

    def test_optional_reason_and_invalid_idempotency_key_or_currency(self):
        payload = application_payload()
        del payload["reason"]
        self.assertEqual(ApplicationInput.model_validate(payload).reason, "")
        for changes in ({"request_key": "not-a-uuid"}, {"currency": "EUR"}):
            with self.subTest(changes=changes), self.assertRaises(ValidationError):
                ApplicationInput.model_validate(application_payload(**changes))

    def test_publication_code_matches_complete_unique_index_prefix(self):
        base = dict(code="general-chat", name="通用模型", resource_id="1", data_policy="非敏感测试数据", version=0)
        self.assertEqual(PublishInput.model_validate(base).code, "general-chat")
        for code in ("Abc", "a" * 65, "a/b", "a_b"):
            with self.subTest(code=code), self.assertRaises(ValidationError):
                PublishInput.model_validate({**base, "code": code})


class FixtureIdentityClient:
    """仅替代认证服务网络边界，主体校验、权限依赖与业务SQL使用真实实现"""

    def __init__(self):
        self.tokens = {}
        self.people = {}
        self.disabled = set()
        self.target_unavailable = False

    async def get_browser_principal(self, cookie, user_id=None):
        person = self.tokens.get(cookie.get_secret_value())
        if person is None or int(person.id) in self.disabled:
            raise AppError(401, "login_required", "请重新登录")
        if user_id is None:
            return person
        if not person.admin:
            raise AppError(403, "administrator_required", "需要管理员")
        if self.target_unavailable:
            raise AppError(503, "identity_service_unavailable", "认证服务不可用")
        if user_id in self.disabled or user_id not in self.people:
            raise AppError(409, "applicant_unavailable", "申请人不可用")
        return self.people[user_id]

    async def get_key_owners(self, cookie, user_ids):
        person = await self.get_browser_principal(cookie)
        if not person.admin:
            raise AppError(403, "administrator_required", "需要管理员")
        return [KeyOwnerInfo(user_id=str(user_id), username=self.people[user_id].username,
            display_name=self.people[user_id].display_name, status=1, department_name="测试部门")
            for user_id in user_ids if user_id in self.people]

    async def get_usage_user_names(self, cookie, user_ids):
        await self.get_browser_principal(cookie)
        return {str(user_id): self.people[user_id].display_name for user_id in user_ids if user_id in self.people}


@unittest.skipUnless(os.environ.get("BLM_ACCESS_TEST_MYSQL"), "需显式提供隔离测试MySQL管理配置")
class AccessMySQLFixture(unittest.IsolatedAsyncioTestCase):
    migration_target = "head"
    fixture_permissions = {}

    @classmethod
    def setUpClass(cls):
        cls.root_settings = MySQLSettings.model_validate_json(os.environ["BLM_ACCESS_TEST_MYSQL"])
        if cls.root_settings.host != "127.0.0.1":
            raise RuntimeError("仅允许本机隔离MySQL测试")
        suffix = uuid4().hex[:12]
        cls.database = "blm_ai_platform_test_" + suffix
        cls.runtime_user = "blmai_test_" + suffix
        cls.runtime_password = SecretStr(secrets.token_urlsafe(32))
        cls.owns_database = False
        cls.owns_user = False
        cls.addClassCleanup(cls.cleanup_database)
        asyncio.run(cls.create_database())
        config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
        config.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "alembic"))
        migration = cls.root_settings.model_dump(mode="json")
        migration.update(database=cls.database, password=cls.root_settings.password.get_secret_value())
        with patch.dict(os.environ, {"BLM_MIGRATION_MYSQL": json.dumps(migration)}):
            command.upgrade(config, cls.migration_target)
        asyncio.run(cls.create_runtime_user())

    @classmethod
    def require_owned_name(cls):
        if not re.fullmatch(r"blm_ai_platform_test_[a-f0-9]{12}", cls.database):
            raise RuntimeError("测试数据库名不符合清理边界")
        if not re.fullmatch(r"blmai_test_[a-f0-9]{12}", cls.runtime_user):
            raise RuntimeError("测试账号名不符合清理边界")

    @classmethod
    async def create_database(cls):
        cls.require_owned_name()
        engine = create_mysql_engine(cls.root_settings.model_copy(update={"database": "mysql"}))
        try:
            async with engine.begin() as connection:
                await connection.execute(sa.text(f"CREATE DATABASE `{cls.database}`"))
                cls.owns_database = True
        finally:
            await engine.dispose()

    @classmethod
    async def create_runtime_user(cls):
        cls.require_owned_name()
        engine = create_mysql_engine(cls.root_settings.model_copy(update={"database": "mysql"}))
        try:
            async with engine.begin() as connection:
                await connection.execute(sa.text("CREATE USER :user@'localhost' IDENTIFIED BY :password"),
                                         dict(user=cls.runtime_user, password=cls.runtime_password.get_secret_value()))
                cls.owns_user = True
                await connection.execute(sa.text(f"GRANT SELECT ON `{cls.database}`.alembic_version TO '{cls.runtime_user}'@'localhost'"))
                grant_files = (("20261223_0020_current_service_grants.sql",) if cls.migration_target == "head" else
                    ("20261220_0004_model_grants.sql", "20261221_0005_access_grants.sql", "20261221_0006_invocation_grants.sql"))
                for name in grant_files:
                    source = (Path(__file__).resolve().parents[1] / "sql" / name).read_text(encoding="utf-8")
                    for line in source.splitlines():
                        if line.startswith("GRANT ") and "'blmai_platform'@'localhost'" in line:
                            sql = line.replace("blm_ai_platform.", f"`{cls.database}`.")
                            sql = sql.replace("`blm_ai_platform`.", f"`{cls.database}`.")
                            sql = sql.replace("'blmai_platform'@'localhost'", f"'{cls.runtime_user}'@'localhost'")
                            await connection.execute(sa.text(sql.rstrip(";")))
        finally:
            await engine.dispose()

    @classmethod
    def cleanup_database(cls):
        async def cleanup():
            cls.require_owned_name()
            engine = create_mysql_engine(cls.root_settings.model_copy(update={"database": "mysql"}))
            try:
                async with engine.begin() as connection:
                    if cls.owns_database:
                        await connection.execute(sa.text(f"DROP DATABASE `{cls.database}`"))
                    if cls.owns_user:
                        await connection.execute(sa.text(f"DROP USER '{cls.runtime_user}'@'localhost'"))
            finally:
                await engine.dispose()
        asyncio.run(cleanup())

    async def asyncSetUp(self):
        rate = patch.object(currency, "latest_exchange_rate", new=AsyncMock(return_value=dict(
            usd_cny=Decimal("7"), rate_date="2026-12-24", fetched_at=None,
            rate_available=True, source="synthetic exchange rate")))
        rate.start()
        self.addCleanup(rate.stop)
        self.root_engine = create_mysql_engine(self.root_settings.model_copy(update={"database": self.database}))
        self.addAsyncCleanup(self.root_engine.dispose)
        async with self.root_engine.begin() as connection:
            for table in reversed(metadata.sorted_tables):
                await connection.execute(table.delete())
            for table in reversed(resource_metadata.sorted_tables):
                await connection.execute(table.delete())
            await connection.execute(budget_currency.delete())
            await connection.execute(budget_currency.insert().values(id=1, currency=1))
            await connection.execute(sa.text("UPDATE alembic_version SET version_num=:revision"), {"revision": EXPECTED_SCHEMA_REVISION})
            await connection.execute(model_provider.insert().values(
                id=11, code="deepseek", name="测试厂商", base_url="https://api.deepseek.com", status=1,
            ))
            await connection.execute(model_resource.insert(), [
                dict(id=111, provider_id=11, model_code="fixture-model", name="测试型号", status=1),
                dict(id=112, provider_id=11, model_code="fixture-alternative", name="备用测试型号", status=1),
            ])
        settings = self.root_settings.model_copy(update={
            "database": self.database, "username": self.runtime_user, "password": self.runtime_password,
        })
        self.engine = create_mysql_engine(settings)
        self.addAsyncCleanup(self.engine.dispose)
        self.app = create_service_app("platform-gateway", description="isolated model access test", settings=ServiceSettings(
            service_name="platform-gateway", environment="test", storage_required=False, log_level="ERROR",
        ))
        self.app.include_router(access.router)
        self.app.include_router(invocation_router)
        self.app.include_router(compat_router)
        self.app.include_router(provider_router)
        self.identity = FixtureIdentityClient()
        self.cookies = {}
        for user_id, role in ((101, 4), (102, 4), (201, 1), (202, 1), (203, 2), (204, 3), (205, 5)):
            person = BrowserPrincipal(id=str(user_id), username=f"fixture_{user_id}", display_name=f"测试员工{user_id}",
                                      admin=role == 4, department_id="10", role_ids=[role],
                                      permissions=self.fixture_permissions.get(role, []))
            token = secrets.token_urlsafe(32)
            self.identity.people[user_id] = person
            self.identity.tokens[token] = person
            self.cookies[user_id] = token
        self.app.state.internal_client = self.identity
        self.app.state.storage = SimpleNamespace(session_factory=async_sessionmaker(self.engine, expire_on_commit=False))
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app, raise_app_exceptions=False), base_url="http://test")
        self.addAsyncCleanup(self.client.aclose)
        self.product = self.accept(await self.request("POST", "/admin/model-products/publish", 101, dict(
            code="fixture-chat", name="隔离测试逻辑模型", resource_id="111", data_policy="仅测试合成数据", version=0,
        )))
        self.accept(await self.request("PUT", "/admin/company-model-budgets/CNY", 101, dict(
            monthly_limit="1000", status=1, version=0, reason="隔离测试预算",
        )))

    def accept(self, response, status=200):
        self.assertEqual(response.status_code, status, response.text)
        return response.json()

    async def request(self, method, path, user=201, body=None, headers=None):
        values = {"Origin": "http://test", "X-Requested-With": "XMLHttpRequest", **(headers or {})}
        if user is not None:
            values["Cookie"] = "blm_session=" + self.cookies[user]
        return await self.client.request(method, "/api/v1" + path, headers=values, json=body)

    def apply_body(self, **changes):
        return application_payload(self.product["id"], self.product["route_id"], **changes)

    async def submit(self, user=201, **changes):
        return self.accept(await self.request("POST", "/model-applications", user, self.apply_body(**changes)))

    def decision_body(self, application, **changes):
        return dict(decision="approve", approved_monthly_budget="80", valid_until=application["valid_until"],
                    reason="批准隔离测试", request_key=str(uuid4()), version=application["version"], **changes)

    async def approve(self, application, user=101, body=None):
        return await self.request("POST", f"/admin/model-applications/{application['id']}/decisions", user,
                                  body or self.decision_body(application))

    async def counts(self):
        async with self.root_engine.connect() as connection:
            return {table.name: await connection.scalar(sa.select(sa.func.count()).select_from(table))
                    for table in (model_application, model_decision, model_grant, grant_budget, access_audit)}

    async def modify(self, statement):
        async with self.root_engine.begin() as connection:
            await connection.execute(statement)


class AccessMySQLTests(AccessMySQLFixture):
    fixture_permissions = {4: ["model:read", "model:edit", "model:publish", "model:subscription:review", "budget:manage"]}

    async def test_full_approval_persists_decision_grant_budget_and_audit(self):
        application = await self.submit()
        result = self.accept(await self.approve(application))
        self.assertEqual(result["status"], "approved")
        grants = self.accept(await self.request("GET", "/model-grants"))["items"]
        self.assertEqual(len(grants), 1)
        self.assertEqual(grants[0]["monthly_budget"], "80.000000")
        self.assertEqual(grants[0]["status"], "active")
        self.assertTrue(grants[0]["invocation_available"])
        queue = self.accept(await self.request("GET", "/admin/model-applications?status=approved", 101))["items"]
        self.assertEqual(queue[0]["id"], application["id"])
        self.assertEqual(queue[0]["grant"], grants[0])
        totals = await self.counts()
        for table in (model_application, model_decision, model_grant, grant_budget):
            self.assertEqual(totals[table.name], 1)
        self.assertEqual(totals[access_audit.name], 4)

    async def test_create_provider_model_enforces_capability_and_unique_code(self):
        path = "/admin/deepseek/models"
        body = dict(model_code="fixture-new", name="合成模型", debug_max_tokens=128, context_window=1024)
        self.accept(await self.request("POST", path, 201, body), 403)
        provider = self.accept(await self.request("POST", path, 101, body), 201)
        model = next(item for item in provider["models"] if item["id"] == body["model_code"])
        self.assertEqual((model["status"], model["max_output_tokens"], model["context_window"]), (0, 128, 1024))
        self.accept(await self.request("POST", path, 101, body), 409)

    async def test_rejection_records_opinion_without_creating_grant(self):
        application = await self.submit()
        body = dict(decision="reject", reason="不予批准", version=0, request_key=str(uuid4()))
        result = self.accept(await self.approve(application, body=body))
        self.assertEqual(result["status"], "rejected")
        self.assertEqual(result["decision"]["reason"], "不予批准")
        totals = await self.counts()
        self.assertEqual(totals[model_decision.name], 1)
        self.assertEqual(totals[model_grant.name], 0)
        self.assertEqual(totals[grant_budget.name], 0)

    async def test_cancel_releases_pending_slot_and_allows_new_application(self):
        application = await self.submit()
        self.accept(await self.request("POST", f"/model-applications/{application['id']}/cancel", body=dict(version=0)))
        replacement = await self.submit()
        self.assertNotEqual(application["id"], replacement["id"])
        self.assertEqual(replacement["status"], "pending")

    async def test_processed_application_cannot_be_cancelled(self):
        application = await self.submit()
        self.accept(await self.approve(application))
        self.accept(await self.request("POST", f"/model-applications/{application['id']}/cancel", body=dict(version=0)), 409)

    async def test_lists_and_cancellation_are_bound_to_current_employee(self):
        application = await self.submit()
        await self.submit(user=202)
        for user in (201, 202, 203):
            result = self.accept(await self.request("GET", "/model-applications", user))
            self.assertTrue(all(row["applicant_id"] == str(user) for row in result["items"]))
        self.accept(await self.request("POST", f"/model-applications/{application['id']}/cancel", 202, dict(version=0)), 404)

    async def test_client_cannot_spoof_applicant_or_tenant(self):
        body = self.apply_body(applicant_id="202", tenant_id=1)
        self.accept(await self.request("POST", "/model-applications", body=body), 422)
        self.assertEqual((await self.counts())[model_application.name], 0)

    async def test_non_platform_roles_cannot_approve_publish_or_change_budget(self):
        for user in (201, 203, 204, 205):
            with self.subTest(user=user):
                self.accept(await self.request("GET", "/admin/model-applications", user), 403)
                self.accept(await self.request("GET", "/admin/model-products", user), 403)
                self.accept(await self.request("GET", "/admin/company-model-budgets", user), 403)

    async def test_self_approval_is_forbidden_but_another_administrator_can_approve(self):
        application = await self.submit(user=101)
        self.accept(await self.approve(application), 403)
        self.assertEqual((await self.counts())[model_grant.name], 0)
        self.accept(await self.approve(application, user=102))

    async def test_duplicate_submission_returns_same_application(self):
        body = self.apply_body()
        first = self.accept(await self.request("POST", "/model-applications", body=body))
        second = self.accept(await self.request("POST", "/model-applications", body=body))
        self.assertEqual(first["id"], second["id"])
        self.assertEqual((await self.counts())[model_application.name], 1)

    async def test_submission_key_cannot_be_reused_with_changed_payload(self):
        body = self.apply_body()
        self.accept(await self.request("POST", "/model-applications", body=body))
        result = self.accept(await self.request("POST", "/model-applications", body={**body, "reason": "改变用途"}), 409)
        self.assertEqual(result["error"]["code"], "application_key_reused")

    async def test_duplicate_pending_application_is_rejected(self):
        await self.submit()
        self.accept(await self.request("POST", "/model-applications", body=self.apply_body()), 409)
        self.assertEqual((await self.counts())[model_application.name], 1)

    async def test_concurrent_same_key_submissions_return_one_application(self):
        body = self.apply_body()
        responses = await asyncio.gather(*(self.request("POST", "/model-applications", body=body) for _ in range(2)))
        results = [self.accept(response) for response in responses]
        self.assertEqual(results[0]["id"], results[1]["id"])
        self.assertEqual((await self.counts())[model_application.name], 1)

    async def test_concurrent_different_key_submissions_have_one_winner(self):
        responses = await asyncio.gather(*(self.request("POST", "/model-applications", body=self.apply_body()) for _ in range(2)))
        self.assertEqual(sorted(response.status_code for response in responses), [200, 409])
        self.assertEqual((await self.counts())[model_application.name], 1)

    async def test_repeated_approval_key_is_idempotent(self):
        application = await self.submit()
        body = self.decision_body(application)
        first = self.accept(await self.approve(application, body=body))
        second = self.accept(await self.approve(application, body=body))
        self.assertEqual(first["id"], second["id"])
        self.assertEqual((await self.counts())[model_grant.name], 1)

    async def test_approval_key_cannot_change_its_decision_payload(self):
        application = await self.submit()
        body = self.decision_body(application)
        self.accept(await self.approve(application, body=body))
        self.accept(await self.approve(application, body={**body, "reason": "修改决定"}), 409)
        self.assertEqual((await self.counts())[model_decision.name], 1)

    async def test_concurrent_identical_approval_retries_return_committed_result(self):
        application = await self.submit()
        body = self.decision_body(application)
        responses = await asyncio.gather(*(self.approve(application, body=body) for _ in range(2)))
        for response in responses:
            self.assertEqual(self.accept(response)["status"], "approved")
        self.assertEqual((await self.counts())[model_grant.name], 1)

    async def test_concurrent_approve_and_reject_have_one_terminal_decision(self):
        application = await self.submit()
        rejection = dict(decision="reject", reason="驳回", version=0, request_key=str(uuid4()))
        responses = await asyncio.gather(self.approve(application), self.approve(application, user=102, body=rejection))
        self.assertEqual(sorted(response.status_code for response in responses), [200, 409])
        self.assertEqual((await self.counts())[model_decision.name], 1)

    async def test_concurrent_approval_and_cancel_have_one_terminal_state(self):
        application = await self.submit()
        responses = await asyncio.gather(self.approve(application), self.request(
            "POST", f"/model-applications/{application['id']}/cancel", body=dict(version=0)))
        self.assertEqual(sorted(response.status_code for response in responses), [200, 409])
        records = self.accept(await self.request("GET", "/model-applications"))["items"]
        self.assertIn(records[0]["status"], ("approved", "cancelled"))

    async def test_missing_parent_budget_rejects_approval_without_partial_records(self):
        application = await self.submit()
        await self.modify(company_budget.delete())
        result = self.accept(await self.approve(application), 409)
        self.assertEqual(result["error"]["code"], "company_budget_required")
        self.assertEqual((await self.counts())[model_decision.name], 0)

    async def test_disabled_or_insufficient_parent_budget_rejects_approval(self):
        application = await self.submit()
        for values in (dict(status=0), dict(status=1, monthly_limit=Decimal("10"))):
            with self.subTest(values=values):
                await self.modify(company_budget.update().values(**values))
                self.accept(await self.approve(application), 409)
        self.assertEqual((await self.counts())[model_grant.name], 0)

    async def test_application_must_use_platform_budget_currency(self):
        result = self.accept(await self.request("POST", "/model-applications", body=self.apply_body(currency="USD")), 422)
        self.assertEqual(result["error"]["code"], "budget_currency_mismatch")
        self.assertEqual((await self.counts())[model_application.name], 0)

    async def test_approved_amount_cannot_exceed_requested_amount(self):
        application = await self.submit()
        body = {**self.decision_body(application), "approved_monthly_budget": "100.01"}
        result = self.accept(await self.approve(application, body=body), 422)
        self.assertEqual(result["error"]["code"], "approval_terms_exceeded")
        self.assertEqual((await self.counts())[model_grant.name], 0)

    async def test_approved_expiry_must_be_future_and_within_request(self):
        application = await self.submit()
        for until in (datetime.now(UTC) - timedelta(days=1), datetime.now(UTC) + timedelta(days=31)):
            with self.subTest(until=until):
                self.accept(await self.approve(application, body={**self.decision_body(application), "valid_until": until.isoformat()}), 422)

    async def test_stale_application_version_cannot_be_approved(self):
        application = await self.submit()
        self.accept(await self.approve(application, body={**self.decision_body(application), "version": 99}), 409)

    async def test_expired_application_cannot_be_submitted(self):
        body = self.apply_body(valid_until=(datetime.now(UTC) - timedelta(days=1)).isoformat())
        self.accept(await self.request("POST", "/model-applications", body=body), 422)

    async def test_disabled_applicant_cannot_be_approved(self):
        application = await self.submit()
        self.identity.disabled.add(201)
        result = self.accept(await self.approve(application), 409)
        self.assertEqual(result["error"]["code"], "applicant_unavailable")

    async def test_identity_service_failure_does_not_create_grant(self):
        application = await self.submit()
        self.identity.target_unavailable = True
        self.accept(await self.approve(application), 503)
        self.assertEqual((await self.counts())[model_grant.name], 0)

    async def test_disabled_model_or_deployment_blocks_approval(self):
        application = await self.submit()
        for table, condition in ((model_product, model_product.c.id == int(self.product["id"])),
                                 (model_provider, model_provider.c.id == 11), (model_resource, model_resource.c.id == 111)):
            with self.subTest(table=table.name):
                await self.modify(table.update().where(condition).values(status=0))
                self.accept(await self.approve(application), 409)
                await self.modify(table.update().where(condition).values(status=1))

    async def test_changed_data_destination_requires_republication(self):
        application = await self.submit()
        await self.modify(model_provider.update().values(base_url="https://api.deepseek.com/v1"))
        result = self.accept(await self.approve(application), 409)
        self.assertEqual(result["error"]["code"], "model_deployment_changed")

    async def test_new_route_does_not_expand_old_grant_and_stale_pending_cannot_approve(self):
        first = await self.submit()
        self.accept(await self.approve(first))
        pending = await self.submit(user=202)
        self.accept(await self.request("POST", "/admin/model-products/publish", 101, dict(
            code="fixture-chat", name="新版模型", resource_id="112", data_policy="新数据范围", version=1,
        )))
        self.accept(await self.approve(pending), 409)
        old = self.accept(await self.request("GET", "/model-grants"))["items"][0]
        self.assertEqual(old["route"]["id"], self.product["route_id"])
        self.assertEqual(old["status"], "active")

    async def test_renewal_atomically_replaces_old_active_grant(self):
        first = await self.submit()
        self.accept(await self.approve(first))
        renewal = await self.submit(requested_monthly_budget="200")
        self.accept(await self.approve(renewal, body={**self.decision_body(renewal), "approved_monthly_budget": "150"}))
        grants = self.accept(await self.request("GET", "/model-grants"))["items"]
        self.assertEqual(sorted(row["status"] for row in grants), ["active", "revoked"])
        self.assertEqual((await self.counts())[grant_budget.name], 2)

    async def test_revocation_keeps_approval_fact_and_rejects_stale_retry(self):
        application = await self.submit()
        self.accept(await self.approve(application))
        grant = self.accept(await self.request("GET", "/model-grants"))["items"][0]
        body = dict(reason="测试撤权", version=grant["version"])
        path = f"/admin/model-grants/{grant['id']}/revoke"
        self.accept(await self.request("POST", path, 101, body))
        self.accept(await self.request("POST", path, 101, body), 409)
        record = self.accept(await self.request("GET", "/model-applications"))["items"][0]
        self.assertEqual(record["status"], "approved")

    async def test_expired_or_disabled_grants_are_not_reported_as_active(self):
        application = await self.submit()
        self.accept(await self.approve(application))
        await self.modify(model_grant.update().values(valid_until=datetime.now(UTC).replace(tzinfo=None) - timedelta(days=1)))
        result = self.accept(await self.request("GET", "/model-grants"))["items"][0]
        self.assertEqual(result["status"], "expired")
        self.assertEqual(result["effective_monthly_cap"], "0")

    async def test_current_parent_cap_limits_grant_without_changing_approved_budget(self):
        application = await self.submit()
        self.accept(await self.approve(application))
        await self.modify(company_budget.update().values(monthly_limit=Decimal("20")))
        result = self.accept(await self.request("GET", "/model-grants"))["items"][0]
        self.assertEqual(result["monthly_budget"], "80.000000")
        self.assertEqual(result["effective_monthly_cap"], "20.000000")
        await self.modify(company_budget.update().values(status=0))
        result = self.accept(await self.request("GET", "/model-grants"))["items"][0]
        self.assertEqual(result["status"], "suspended")

    async def test_audit_failure_rolls_back_decision_budget_and_old_grant_replacement(self):
        first = await self.submit()
        self.accept(await self.approve(first))
        renewal = await self.submit()
        before = await self.counts()
        with patch.object(access, "audit", new=AsyncMock(side_effect=AppError(503, "fixture_audit_failure", "审计注入故障"))):
            self.accept(await self.approve(renewal), 503)
        self.assertEqual(await self.counts(), before)
        grants = self.accept(await self.request("GET", "/model-grants"))["items"]
        self.assertEqual(grants[0]["status"], "active")
        rows = self.accept(await self.request("GET", "/model-applications"))["items"]
        self.assertEqual(next(row for row in rows if row["id"] == renewal["id"])["status"], "pending")

    async def test_other_tenant_metadata_is_not_visible(self):
        await self.modify(model_product.insert().values(id=9999, tenant_id=1, code="foreign-model", name="其他公司", status=1))
        result = self.accept(await self.request("GET", "/model-catalog"))
        self.assertEqual(result["total"], 1)

    async def test_schema_mismatch_blocks_new_features(self):
        await self.modify(sa.text("UPDATE alembic_version SET version_num='20261220_0004'"))
        response = self.accept(await self.request("GET", "/model-catalog"), 503)
        self.assertEqual(response["error"]["code"], "model_access_migration_required")

    async def test_browser_origin_and_missing_session_are_enforced(self):
        self.accept(await self.request("GET", "/model-catalog", user=None), 401)
        self.accept(await self.request("POST", "/model-applications", body=self.apply_body(), headers={"Origin": "https://other.test"}), 403)

    async def test_new_model_routes_are_not_captured_by_provider_route(self):
        for path in ("/admin/model-products?page=1", "/admin/model-applications?page=1", "/admin/model-grants?page=1"):
            with self.subTest(path=path):
                self.accept(await self.request("GET", path, 101))

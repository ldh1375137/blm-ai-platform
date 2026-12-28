"""验证存储失败边界、迁移版本和资源生命周期"""

from contextlib import asynccontextmanager
from pathlib import Path
import secrets
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from alembic.config import Config
from alembic.script import ScriptDirectory
import httpx
from pydantic import ValidationError
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy.exc import OperationalError

from blm_ai_platform.shared.app_factory import create_service_app
from blm_ai_platform.shared.db.connection import create_mysql_engine, mysql_url
from blm_ai_platform.shared.db.schema import EXPECTED_SCHEMA_REVISION
from blm_ai_platform.shared.settings import MySQLSettings, ServiceSettings
from blm_ai_platform.shared.storage import ServiceStorage


class MigrationContractTests(unittest.TestCase):
    def test_application_version_matches_single_migration_head(self):
        config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
        self.assertEqual(ScriptDirectory.from_config(config).get_heads(), [EXPECTED_SCHEMA_REVISION])

    def test_production_cannot_skip_storage_readiness(self):
        with self.assertRaises(ValidationError):
            ServiceSettings(service_name="auth-service", environment="production", storage_required=False)

    def test_local_cannot_skip_storage_readiness(self):
        with self.assertRaises(ValidationError):
            ServiceSettings(service_name="auth-service", storage_required=False)

    def test_password_is_not_embedded_in_url_representation(self):
        secret = secrets.token_urlsafe(32)
        url = mysql_url(MySQLSettings(username="app", password=secret))
        self.assertFalse(secret in str(url), "连接表示泄露密码")
        self.assertEqual(url.password, secret)

    def test_pinned_public_key_is_passed_to_driver_without_enabling_retrieval(self):
        settings = MySQLSettings(
            username="app", password=secrets.token_urlsafe(32), server_public_key_file="public.pem",
        )
        with patch("blm_ai_platform.shared.db.connection.Path.read_bytes", return_value=b"public key"):
            with patch("blm_ai_platform.shared.db.connection.create_async_engine") as factory:
                create_mysql_engine(settings)
                arguments = factory.call_args.kwargs["connect_args"]
                self.assertEqual(arguments["server_public_key"], b"public key")
                self.assertNotIn("allow_public_key_retrieval", arguments)


class StorageTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.storage = ServiceStorage(ServiceSettings(service_name="auth-service"))

    def install_database(self, revisions=None, failure=None):
        result = MagicMock()
        result.scalars.return_value = revisions if revisions is not None else [EXPECTED_SCHEMA_REVISION]
        connection = MagicMock()
        connection.execute = AsyncMock(side_effect=failure) if failure else AsyncMock(return_value=result)

        @asynccontextmanager
        async def connect():
            yield connection

        self.storage.engine = MagicMock()
        self.storage.engine.connect = connect
        self.storage.engine.dispose = AsyncMock()
        return connection

    def install_redis(self, failure=None):
        self.storage.redis = MagicMock()
        self.storage.redis.ping = AsyncMock(side_effect=failure, return_value=True)
        self.storage.redis.aclose = AsyncMock()

    async def test_missing_configuration_is_not_ready(self):
        self.assertEqual(await self.storage.check_readiness(), {
            "mysql": "not_configured", "schema": "not_configured", "redis": "not_configured",
        })

    async def test_current_schema_and_redis_are_ready(self):
        connection = self.install_database()
        self.install_redis()
        self.assertEqual(await self.storage.check_readiness(), {"mysql": "ok", "schema": "ok", "redis": "ok"})
        statements = [str(call.args[0]) for call in connection.execute.await_args_list]
        self.assertEqual(statements, ["SELECT 1", "SELECT version_num FROM alembic_version"])

    async def test_older_schema_is_not_ready(self):
        self.install_database(revisions=["previous-version"])
        self.assertEqual((await self.storage.check_readiness())["schema"], "version_mismatch")

    async def test_older_agent_schema_requires_migration_for_current_models(self):
        self.storage.settings.agent_definitions_enabled = True
        self.install_database(revisions=["20261228_0029"])
        self.install_redis()
        self.assertEqual(await self.storage.check_readiness(), {"mysql": "ok", "schema": "version_mismatch", "redis": "ok"})

    async def test_newer_schema_is_not_ready(self):
        self.install_database(revisions=["next-version"])
        self.assertEqual((await self.storage.check_readiness())["schema"], "version_mismatch")

    async def test_multiple_schema_heads_are_not_ready(self):
        self.install_database(revisions=[EXPECTED_SCHEMA_REVISION, "another-head"])
        self.assertEqual((await self.storage.check_readiness())["schema"], "version_mismatch")

    async def test_database_failure_does_not_hide_redis_status(self):
        self.install_database(failure=OperationalError("SELECT 1", {}, RuntimeError("private-details")))
        self.install_redis()
        result = await self.storage.check_readiness()
        self.assertEqual(result, {"mysql": "unavailable", "schema": "unavailable", "redis": "ok"})
        self.assertNotIn("private-details", str(result))

    async def test_missing_version_table_is_not_ready(self):
        connection = self.install_database()
        connection.execute.side_effect = [MagicMock(), OperationalError("version query", {}, RuntimeError())]
        result = await self.storage.check_readiness()
        self.assertEqual(result["mysql"], "ok")
        self.assertEqual(result["schema"], "unavailable")

    async def test_redis_failure_does_not_hide_database_status(self):
        self.install_database()
        self.install_redis(failure=RedisConnectionError("private-details"))
        self.assertEqual(await self.storage.check_readiness(), {
            "mysql": "ok", "schema": "ok", "redis": "unavailable",
        })

    async def test_timeouts_do_not_escape_to_health_response(self):
        self.install_database(failure=TimeoutError())
        self.install_redis(failure=TimeoutError())
        self.assertEqual(await self.storage.check_readiness(), {
            "mysql": "unavailable", "schema": "unavailable", "redis": "unavailable",
        })

    async def test_close_releases_both_pools(self):
        self.install_database()
        self.install_redis()
        await self.storage.close()
        self.storage.engine.dispose.assert_awaited_once()
        self.storage.redis.aclose.assert_awaited_once()

    async def test_mysql_is_disposed_even_if_redis_close_fails(self):
        self.install_database()
        self.install_redis()
        self.storage.redis.aclose.side_effect = RuntimeError("close failed")
        with self.assertRaises(RuntimeError):
            await self.storage.close()
        self.storage.engine.dispose.assert_awaited_once()

    async def test_service_redis_namespaces_are_distinct(self):
        other = ServiceStorage(ServiceSettings(service_name="mcp-gateway"))
        self.assertNotEqual(self.storage.redis_key("same"), other.redis_key("same"))

    async def test_liveness_survives_missing_storage_while_readiness_fails(self):
        app = create_service_app("mcp-gateway", description="storage test")
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://local") as client:
                self.assertEqual((await client.get("/healthz")).status_code, 200)
                response = await client.get("/readyz")
                self.assertEqual(response.status_code, 503)
                self.assertEqual(response.json()["checks"]["mysql"], "not_configured")

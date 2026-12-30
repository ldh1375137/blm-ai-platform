"""隔离 MySQL 与模拟 AMS，覆盖最小权限、续期及并发撤销。"""

from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from cryptography.fernet import Fernet
from pydantic import SecretStr
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import async_sessionmaker

from test_model_access import AccessMySQLFixture
from blm_ai_platform.auth_service.models import platform_user
from blm_ai_platform.mcp_gateway import business_authorization as authorization, business_renewal as renewal
from blm_ai_platform.shared.errors import AppError
from blm_ai_platform.mcp_gateway.models import business_scope
from blm_ai_platform.shared.db.connection import create_mysql_engine


class RenewalDatabaseTests(AccessMySQLFixture):
    async def asyncSetUp(self):
        root = create_mysql_engine(self.root_settings.model_copy(update={"database": self.database}))
        self.addAsyncCleanup(root.dispose)
        async with root.begin() as db:
            for table, grants in (("sys_user", "SELECT (id, status, tenant_id, is_deleted)"),
                                  ("sys_user_business_binding", "SELECT, INSERT, UPDATE"),
                                  ("sys_user_business_credential", "SELECT, INSERT, UPDATE, DELETE"),
                                  ("sys_mcp_audit", "INSERT")):
                await db.execute(sa.text(f"GRANT {grants} ON `{self.database}`.`{table}` TO '{self.runtime_user}'@'localhost'"))
            await db.execute(platform_user.insert().values(id=81001, username="renewal_test", display_name="合成", status=1))
            await db.execute(business_scope.insert().values(id=81001, source_digest="c"*64,
                business_user_id=123, business_system="AMS", lock_version=2))
        engine = create_mysql_engine(self.root_settings.model_copy(update={"database": self.database,
            "username": self.runtime_user, "password": self.runtime_password}))
        self.addAsyncCleanup(engine.dispose)
        self.sessions = async_sessionmaker(engine)
        self.scope = dict(user_id="81001", source_digest="c"*64, version=2, binding=dict(id="123"), source_changed=False)
        self.actor = SimpleNamespace(id="81001")
        self.request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(
            settings=SimpleNamespace(business_password_master_key=SecretStr(Fernet.generate_key().decode())),
            storage=SimpleNamespace(session_factory=self.sessions))))

    async def test_login_renew_and_remove_with_runtime_grants(self):
        password = SecretStr("synthetic-test")
        async with self.sessions() as db:
            self.assertTrue(await renewal.valid_binding(db, self.scope, locked=True))
            await renewal.store_consent(db, self.request, self.actor, self.scope, password, 54000)
            row = await renewal.read_row(db, self.actor.id)
            self.assertEqual(renewal.unseal(self.request, self.scope, row["credential_ciphertext"]), password)
            await db.execute(renewal.credentials.update().values(next_renew_time=renewal.now()-timedelta(seconds=1)))
            await db.commit()
        with (
            patch.object(renewal, "login_lock", return_value=MagicMock()),
            patch.object(renewal, "source_settings", return_value=(None, self.scope["source_digest"])),
            patch.object(renewal, "session_status", new=AsyncMock(return_value=dict(status="expired"))),
            patch.object(renewal, "authenticate", new=AsyncMock(return_value=(SecretStr("synthetic"), 54000))) as login,
            patch.object(renewal, "save_session", new=AsyncMock()) as save,
        ):
            await renewal.run_due(self.request)
            await renewal.run_due(self.request)
            login.assert_awaited_once()
            save.assert_awaited_once()
            async with self.sessions() as db:
                info = await renewal.renewal_info(db, self.request, self.actor)
                self.assertTrue(info["last"] and info["enabled"])
                self.assertNotIn("credential_ciphertext", info)
            with patch.object(renewal, "authorized_token", new=AsyncMock(side_effect=[
                    AppError(403, "business_authorization_required", "expired"), SecretStr("renewed")])):
                result = await renewal.tool_token(self.request, self.actor, self.scope)
                self.assertEqual(result, SecretStr("renewed"))
                self.assertEqual(login.await_count, 2)
            async with self.sessions() as db:
                with (
                    patch.object(authorization, "effective_scope", new=AsyncMock(return_value=self.scope)),
                    patch.object(authorization, "audit_action", new=AsyncMock()),
                    patch.object(authorization, "revoke_session", new=AsyncMock()) as revoke,
                ):
                    await authorization.disable_renewal(self.actor, db, self.request)
                    revoke.assert_not_awaited()
                    self.assertIsNone(await renewal.read_row(db, self.actor.id))
            await renewal.renew(self.request, self.actor, self.scope, on_demand=True)
            self.assertEqual(login.await_count, 2)

"""隔离MySQL验证存量外键移除、资料及索引保留与当前模型声明"""

import asyncio
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from alembic import command
from alembic.config import Config
import sqlalchemy as sa

from test_model_access import AccessMySQLFixture
from blm_ai_platform.auth_service import models as auth
from blm_ai_platform.auth_service.system_models import metadata as system_metadata
from blm_ai_platform.platform_gateway import access_models as access, models as resources
from blm_ai_platform.platform_gateway.invocation_models import metadata as invocation_metadata
from blm_ai_platform.shared.db.connection import create_mysql_engine
from blm_ai_platform.shared.db.schema import EXPECTED_SCHEMA_REVISION


class LogicalRelationModelTests(unittest.TestCase):
    def test_all_current_models_have_no_physical_foreign_keys(self):
        for metadata in (auth.metadata, system_metadata, resources.metadata, access.metadata, invocation_metadata):
            for table in metadata.tables.values():
                with self.subTest(table=table.name):
                    self.assertFalse(table.foreign_key_constraints)


class LogicalRelationMigrationTests(AccessMySQLFixture):
    migration_target = "20261221_0009"

    @classmethod
    async def snapshot(cls):
        engine = create_mysql_engine(cls.root_settings.model_copy(update={"database": cls.database}))
        try:
            async with engine.connect() as connection:
                names = await connection.run_sync(lambda c: sa.inspect(c).get_table_names())
                indexes = await connection.run_sync(lambda c: {
                    name: sa.inspect(c).get_indexes(name) for name in names if name != "alembic_version"})
                foreign_keys = await connection.run_sync(lambda c: {
                    name: sa.inspect(c).get_foreign_keys(name) for name in names if name != "alembic_version"})
                rows = {name: (await connection.execute(sa.text(f"SELECT * FROM `{name}` ORDER BY id"))).all()
                        for name in names if name != "alembic_version"}
                revision = await connection.scalar(sa.text("SELECT version_num FROM alembic_version"))
                return indexes, foreign_keys, rows, revision
        finally:
            await engine.dispose()

    @classmethod
    def setUpClass(cls):
        super().setUpClass()

        async def seed():
            engine = create_mysql_engine(cls.root_settings.model_copy(update={"database": cls.database}))
            try:
                async with engine.begin() as connection:
                    for table, values in (
                        (auth.platform_user, dict(id=901, username="migration_fixture", status=1)),
                        (auth.local_credential, dict(id=902, user_id=901)),
                        (auth.auth_department, dict(id=903, name="迁移部门")),
                        (auth.auth_user_role, dict(id=904, user_id=901, role_id=1)),
                        (auth.auth_managed_department, dict(id=905, user_id=901, department_id=903)),
                        (auth.feishu_identity, dict(id=906, user_id=901, app_id="cli_fixture",
                                                   tenant_key="fixture", open_id="ou_fixture")),
                        (auth.feishu_department, dict(id=907, department_id=903, tenant_key="fixture",
                                                     open_department_id="od-fixture")),
                        (resources.model_provider, dict(id=9901, code="migration_fixture")),
                        (resources.model_credential, dict(id=9902, provider_id=9901)),
                        (resources.model_resource, dict(id=9903, provider_id=9901, model_code="fixture")),
                        (access.model_product, dict(id=9910, code="migration_fixture")),
                        (access.model_route, dict(id=9911, product_id=9910)),
                        (access.model_application, dict(id=9912, applicant_id=901, product_id=9910, route_id=9911)),
                        (access.model_decision, dict(id=9913, application_id=9912)),
                        (access.model_grant, dict(id=9914, application_id=9912)),
                        (access.grant_budget, dict(id=9915, grant_id=9914)),
                    ):
                        await connection.execute(table.insert().values(**values))
            finally:
                await engine.dispose()

        asyncio.run(seed())
        cls.before = asyncio.run(cls.snapshot())
        config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
        config.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "alembic"))
        migration = cls.root_settings.model_dump(mode="json")
        migration.update(database=cls.database, password=cls.root_settings.password.get_secret_value())
        with patch.dict(os.environ, {"BLM_MIGRATION_MYSQL": json.dumps(migration)}):
            command.upgrade(config, "head")
        cls.after = asyncio.run(cls.snapshot())

    async def asyncSetUp(self):
        pass

    async def test_upgrade_removes_all_fourteen_foreign_keys(self):
        self.assertEqual(sum(map(len, self.before[1].values())), 14)
        self.assertEqual(sum(map(len, self.after[1].values())), 0)
        self.assertEqual(self.before[3], "20261221_0009")
        self.assertEqual(self.after[3], EXPECTED_SCHEMA_REVISION)

    async def test_upgrade_preserves_every_index_and_business_row(self):
        self.assertEqual(self.before[0], self.after[0])
        self.assertEqual(self.before[2], self.after[2])

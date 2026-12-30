"""隔离MySQL验证0011回填主部门、字段规范与无外键关系"""

import asyncio
import json
import os
from pathlib import Path
from unittest.mock import patch

from alembic import command
from alembic.config import Config
import sqlalchemy as sa

from test_model_access import AccessMySQLFixture
from blm_ai_platform.shared.db.connection import create_mysql_engine


class DepartmentMembershipMigrationTests(AccessMySQLFixture):
    migration_target = "20261221_0010"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()

        async def seed():
            engine = create_mysql_engine(cls.root_settings.model_copy(update={"database": cls.database}))
            try:
                async with engine.begin() as connection:
                    await connection.execute(sa.text("INSERT INTO auth_department (id,name) VALUES (801,'合成部门')"))
                    await connection.execute(sa.text("""INSERT INTO platform_user
                        (id,username,department_id,is_deleted) VALUES
                        (811,'fixture_valid',801,0),(812,'fixture_zero',0,0),
                        (813,'fixture_orphan',899,0),(814,'fixture_deleted',801,1)"""))
            finally:
                await engine.dispose()

        asyncio.run(seed())
        config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
        config.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "alembic"))
        migration = cls.root_settings.model_dump(mode="json")
        migration.update(database=cls.database, password=cls.root_settings.password.get_secret_value())
        with patch.dict(os.environ, {"BLM_MIGRATION_MYSQL": json.dumps(migration)}):
            command.upgrade(config, "20261222_0011")

    async def asyncSetUp(self):
        # 历史迁移库使用当期表结构，不执行当前应用的数据夹具。
        pass

    async def test_backfill_preserves_users_and_excludes_deleted_unassigned_orphan(self):
        engine = create_mysql_engine(self.root_settings.model_copy(update={"database": self.database}))
        try:
            async with engine.connect() as connection:
                rows = (await connection.execute(sa.text(
                    "SELECT user_id,department_id FROM auth_user_department ORDER BY user_id"))).all()
                self.assertEqual(rows, [(811, 801)])
                self.assertEqual(await connection.scalar(sa.text(
                    "SELECT COUNT(*) FROM platform_user WHERE id IN (811,812,813,814)")), 4)
                self.assertEqual(await connection.scalar(sa.text(
                    "SELECT version_num FROM alembic_version")), "20261222_0011")
        finally:
            await engine.dispose()

    async def test_table_has_unique_membership_audit_defaults_and_no_foreign_keys(self):
        engine = create_mysql_engine(self.root_settings.model_copy(update={"database": self.database}))
        try:
            async with engine.connect() as connection:
                def inspect(sync):
                    inspector = sa.inspect(sync)
                    return (inspector.get_foreign_keys("auth_user_department"),
                        inspector.get_indexes("auth_user_department"), inspector.get_columns("auth_user_department"))
                foreign_keys, indexes, columns = await connection.run_sync(inspect)
                self.assertEqual(foreign_keys, [])
                self.assertTrue(any(index["unique"] and index["column_names"] ==
                    ["tenant_id", "user_id", "department_id"] for index in indexes))
                self.assertTrue(all(not col["nullable"] and col["default"] is not None and col["comment"]
                    for col in columns))
        finally:
            await engine.dispose()

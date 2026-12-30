"""替换本机首批业务工具与Skill配置，保留历史版本、运行记录及日志"""

import argparse
import asyncio
import json
import secrets
from datetime import UTC, datetime
from pathlib import Path

import sqlalchemy as sa

from blm_ai_platform.auth_service.models import auth_role
from blm_ai_platform.mcp_gateway.business_api import configured_api_tools
from blm_ai_platform.mcp_gateway.models import audit, server, tool
from blm_ai_platform.platform_gateway.skill_models import skill, skill_audit, skill_role, skill_version
from blm_ai_platform.platform_gateway.skills import SkillInput
from blm_ai_platform.shared.db.connection import create_mysql_engine
from blm_ai_platform.shared.db.schema import schema_revision_supported
from blm_ai_platform.shared.settings import MigrationSettings, ServiceSettings


def identifier():
    return secrets.randbelow(2**63 - 1) + 1


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="执行替换；默认只读预览")
    parser.add_argument("--backup-directory", type=Path, required=True)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    catalog = json.loads((root / "config/business-skills.phase1.json").read_text(encoding="utf-8"))
    contents = [SkillInput.model_validate({key: value for key, value in row.items() if key != "role_codes"})
        for row in catalog]
    if len(contents) != 9 or len({row.code for row in contents}) != 9:
        raise RuntimeError("首批目录必须包含9个不同编码的Skill")
    settings = MigrationSettings()
    if settings.mysql.host != "127.0.0.1" or settings.mysql.database != "blm_ai_platform":
        raise RuntimeError("只允许操作本机blm_ai_platform数据库")
    engine = create_mysql_engine(settings.mysql)
    now = datetime.now(UTC).replace(tzinfo=None, microsecond=0)
    operator = "phase1-catalog-maintenance"
    stamp = dict(create_user_name=operator, modify_user_name=operator)
    changed = dict(modify_user_name=operator, modify_date=now,
        lock_version=sa.literal_column("lock_version") + 1)
    request_id = "phase1-catalog-" + secrets.token_hex(8)
    role_names = {"ai_business_reference": "业务基础资料查询", "ai_warehouse_query": "仓库作业查询",
        "ai_customer_service": "内部客服查询", "ai_oms_customer": "OMS客户查询"}
    tables = [skill, skill_version, skill_role, skill_audit, server, tool, audit, auth_role]
    try:
        async with engine.begin() as db:
            revision = await db.scalar(sa.text("SELECT version_num FROM alembic_version"))
            if not schema_revision_supported(revision, agent_definitions_enabled=True):
                raise RuntimeError("数据库版本与当前代码不一致")
            tools = await configured_api_tools(db, ServiceSettings(service_name="mcp-gateway"))
            names = {item.name for item in tools}
            if any(not row.tools or set(row.tools) - names for row in contents):
                raise RuntimeError("Skill工具范围为空或引用了不存在的工具")
            previous = {}
            for table in tables:
                previous[table.name] = [dict(row) for row in (await db.execute(sa.select(table)
                    .where(table.c.tenant_id == 0).with_for_update())).mappings()]
            active = lambda table: sa.and_(table.c.tenant_id == 0, table.c.is_deleted == 0)
            print(json.dumps(dict(apply=args.apply, tools=len(tools), skills=len(contents),
                previous_skills=sum(row["is_deleted"] == 0 for row in previous[skill.name]),
                previous_remote_tools=sum(row["is_deleted"] == 0 for row in previous[tool.name]),
                roles=list(role_names.values())), ensure_ascii=False))
            if not args.apply:
                return
            args.backup_directory.mkdir(parents=True, exist_ok=True)
            backup = args.backup_directory / (request_id + ".json")
            with backup.open("x", encoding="utf-8") as output:
                json.dump(previous, output, ensure_ascii=False, indent=2, default=str)
            archived = dict(is_deleted=1, delete_date=now, delete_user_name=operator, **changed)
            for row in previous[skill.name]:
                if row["is_deleted"]:
                    continue
                # 唯一编码不含删除标记，归档原编码后创建全新Skill，历史快照保持原样
                await db.execute(skill.update().where(skill.c.id == row["id"]).values(
                    code="archived-" + str(row["id"]) + "-" + secrets.token_hex(4), status=2, **archived))
                await db.execute(skill_audit.insert().values(id=identifier(), skill_id=row["id"],
                    action="skill:delete", request_id=request_id,
                    details=dict(previous_code=row["code"], reason="替换首批业务目录", historical_versions_retained=True),
                    **stamp))
            await db.execute(skill_role.update().where(active(skill_role)).values(**archived))
            for table in (tool, server):
                for row in previous[table.name]:
                    if not row["is_deleted"]:
                        await db.execute(table.update().where(table.c.id == row["id"]).values(status=0, **archived))
                        await db.execute(audit.insert().values(id=identifier(), action="catalog:delete",
                            target_id=row["id"], request_id=request_id,
                            details=dict(table=table.name, name=row["name"], reason="替换首批业务目录"), **stamp))
            roles = {}
            for code, name in role_names.items():
                existing = next((row for row in previous[auth_role.name] if row["code"] == code), None)
                if existing:
                    if existing["is_deleted"] or existing["status"] != 1:
                        raise RuntimeError("业务查询角色已存在但不可用，停止替换")
                    roles[code] = existing["id"]
                else:
                    roles[code] = identifier()
                    await db.execute(auth_role.insert().values(id=roles[code], code=code, name=name, status=1,
                        remark="首批业务Skill使用资格；不自动授予员工或替代业务数据权限", **stamp))
            for row, content in zip(catalog, contents, strict=True):
                skill_id, version_id = identifier(), identifier()
                payload = content.model_dump()
                await db.execute(skill.insert().values(id=skill_id, status=1, published_version_id=version_id,
                    version_number=1, **payload, **stamp))
                snapshot = dict(id=str(skill_id), version_id=str(version_id), version=1, **payload)
                await db.execute(skill_version.insert().values(id=version_id, skill_id=skill_id, version=1,
                    snapshot=snapshot, **stamp))
                for code in row["role_codes"]:
                    await db.execute(skill_role.insert().values(id=identifier(), skill_id=skill_id,
                        role_id=roles[code], **stamp))
                await db.execute(skill_audit.insert().values(id=identifier(), skill_id=skill_id,
                    action="skill:create", request_id=request_id,
                    details=dict(changes={key: dict(before=None, after=value) for key, value in payload.items()}), **stamp))
                await db.execute(skill_audit.insert().values(id=identifier(), skill_id=skill_id,
                    action="skill:roles", request_id=request_id,
                    details=dict(changes=dict(role_ids=dict(before=[], after=[str(roles[code])
                        for code in row["role_codes"]]))), **stamp))
                await db.execute(skill_audit.insert().values(id=identifier(), skill_id=skill_id,
                    action="skill:publish", request_id=request_id,
                    details=dict(version=1, version_id=str(version_id),
                        changes=dict(status=dict(before=0, after=1))), **stamp))
            await db.execute(audit.insert().values(id=identifier(), action="catalog:replace", target_id=0,
                request_id=request_id, details=dict(tools=[item.name for item in tools],
                    skills=[item.code for item in contents], source="business-tool-catalog"), **stamp))
            print(json.dumps(dict(backup=str(backup), published_skills=9, assigned_users=0), ensure_ascii=False))
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())

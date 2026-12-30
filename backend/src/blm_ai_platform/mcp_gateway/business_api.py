"""管理受控业务工具目录及启停状态"""

import json
from pathlib import Path

import sqlalchemy as sa

from blm_ai_platform.shared.business_contracts import validate_tools
from blm_ai_platform.mcp_gateway.models import builtin_catalog, builtin_tool_config
from blm_ai_platform.shared.db.schema import BUSINESS_TOOL_CONFIG_REVISIONS, MCP_BUILTIN_CATALOG_REVISION, MCP_SERVICE_PROFILE_REVISION
from blm_ai_platform.shared.errors import AppError


def api_tools(settings):
    """迁移前版本读取旧文件，数据库配置启用后只读取数据库。"""
    path = Path(settings.business_api_tools_file) if settings.business_api_tools_file else (
        Path(__file__).resolve().parents[3] / "config" / "business-tools.test.json")
    try:
        raw = path.read_bytes()
        if len(raw) > 131072:
            raise ValueError()
        return validate_tools(settings, json.loads(raw))
    except (OSError, ValueError, RecursionError):
        raise AppError(503, "business_tool_config_invalid", "业务API工具配置无效，请管理员核对") from None


async def configured_api_tools(db, settings):
    revision = await db.scalar(sa.text("SELECT version_num FROM alembic_version"))
    if revision not in BUSINESS_TOOL_CONFIG_REVISIONS:
        return api_tools(settings)
    rows = (await db.execute(sa.select(builtin_tool_config).where(builtin_tool_config.c.enabled == 1)
        .order_by(builtin_tool_config.c.sort_order, builtin_tool_config.c.name).limit(65))).mappings().all()
    definitions = [{**row["definition"], "name": row["name"], "business_system": row["business_system"]}
        if isinstance(row["definition"], dict) else None for row in rows]
    return validate_tools(settings, definitions)


def builtin_catalog_query(revision):
    if revision in BUSINESS_TOOL_CONFIG_REVISIONS and revision >= MCP_SERVICE_PROFILE_REVISION:
        return sa.select(builtin_catalog)
    c = builtin_catalog.c
    return sa.select(c.business_system, c.removed_tools, c.is_deleted, c.lock_version)


async def builtin_catalog_states(db):
    revision = await db.scalar(sa.text("SELECT version_num FROM alembic_version"))
    if revision not in {
        MCP_BUILTIN_CATALOG_REVISION, *BUSINESS_TOOL_CONFIG_REVISIONS,
    }:
        return {}
    rows = (await db.execute(builtin_catalog_query(revision))).mappings().all()
    return {row["business_system"]: row for row in rows}


def filter_builtin_tools(tools, states):
    return [tool for tool in tools if not states.get(tool.business_system, {}).get("is_deleted")
        and tool.name not in states.get(tool.business_system, {}).get("removed_tools", ())]


async def active_api_tools(db, settings):
    return filter_builtin_tools(await configured_api_tools(db, settings), await builtin_catalog_states(db))

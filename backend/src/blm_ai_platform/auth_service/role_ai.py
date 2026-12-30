"""角色使用范围，工具按服务与稳定名称授权"""
import sqlalchemy as sa
from blm_ai_platform.shared.errors import AppError

links = sa.table("fd_role_ai_resource", sa.column("role_id"), sa.column("resource_type"),
    sa.column("resource_id"), sa.column("created_by"))


async def options(db):
    items = []
    for kind, table in [("model", "fd_model_product"), ("agent", "fd_agent"),
                        ("skill", "fd_skill"), ("mcp_server", "fd_mcp_server")]:
        for key, name in await db.execute(sa.text(f"SELECT id,name FROM {table} WHERE tenant_id=0 AND is_deleted=0 ORDER BY name")):
            items.append(dict(key=f"{kind}:{key}", name=name))
    for server, name in await db.execute(sa.text(
            "SELECT DISTINCT server_id,name FROM fd_mcp_tool_version WHERE tenant_id=0 AND is_deleted=0")):
        items.append(dict(key=f"tool:{server}:{name}", name=name, parent=f"mcp_server:{server}"))
    systems = set()
    for system, name, title in await db.execute(sa.text(
            "SELECT business_system,name,definition->>'$.title' FROM fd_mcp_builtin_tool_config ORDER BY sort_order")):
        systems.add(system)
        items.append(dict(key=f"tool:{system}:{name}", name=title or name, parent=f"mcp_server:{system}"))
    return items + [dict(key=f"mcp_server:{s}", name=s+" MCP") for s in sorted(systems)]


async def save_links(db, role_id, keys, user_id):
    catalog = {item["key"]: item.get("parent") for item in await options(db)}
    selected = set(keys)
    if selected - catalog.keys() or any(catalog[k] and catalog[k] not in selected for k in selected):
        raise AppError(422, "invalid_ai_resource", "资源不存在或缺少所属 MCP 服务")
    previous = set((await db.execute(sa.select(links.c.resource_type, links.c.resource_id)
        .where(links.c.role_id == role_id))).all())
    desired = {tuple(key.split(":", 1)) for key in selected}
    if previous - desired:
        await db.execute(links.delete().where(links.c.role_id == role_id,
            sa.tuple_(links.c.resource_type, links.c.resource_id).in_(previous - desired)))
    if desired - previous:
        await db.execute(links.insert(), [dict(role_id=role_id, resource_type=kind,
            resource_id=key, created_by=user_id) for kind, key in sorted(desired - previous)])

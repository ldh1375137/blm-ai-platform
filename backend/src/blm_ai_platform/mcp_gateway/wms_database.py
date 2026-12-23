"""从本机WMS开发配置读取测试库，按绑定业务身份执行固定只读查询"""

from contextlib import asynccontextmanager
import hashlib
from pathlib import Path
from urllib.parse import urlsplit

import asyncmy
from pydantic import SecretStr

from blm_ai_platform.shared.errors import AppError
from blm_ai_platform.shared.settings import MySQLSettings


def source_settings(settings):
    """只在本地和测试环境按配置文件读取连接，不复制或返回业务凭据"""
    if settings.environment == "production" or not settings.wms_test_properties_file:
        raise AppError(503, "wms_source_unconfigured", "尚未配置WMS测试库目录来源")
    try:
        path = Path(settings.wms_test_properties_file)
        if path.name != "application-dev.properties":
            raise ValueError
        properties = {}
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            if line.strip() and not line.lstrip().startswith(("#", "!")) and "=" in line:
                key, value = line.split("=", 1)
                properties[key.strip()] = value.strip()
        prefix = "spring.datasource.dynamic.datasource.master."
        values = [properties[prefix + key] for key in ("url", "username", "password")]
        if any("${" in value for value in values) or not values[0].startswith("jdbc:mysql://"):
            raise ValueError
        url = urlsplit(values[0].removeprefix("jdbc:"))
        if not url.hostname or url.path != "/blm_wms" or url.username or url.password:
            raise ValueError
        connection = MySQLSettings(host=url.hostname, port=url.port or 3306, database="blm_wms",
            username=values[1], password=SecretStr(values[2]), connect_timeout_seconds=8)
    except (OSError, KeyError, ValueError):
        raise AppError(503, "wms_source_invalid", "WMS测试库配置缺失或格式不受支持，请核对本机配置") from None
    digest = hashlib.sha256(f"{connection.host}:{connection.port}/{connection.database}".encode()).hexdigest()
    return connection, digest


@asynccontextmanager
async def readonly_connection(settings, source_digest=None):
    """业务库每次访问均使用限时只读事务，业务库不保存中台绑定"""
    config, digest = source_settings(settings)
    if source_digest is not None and source_digest != digest:
        raise AppError(409, "business_source_changed", "业务库来源已变化，请重新读取数据权限")
    connection = None
    try:
        connection = await asyncmy.connect(host=config.host, port=config.port, db=config.database,
            user=config.username, password=config.password.get_secret_value(), charset="utf8mb4",
            connect_timeout=8, read_timeout=12, autocommit=False)
        async with connection.cursor(asyncmy.cursors.DictCursor) as cursor:
            await cursor.execute("SET SESSION MAX_EXECUTION_TIME=10000")
            await cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            await cursor.execute("START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY")
            yield cursor
    except (asyncmy.errors.MySQLError, OSError, TimeoutError):
        raise AppError(503, "wms_database_unavailable", "WMS测试库暂不可用，请检查连接或查询配置") from None
    finally:
        if connection is not None:
            connection.close()


def resource_columns(kind):
    """表和列只从固定白名单选择，不接受外部SQL"""
    return ("md_owner", "owner_id", "owner_no", "owner_name") if kind == "owner" else (
        "md_warehouse", "warehouse_id", "warehouse_code", "warehouse_name")


def prefix_value(query):
    return query.replace("=", "==").replace("%", "=%").replace("_", "=_") + "%"


async def account_page(settings, page, query):
    """仅供管理员核对绑定候选身份，不返回密码、联系方式或完整用户记录"""
    where = "is_deleted=0 AND status=0 AND tenant_id=%s"
    parameters = []
    if query:
        where += " AND (user_name LIKE %s ESCAPE '=' OR nick_name LIKE %s ESCAPE '=')"
        parameters.extend([prefix_value(query), prefix_value(query)])
    async with readonly_connection(settings) as cursor:
        await cursor.execute("SELECT tenant_id FROM sys_systems_info WHERE sys_code='AMS' AND status=1 AND is_deleted=0")
        systems = await cursor.fetchall()
        if len(systems) != 1:
            raise AppError(403, "business_policy_unavailable", "AMS业务账号来源配置无效")
        parameters.insert(0, systems[0]["tenant_id"])
        await cursor.execute(f"SELECT COUNT(*) AS total FROM sys_user WHERE {where}", parameters)
        total = (await cursor.fetchone())["total"]
        await cursor.execute("SELECT id,tenant_id,user_name,nick_name,status FROM sys_user "
            f"WHERE {where} ORDER BY tenant_id,id LIMIT %s OFFSET %s", [*parameters, 20, (page - 1) * 20])
        rows = await cursor.fetchall()
    return dict(items=[dict(id=str(row["id"]), username=row["user_name"],
        display_name=row["nick_name"], status=int(row["status"])) for row in rows],
        total=total, page=page, page_size=20)


async def resolve_user_scope(cursor, binding):
    """统一使用AMS账号和数据权限，业务租户条件仅作为内部查询边界"""
    user_id = int(binding["id"])
    await cursor.execute("SELECT id,tenant_id,is_data_permission FROM sys_systems_info "
        "WHERE sys_code='AMS' AND status=1 AND is_deleted=0")
    systems = await cursor.fetchall()
    if len(systems) != 1 or int(systems[0]["is_data_permission"]) != 1:
        raise AppError(403, "business_policy_unavailable", "业务系统未启用数据权限或配置不唯一，拒绝读取业务数据")
    tenant_id = systems[0]["tenant_id"]
    await cursor.execute("SELECT id,user_name,nick_name,status FROM sys_user "
        "WHERE id=%s AND tenant_id=%s AND is_deleted=0", [user_id, tenant_id])
    user = await cursor.fetchone()
    if not user or int(user["status"]) != 0:
        raise AppError(403, "business_user_inactive", "绑定业务账号已停用、删除或不存在，请管理员重新核对")
    # SysRole带租户拦截，显式限定用户租户；停用角色不作为中台放行依据
    await cursor.execute("SELECT DISTINCT sr.id,sr.role_key,sr.role_type FROM sys_role sr "
        "JOIN sys_user_role sur ON sur.role_id=sr.id AND sur.is_deleted=0 "
        "WHERE sur.user_id=%s AND sr.tenant_id=%s AND sr.is_deleted=0 AND sr.status=0", [user_id, tenant_id])
    direct_roles = list(await cursor.fetchall())
    await cursor.execute("SELECT DISTINCT sr.id,sr.role_key,sr.role_type,srp.role_type AS post_role_type "
        "FROM sys_user_post sup JOIN sys_role_post srp ON srp.post_id=sup.post_id AND srp.is_deleted=0 "
        "JOIN sys_role sr ON sr.id=srp.role_id AND sr.is_deleted=0 AND sr.status=0 "
        "WHERE sup.user_id=%s AND sup.is_deleted=0 AND sr.tenant_id=%s", [user_id, tenant_id])
    post_roles = list(await cursor.fetchall())
    # WMS登录的岗位管理角色还要求有有效菜单关联，数据角色不依赖菜单
    post_ids = [row["id"] for row in post_roles]
    menu_roles = set()
    if post_ids:
        await cursor.execute("SELECT DISTINCT role_id FROM sys_role_menu WHERE is_deleted=0 AND role_id IN ("
            + ",".join("%s" for _ in post_ids) + ")", post_ids)
        menu_roles = {row["role_id"] for row in await cursor.fetchall()}
    role_keys = {key.strip() for row in direct_roles + [r for r in post_roles if r["id"] in menu_roles]
        for key in row["role_key"].split(",")}
    business_admin = bool(role_keys & {"admin", "superadmin"})
    data_role_ids = {row["id"] for row in direct_roles if row["role_type"] == 1}
    data_role_ids.update(row["id"] for row in post_roles if row["post_role_type"] == 1)
    system_role_ids = []
    if data_role_ids:
        await cursor.execute("SELECT DISTINCT srs.role_id FROM sys_role_system srs "
            "WHERE srs.is_deleted=0 AND srs.sys_id=%s AND srs.role_id IN ("
            + ",".join("%s" for _ in data_role_ids) + ")", [systems[0]["id"], *sorted(data_role_ids)])
        system_role_ids = [row["role_id"] for row in await cursor.fetchall()]
    await cursor.execute("SELECT id,resource_code,resource_status FROM sys_data_resource WHERE is_deleted=0 "
        "AND resource_code IN ('owner_id','warehouse_id')")
    definitions = list(await cursor.fetchall())
    if any(sum(row["resource_code"] == code for row in definitions) != 1 for code in ("owner_id", "warehouse_id")):
        raise AppError(403, "business_policy_unavailable", "货主或仓库权限配置缺失或不唯一，拒绝读取业务数据")
    if any(int(row["resource_status"]) not in {0, 1} for row in definitions):
        raise AppError(403, "business_policy_invalid", "业务资源权限状态异常，拒绝读取业务数据")
    granted = {"owner_id": set(), "warehouse_id": set()}
    await cursor.execute("SELECT owner_id FROM sys_user_owner WHERE user_id=%s AND is_deleted=0 "
        "AND owner_id>0 AND owner_id<10000000", [user_id])
    granted["owner_id"].update(row["owner_id"] for row in await cursor.fetchall())
    await cursor.execute("SELECT suw.warehouse_id FROM sys_user_warehouse suw JOIN md_warehouse mw "
        "ON mw.warehouse_id=suw.warehouse_id AND mw.is_deleted=0 AND mw.opt_status=0 "
        "WHERE suw.user_id=%s AND suw.is_deleted=0 AND mw.tenant_id=%s", [user_id, tenant_id])
    granted["warehouse_id"].update(row["warehouse_id"] for row in await cursor.fetchall())
    if system_role_ids:
        role_slots = ",".join("%s" for _ in system_role_ids)
        await cursor.execute("SELECT DISTINCT data_resource_id FROM sys_role_data_resource WHERE is_deleted=0 "
            f"AND role_id IN ({role_slots})", system_role_ids)
        resource_ids = {row["data_resource_id"] for row in await cursor.fetchall()}
        enabled = {row["id"]: row["resource_code"] for row in definitions
            if int(row["resource_status"]) == 0 and row["id"] in resource_ids}
        if enabled:
            await cursor.execute("SELECT data_resource_id,data_permission_code FROM sys_role_data_permission "
                f"WHERE is_deleted=0 AND role_id IN ({role_slots}) AND data_resource_id IN ("
                + ",".join("%s" for _ in enabled) + ")", [*system_role_ids, *enabled])
            for row in await cursor.fetchall():
                value = row["data_permission_code"]
                if not value.isascii() or not value.isdigit() or not 0 < int(value) < 2**63:
                    raise AppError(403, "business_policy_invalid", "业务资源授权编码异常，拒绝读取业务数据")
                granted[enabled[row["data_resource_id"]]].add(int(value))
    # 过滤失效、跨租户资源，使预览和真正查询使用相同的业务租户边界
    for kind, resource_code in (("owner", "owner_id"), ("warehouse", "warehouse_id")):
        table, identifier, _, _ = resource_columns(kind)
        if granted[resource_code]:
            ids = sorted(granted[resource_code])
            await cursor.execute(f"SELECT {identifier} AS id FROM {table} WHERE tenant_id=%s AND is_deleted=0 "
                f"AND {identifier} IN (" + ",".join("%s" for _ in ids) + ")", [tenant_id, *ids])
            granted[resource_code] = {row["id"] for row in await cursor.fetchall()}
    unrestricted = {row["resource_code"]: business_admin or int(row["resource_status"]) != 0 for row in definitions}
    return dict(binding=dict(id=str(user_id)), business_tenant_id=tenant_id,
        business_user=dict(id=str(user_id),
            username=user["user_name"], display_name=user["nick_name"]),
        business_admin=business_admin, all_resources=all(unrestricted.values()),
        owners_all=unrestricted["owner_id"], warehouses_all=unrestricted["warehouse_id"],
        owners=[dict(tenant_id=str(tenant_id), id=str(value)) for value in sorted(granted["owner_id"])],
        warehouses=[dict(tenant_id=str(tenant_id), id=str(value)) for value in sorted(granted["warehouse_id"])])


async def account_summaries(settings, account_ids, source_digest):
    """批量读取用户列表绑定的AMS账号，保留失效状态供管理员处理"""
    if not account_ids:
        return {}
    async with readonly_connection(settings, source_digest) as cursor:
        await cursor.execute("SELECT id,user_name,nick_name,status,is_deleted FROM sys_user WHERE id IN ("
            + ",".join("%s" for _ in account_ids) + ") AND tenant_id IN (SELECT tenant_id FROM sys_systems_info "
            "WHERE sys_code='AMS' AND status=1 AND is_deleted=0)", sorted(account_ids))
        rows = await cursor.fetchall()
    return {str(row["id"]): dict(id=str(row["id"]), username=row["user_name"], display_name=row["nick_name"],
        status=int(row["status"]), active=int(row["status"]) == 0 and not row["is_deleted"]) for row in rows}


async def user_scope(settings, binding, source_digest):
    async with readonly_connection(settings, source_digest) as cursor:
        return await resolve_user_scope(cursor, binding)


async def resource_page(settings, kind, page, query, scope):
    """同一只读快照内复核业务账号权限并查询，超管不绕过绑定及业务租户限制"""
    table, identifier, code, name = resource_columns(kind)
    if not scope["binding"] or scope["source_changed"]:
        raise AppError(403, "business_binding_required", "请先绑定当前业务库的有效业务用户，超管也必须绑定")
    async with readonly_connection(settings, scope.get("source_digest")) as cursor:
        current = await resolve_user_scope(cursor, scope["binding"])
        conditions = ["is_deleted=0", "tenant_id=%s"]
        parameters = [current["business_tenant_id"]]
        if not current["owners_all" if kind == "owner" else "warehouses_all"]:
            resources = current["owners" if kind == "owner" else "warehouses"]
            if not resources:
                return dict(items=[], total=0, page=page, page_size=20)
            conditions.append(f"{identifier} IN (" + ",".join("%s" for _ in resources) + ")")
            parameters.extend(item["id"] for item in resources)
        if query:
            conditions.append(f"({code} LIKE %s ESCAPE '=' OR {name} LIKE %s ESCAPE '=')")
            parameters.extend([prefix_value(query), prefix_value(query)])
        where = " AND ".join(conditions)
        await cursor.execute(f"SELECT COUNT(*) AS total FROM {table} WHERE {where}", parameters)
        total = (await cursor.fetchone())["total"]
        await cursor.execute(f"SELECT tenant_id,{identifier} AS id,{code} AS code,{name} AS name,opt_status AS status "
            f"FROM {table} WHERE {where} ORDER BY tenant_id,{identifier} LIMIT %s OFFSET %s",
            [*parameters, 20, (page - 1) * 20])
        rows = await cursor.fetchall()
    return dict(items=[dict(tenant_id=str(row["tenant_id"]), id=str(row["id"]), code=row["code"],
        name=row["name"], status=row["status"]) for row in rows], total=total, page=page, page_size=20)



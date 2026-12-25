"""冻结V3.1权限表及旧授权迁移，不访问业务系统"""

import sqlalchemy as sa
from alembic import op
from datetime import datetime
import secrets
import json as json_module
from sqlalchemy.dialects.mysql import DATETIME
def audit_columns() -> list[sa.Column]:
    """公司共享配置按租户隔离，不按业务owner隔离"""
    return [
        sa.Column("tenant_id", sa.BigInteger, nullable=False, server_default="0", comment="租户ID"),
        sa.Column("create_user_id", sa.BigInteger, nullable=False, server_default="0", comment="创建人ID"),
        sa.Column("create_date", sa.DateTime, nullable=False, server_default=sa.text("CURRENT_TIMESTAMP"), comment="创建时间UTC"),
        sa.Column("create_user_name", sa.String(64), nullable=False, server_default="", comment="创建人"),
        sa.Column("modify_user_id", sa.BigInteger, nullable=False, server_default="0", comment="修改人ID"),
        sa.Column("modify_date", sa.DateTime, nullable=False, server_default=sa.text("CURRENT_TIMESTAMP"), comment="修改时间UTC"),
        sa.Column("modify_user_name", sa.String(64), nullable=False, server_default="", comment="修改人"),
        sa.Column("delete_user_id", sa.BigInteger, nullable=False, server_default="0", comment="删除人ID"),
        sa.Column("delete_date", sa.DateTime, nullable=False, server_default=sa.text("'1970-01-01 00:00:00'"), comment="删除时间UTC"),
        sa.Column("delete_user_name", sa.String(64), nullable=False, server_default="", comment="删除人"),
        sa.Column("is_deleted", sa.Integer, nullable=False, server_default="0", comment="是否删除：0=否/1=是"),
        sa.Column("lock_version", sa.BigInteger, nullable=False, server_default="0", comment="版本号"),
        sa.Column("modify_time_stamp", DATETIME(fsp=6), nullable=False,
                  server_default=sa.text("CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6)"), comment="更新时间UTC"),
    ]


metadata = sa.MetaData()


def col(name, kind, comment, default="0"):
    return sa.Column(name, kind, nullable=False, server_default=default, comment=comment)


def table(name, comment, *columns):
    return sa.Table(name, metadata, col("id", sa.BigInteger, "记录ID"), *columns,
        *audit_columns(), sa.PrimaryKeyConstraint("id"), comment=comment)


def text(name, comment):
    return col(name, sa.String(300), comment, "")


def json(name, comment):
    return sa.Column(name, sa.JSON, nullable=True, comment=comment)


def until():
    return col("valid_until", sa.DateTime, "有效期UTC", sa.text("'1970-01-01 00:00:00'"))


user_permission = table("fd_user_permission", "个人权限表", col("user_id", sa.BigInteger, "用户ID"),
    text("permission", "权限码"), until(), col("status", sa.Integer, "状态：0=撤销/1=有效"),
    col("approval_id", sa.BigInteger, "审批ID"), col("delegation_id", sa.BigInteger, "委派ID"), text("reason", "原因"))
resource = table("fd_permission_resource", "权限资源表", text("resource_type", "资源类型"),
    col("resource_id", sa.BigInteger, "对象ID"), col("environment", sa.Integer, "环境：1=本地/2=测试/3=生产"),
    text("name", "资源名称"), col("status", sa.Integer, "状态：0=停用/1=启用"),
    col("responsible_user_id", sa.BigInteger, "负责人ID"), json("configuration", "非敏感配置"))
resource_access = table("fd_resource_access", "资源访问表", col("subject_type", sa.Integer, "主体：1=用户/2=角色"),
    col("subject_id", sa.BigInteger, "主体ID"), text("resource_type", "资源类型"),
    col("resource_id", sa.BigInteger, "对象ID"), col("environment", sa.Integer, "环境：1=本地/2=测试/3=生产"),
    text("action", "动作"), until(), col("status", sa.Integer, "状态：0=撤销/1=有效"),
    col("approval_id", sa.BigInteger, "审批ID"), col("delegation_id", sa.BigInteger, "委派ID"), text("reason", "授权原因"))
delegation = table("fd_admin_delegation", "管理员委派表", col("admin_user_id", sa.BigInteger, "管理员ID"),
    json("departments", "管理部门ID"), json("roles", "可分配角色ID"), json("permissions", "可授予权限码"),
    json("resources", "可授予对象动作"), json("subjects", "可授权用户ID"), until(),
    col("status", sa.Integer, "状态：0=撤销/1=有效"), text("reason", "委派原因"))
approval = table("od_access_approval", "权限申请表", text("kind", "申请类型"),
    col("requested_by", sa.BigInteger, "申请人ID"), col("target_user_id", sa.BigInteger, "目标用户ID"),
    json("payload", "授权参数"), text("reason", "申请原因"), text("decision_note", "审批意见"),
    col("status", sa.Integer, "状态：1=待审/2=批准/3=驳回/4=撤回/5=已消费"),
    col("decided_by", sa.BigInteger, "审批人ID"), until(), text("request_key", "幂等键"),
    text("run_id", "运行ID"), text("node_id", "节点ID"), text("definition_version", "定义版本"),
    text("arguments_digest", "参数摘要"), text("tool_name", "工具名称"))
permission_log = table("sys_permission_log", "权限修改日志表", text("action", "动作"),
    col("target_id", sa.BigInteger, "对象ID"), json("details", "变更摘要"), text("request_id", "请求ID"))
access_group = table("fd_access_group", "访问组表", text("name", "访问组名称"),
    json("resources", "明确资源列表"), col("status", sa.Integer, "状态：0=停用/1=启用"))
client_application = table("fd_client_application", "接入应用表", text("code", "应用编码"), text("name", "应用名称"),
    col("responsible_user_id", sa.BigInteger, "负责人ID"), col("department_id", sa.BigInteger, "部门ID"),
    col("status", sa.Integer, "状态：0=停用/1=启用"))
key_budget = table("fn_key_budget", "密钥预算表", col("key_id", sa.BigInteger, "密钥ID"),
    col("currency", sa.Integer, "币种：1=CNY/2=USD"), col("monthly_limit", sa.Numeric(24, 6), "月度额度", "0.000000"),
    col("rpm", sa.Integer, "每分钟请求数"), col("tpm", sa.BigInteger, "每分钟Token数"),
    col("max_concurrency", sa.Integer, "最大并发数"), col("status", sa.Integer, "状态：0=停用/1=启用"))
connector = table("fd_connector", "业务连接表", text("name", "名称"), text("system", "业务系统"),
    col("environment", sa.Integer, "环境：1=本地/2=测试/3=生产"), text("credential_ref", "受控凭据引用"),
    col("auth_mode", sa.Integer, "身份模式：1=用户授权/2=系统凭据"), col("status", sa.Integer, "状态：0=停用/1=启用"))
log_scope = table("fd_log_access_scope", "日志访问范围表", col("subject_type", sa.Integer, "主体：1=用户/2=角色"),
    col("subject_id", sa.BigInteger, "主体ID"), text("data_kind", "数据类型"), json("departments", "部门ID范围"),
    json("users", "记录所属用户ID"), until(), col("status", sa.Integer, "状态：0=撤销/1=有效"))
for t,fields in [(user_permission,["tenant_id","user_id","permission"]),
    (resource,["tenant_id","resource_type","resource_id","environment"]),
    (resource_access,["tenant_id","subject_type","subject_id","resource_type","resource_id","environment","action"]),
    (approval,["tenant_id","requested_by","request_key"]), (key_budget,["tenant_id","key_id"]),
    (client_application,["tenant_id","code"])]:
    sa.Index("uq_"+t.name, *(t.c[f] for f in fields), unique=True,
        mysql_length={f:192 if f == "permission" else 64 for f in fields if isinstance(t.c[f].type, sa.String)})


revision = "20261225_0025"
down_revision = "20261224_0024"
branch_labels = None
depends_on = None


def upgrade():
    db=op.get_bind()
    metadata.create_all(db)
    op.add_column("sys_user", col("user_type",sa.Integer,"用户类型：1=自然人/2=系统账号","1"))
    op.add_column("sys_user", col("responsible_user_id",sa.BigInteger,"负责人ID"))
    op.add_column("sys_user_role",col("valid_until",sa.DateTime,"角色授权有效期UTC",sa.text("'2999-01-01 00:00:00'")))
    op.add_column("sys_user_role",col("delegation_id",sa.BigInteger,"委派ID"))
    for c in [col("app_id",sa.BigInteger,"应用ID"),col("key_type",sa.Integer,"用途：1=模型/2=AI运行","1"),
        json("allowed_models","允许模型编码"),json("allowed_resources","允许非模型资源"),col("access_group_id",sa.BigInteger,"访问组ID")]:
        op.add_column("fd_virtual_key",c)
    for c in [col("app_id",sa.BigInteger,"应用ID"),col("initiator_user_id",sa.BigInteger,"发起人ID"),col("execution_user_id",sa.BigInteger,"执行主体ID")]:
        op.add_column("fn_model_usage_attempt",c)
    op.alter_column("fn_model_subject_budget","scope",existing_type=sa.Integer(),comment="预算层级：2=部门/3=员工/5=应用")
    op.alter_column("fn_model_quota_bucket","scope",existing_type=sa.Integer(),comment="层级：1=公司/2=部门/3=员工/4=员工模型/5=应用/6=密钥")
    db.execute(sa.text("UPDATE fd_virtual_key SET secret_ciphertext=NULL"))
    db.execute(sa.text("UPDATE fn_model_usage_attempt SET initiator_user_id=user_id,execution_user_id=user_id"))
    expiry=datetime(2999,1,1)
    def ident():return secrets.randbelow(2**63-1)+1
    def values():return dict(create_user_name="permission-migration",modify_user_name="permission-migration")
    def rp(rid,code):
        exists=db.execute(sa.text("SELECT id FROM sys_role_permission WHERE tenant_id=0 AND role_id=:r AND permission=:p"),dict(r=rid,p=code)).scalar()
        if not exists:db.execute(sa.text("INSERT INTO sys_role_permission (id,role_id,permission,create_user_name,modify_user_name) VALUES (:i,:r,:p,'permission-migration','permission-migration')"),dict(i=ident(),r=rid,p=code))
    def up(uid,code):
        db.execute(user_permission.insert().values(id=ident(),user_id=uid,permission=code,valid_until=expiry,status=1,reason="legacy-exact-access",**values()))
    def scope(st,sid,rt,rid,action):
        exists=db.execute(sa.select(resource_access.c.id).where(resource_access.c.subject_type==st,resource_access.c.subject_id==sid,
            resource_access.c.resource_type==rt,resource_access.c.resource_id==rid,resource_access.c.environment==1,resource_access.c.action==action)).scalar()
        if not exists:db.execute(resource_access.insert().values(id=ident(),subject_type=st,subject_id=sid,resource_type=rt,resource_id=rid,
            environment=1,action=action,valid_until=expiry,status=1,reason="legacy-explicit-access",**values()))
    users=list(db.execute(sa.text("SELECT id,department_id FROM sys_user WHERE tenant_id=0 AND is_deleted=0" )).mappings())
    roots=list(db.execute(sa.text("SELECT DISTINCT user_id FROM sys_user_role WHERE role_id=4 AND tenant_id=0 AND is_deleted=0")).scalars())
    rp(4,"*")
    # 旧Skill关系仅保留为历史；新能力明确按模块授予原有使用角色
    for rid in db.execute(sa.text("SELECT DISTINCT role_id FROM fd_skill_role WHERE tenant_id=0 AND is_deleted=0")).scalars():rp(rid,"skill:read")
    builtin={"AMS":1,"WMS":2,"OMS":3}
    for system,cid in builtin.items():
        db.execute(connector.insert().values(id=cid,name=system+"个人业务连接",system=system,environment=1,auth_mode=1,status=1,**values()))
        db.execute(resource.insert().values(id=ident(),resource_type="connector",resource_id=cid,environment=1,name=system+"个人业务连接",status=1,**values()))
    # 当前每个可登录用户均可发现业务工具，迁移为明确工具权限，不使用未来工具通配
    names = ['list_warehouses', 'list_owners', 'outbound_progress', 'oms_query_products', 'wms_inbound_progress', 'wms_query_stock', 'wms_query_stock_movements', 'wms_query_exceptions', 'wms_query_work_orders', 'oms_inbound_progress', 'oms_outbound_progress', 'oms_query_stock']
    for user in users:
        for name in names:up(user["id"],"tool:"+name+":call")
        up(user["id"],"connector:read");up(user["id"],"credential:use");up(user["id"],"key:manage")
    for uid in db.execute(sa.text("SELECT id FROM sys_user_business_binding WHERE tenant_id=0 AND is_deleted=0 AND business_user_id>0")).scalars():
        for cid in builtin.values():
            scope(1,uid,"connector",cid,"view_metadata");scope(1,uid,"connector",cid,"use_credential")
    for server in db.execute(sa.text("SELECT id,name FROM fd_mcp_server WHERE tenant_id=0 AND is_deleted=0")).mappings():
        db.execute(resource.insert().values(id=ident(),resource_type="mcp_server",resource_id=server["id"],environment=1,name=server["name"],status=1,**values()))
    for tool in db.execute(sa.text("SELECT name,server_id,acl FROM fd_mcp_tool_version WHERE tenant_id=0 AND is_deleted=0")).mappings():
        acl=json_module.loads(tool["acl"]) if isinstance(tool["acl"],str) else tool["acl"] or {}
        for rid in acl.get("roles",[]):rp(int(rid),"tool:"+tool["name"]+":call");rp(int(rid),"credential:use");scope(2,int(rid),"mcp_server",tool["server_id"],"use_credential")
        ids=set(map(int,acl.get("users",[])))|{u["id"] for u in users if str(u["department_id"]) in acl.get("departments",[])}
        for uid in ids:
            if not db.execute(sa.select(user_permission.c.id).where(user_permission.c.user_id==uid,user_permission.c.permission=="tool:"+tool["name"]+":call")).scalar():up(uid,"tool:"+tool["name"]+":call")
            if not db.execute(sa.select(user_permission.c.id).where(user_permission.c.user_id==uid,user_permission.c.permission=="credential:use")).scalar():up(uid,"credential:use")
            scope(1,uid,"mcp_server",tool["server_id"],"use_credential")
    all_resources=[]
    for row in db.execute(sa.select(resource)).mappings():
        actions={"connector":["view_metadata","edit_connection","use_credential","create_credential","update_credential","delete_credential","manage_access"],
            "mcp_server":["view","edit","publish","use_credential","manage_access"]}[row["resource_type"]]
        all_resources.extend(dict(resource_type=row["resource_type"],resource_id=str(row["resource_id"]),environment=1,action=a) for a in actions)
        for uid in roots:
            for action in actions:
                if action!="use_credential":scope(1,uid,row["resource_type"],row["resource_id"],action)
    for uid in roots:
        db.execute(delegation.insert().values(id=ident(),admin_user_id=uid,departments=[],roles=["*"],permissions=["*"],resources=all_resources,
            subjects=["*"],valid_until=expiry,status=1,reason="existing-root-bootstrap",**values()))
        db.execute(log_scope.insert().values(id=ident(),subject_type=1,subject_id=uid,data_kind="metadata",departments=[],users=["*"],valid_until=expiry,status=1,**values()))
        db.execute(log_scope.insert().values(id=ident(),subject_type=1,subject_id=uid,data_kind="cost",departments=[],users=["*"],valid_until=expiry,status=1,**values()))
    for uid,dept in db.execute(sa.text("SELECT user_id,department_id FROM sys_user_managed_department WHERE tenant_id=0 AND is_deleted=0")):
        db.execute(log_scope.insert().values(id=ident(),subject_type=1,subject_id=uid,data_kind="cost",departments=[str(dept)],users=[],valid_until=expiry,status=1,**values()))
    rp(2,"cost:read")
    for key in db.execute(sa.text("SELECT id,user_id FROM fd_virtual_key WHERE tenant_id=0 AND is_deleted=0 AND status=1")).mappings():
        amount=db.execute(sa.text("SELECT monthly_limit FROM fn_model_subject_budget WHERE tenant_id=0 AND is_deleted=0 AND status=1 AND scope=3 AND subject_id=:u LIMIT 1"),dict(u=key["user_id"])).scalar()
        currency=db.execute(sa.text("SELECT currency FROM fn_model_budget_currency WHERE tenant_id=0 AND is_deleted=0 LIMIT 1")).scalar() or 1
        if key["user_id"] in roots:amount=db.execute(sa.text("SELECT monthly_limit FROM fn_model_company_budget WHERE tenant_id=0 AND is_deleted=0 AND currency=:c LIMIT 1"),dict(c=currency)).scalar()
        db.execute(key_budget.insert().values(id=ident(),key_id=key["id"],currency=currency,monthly_limit=amount or 0,rpm=60,tpm=200000,max_concurrency=4,status=1,**values()))
    db.execute(permission_log.insert().values(id=ident(),action="permission:migrate",details=dict(revision=revision,builtin_tools=names,
        skill_rule="module-permission",key_ciphertext="removed",root_content_access="not-granted"),**values()))
    for menu_id,title,path,permission,order in [(310,"权限中心","/permissions","",70),(311,"连接管理","/connections","connector:read",71),(312,"接入应用","/client-applications","app:read",72)]:
        db.execute(sa.text("INSERT INTO sys_menu (id,parent_id,name,path,icon,kind,sort_order,status,visible,create_user_name,modify_user_name) VALUES (:i,30,:n,:p,'shield',2,:s,1,1,'permission-migration','permission-migration')"),dict(i=menu_id,n=title,p=path,s=order))
        for rid in db.execute(sa.text("SELECT id FROM sys_role WHERE tenant_id=0 AND is_deleted=0")).scalars():
            db.execute(sa.text("INSERT INTO sys_role_menu (id,role_id,menu_id,create_user_name,modify_user_name) VALUES (:i,:r,:m,'permission-migration','permission-migration')"),dict(i=ident(),r=rid,m=menu_id))
    db.execute(sa.text("UPDATE sys_user SET session_version=session_version+1 WHERE tenant_id=0 AND is_deleted=0"))


def downgrade():
    raise RuntimeError("权限迁移包含授权、审批及Key策略变化，需使用备份和授权快照协调回退")

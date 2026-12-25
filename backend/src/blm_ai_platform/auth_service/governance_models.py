"""共享权限配置、限期授权和审批事实，由认证服务持有写权限"""

import sqlalchemy as sa
from blm_ai_platform.auth_service.models import audit_columns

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
    col("user_id", sa.BigInteger, "所属用户ID"), col("approval_id", sa.BigInteger, "审批来源ID"), until(),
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
for t,fields in [(user_permission,["tenant_id","user_id","permission","approval_id"]),
    (resource,["tenant_id","resource_type","resource_id","environment"]),
    (resource_access,["tenant_id","subject_type","subject_id","resource_type","resource_id","environment","action","approval_id"]),
    (approval,["tenant_id","requested_by","request_key"]), (key_budget,["tenant_id","key_id"]),
    (client_application,["tenant_id","code"])]:
    sa.Index("uq_"+t.name, *(t.c[f] for f in fields), unique=True,
        mysql_length={f:192 if f == "permission" else 64 for f in fields if isinstance(t.c[f].type, sa.String)})

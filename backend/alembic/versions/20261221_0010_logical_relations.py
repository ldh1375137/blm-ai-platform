"""移除物理外键，关联由业务校验及事务维护，保留原有索引和唯一约束"""

from alembic import op


revision = "20261221_0010"
down_revision = "20261221_0009"
branch_labels = None
depends_on = None


FOREIGN_KEYS = (
    ("local_credential", "fk_local_credential_user"),
    ("auth_user_role", "fk_auth_user_role_user"),
    ("auth_user_role", "fk_auth_user_role_role"),
    ("auth_managed_department", "fk_auth_managed_department_user"),
    ("auth_managed_department", "fk_auth_managed_department_dept"),
    ("fd_model_credential", "fk_fd_model_credential_provider"),
    ("fd_model_resource", "fk_fd_model_resource_provider"),
    ("fd_model_route", "fk_fd_model_route_product"),
    ("od_model_application", "fk_od_model_application_route"),
    ("od_model_approval_decision", "fk_od_model_approval_application"),
    ("fd_model_grant", "fk_fd_model_grant_application"),
    ("fn_model_grant_budget", "fk_fn_model_grant_budget_grant"),
    ("auth_feishu_identity", "fk_feishu_identity_user"),
    ("auth_feishu_department", "fk_feishu_department_local"),
)


def upgrade() -> None:
    for table, name in FOREIGN_KEYS:
        op.drop_constraint(name, table, type_="foreignkey")


def downgrade() -> None:
    raise RuntimeError("逻辑关联可能包含数据库外键不允许的数据，恢复外键需独立核对并授权")

"""按内置菜单用途更新默认图标，保留已自定义的图标。"""
from alembic import op
import sqlalchemy as sa

revision = "20261230_0045"
down_revision = "20261230_0044"

CHANGES = [
    (101, "dashboard", "home"),
    (105, "book", "chat"),
    (20, "boxes", "model"),
    (90, "book", "skill"),
    (100, "boxes", "agent"),
    (50, "chart", "cost"),
    (80, "plug", "integration"),
    (40, "users", "personal"),
    (209, "book", "skillLibrary"),
    (201, "boxes", "chip"),
    (208, "settings", "budget"),
    (102, "boxes", "layers"),
    (207, "key", "employeeKey"),
    (304, "menu", "tree"),
    (313, "boxes", "resources"),
    (307, "activity", "monitor"),
    (402, "shield", "profile"),
    (104, "activity", "usage"),
    (206, "activity", "teamUsage"),
    (601, "plug", "server"),
    (205, "book", "tools"),
    (602, "audit", "review"),
    (603, "clipboard", "calls"),
    (311, "shield", "link"),
    (312, "shield", "application"),
    (106, "book", "skillConfig"),
    (902, "audit", "log"),
    (107, "boxes", "agentConfig"),
    (1001, "activity", "tasks"),
    (1002, "clipboard", "release"),
]


def upgrade():
    op.get_bind().execute(sa.text(
        "UPDATE sys_menu SET icon=:icon, lock_version=lock_version+1 "
        "WHERE tenant_id=0 AND id=:id AND icon=:old AND is_deleted=0"),
        [dict(id=key, old=old, icon=icon) for key, old, icon in CHANGES])


def downgrade():
    raise RuntimeError("请通过前向迁移保留已配置的菜单图标")

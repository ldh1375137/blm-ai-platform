"""将内置 MCP 工具定义迁入中台数据库"""

import json
import re
from pathlib import Path
from urllib.parse import urlsplit

from alembic import context, op

revision = "20261230_0035"
down_revision = "20261230_0034"
branch_labels = None
depends_on = None


def upgrade():
    source = context.get_x_argument(as_dictionary=True).get("business_tools_file")
    path = Path(source) if source else Path(__file__).resolve().parents[2] / "config" / "business-tools.test.json"
    raw = path.read_bytes()
    if len(raw) > 131072:
        raise ValueError("内置 MCP 工具初始化文件超过大小限制")
    tools = json.loads(raw)
    if not isinstance(tools, list) or len(tools) > 64:
        raise ValueError("内置 MCP 工具初始化数量无效")
    names = [tool["name"] for tool in tools]
    if any(not isinstance(name, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,63}", name)
           for name in names) or len(set(names)) != len(names):
        raise ValueError("内置 MCP 工具初始化数量或编码无效")

    def sql_text(value):
        return f"CONVERT(X'{value.encode('utf-8').hex()}' USING utf8mb4)"

    rows = []
    for order, tool in enumerate(tools):
        definition = tool.copy()
        name = definition.pop("name")
        system = definition.pop("business_system", None) or urlsplit(definition["origin"]).hostname.split("-")[0].upper()
        if system not in {"AMS", "WMS", "OMS"}:
            raise ValueError("内置 MCP 工具业务系统无效")
        rows.append(f"({sql_text(name)}, {sql_text(system)}, {sql_text(json.dumps(definition))}, {order})")

    op.execute("""CREATE TABLE fd_mcp_builtin_tool_config (
        name VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL COMMENT '工具编码',
        business_system VARCHAR(3) NOT NULL COMMENT '业务系统',
        definition JSON NOT NULL COMMENT '工具契约',
        enabled INT NOT NULL DEFAULT 1 COMMENT '启用状态',
        sort_order INT NOT NULL DEFAULT 0 COMMENT '显示顺序',
        PRIMARY KEY (name),
        CONSTRAINT fk_mcp_builtin_tool_system FOREIGN KEY (business_system)
            REFERENCES fd_mcp_builtin_catalog (business_system)
    ) COMMENT='内置MCP工具配置表'""")
    if rows:
        op.execute("INSERT INTO fd_mcp_builtin_tool_config (name, business_system, definition, sort_order) VALUES "
            + ", ".join(rows))


def downgrade():
    op.drop_table("fd_mcp_builtin_tool_config")

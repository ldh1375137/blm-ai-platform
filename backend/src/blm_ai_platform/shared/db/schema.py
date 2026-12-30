"""中央运行库迁移版本与兼容范围。"""

CHAT_FEEDBACK_SCHEMA_REVISION = "20261229_0033"
MCP_BUILTIN_CATALOG_REVISION = "20261230_0034"
BUSINESS_TOOL_CONFIG_REVISION = "20261230_0035"
EXPECTED_SCHEMA_REVISION = BUSINESS_TOOL_CONFIG_REVISION


def schema_revision_supported(revision: str, *, agent_definitions_enabled: bool) -> bool:
    return revision in {EXPECTED_SCHEMA_REVISION, MCP_BUILTIN_CATALOG_REVISION, CHAT_FEEDBACK_SCHEMA_REVISION, "20261228_0032"} or (
        not agent_definitions_enabled and revision == "20261225_0028")

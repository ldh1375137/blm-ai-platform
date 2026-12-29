"""0033 增加 Chat 反馈，兼容尚未启用反馈的 0032。"""

CHAT_FEEDBACK_SCHEMA_REVISION = "20261229_0033"
EXPECTED_SCHEMA_REVISION = CHAT_FEEDBACK_SCHEMA_REVISION


def schema_revision_supported(revision: str, *, agent_definitions_enabled: bool) -> bool:
    return revision in {EXPECTED_SCHEMA_REVISION, "20261228_0032"} or (
        not agent_definitions_enabled and revision == "20261225_0028")

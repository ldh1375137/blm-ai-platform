"""Agent关闭时兼容上一个迁移版本，启用后必须达到当前目标版本"""

EXPECTED_SCHEMA_REVISION = "20261228_0029"


def schema_revision_supported(revision: str, *, agent_definitions_enabled: bool) -> bool:
    return revision == EXPECTED_SCHEMA_REVISION or (
        not agent_definitions_enabled and revision == "20261225_0028")

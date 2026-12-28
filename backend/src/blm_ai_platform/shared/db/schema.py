"""本版本Agent模型要求0032；未启用Agent时允许第一期0028。"""

EXPECTED_SCHEMA_REVISION = "20261228_0032"


def schema_revision_supported(revision: str, *, agent_definitions_enabled: bool) -> bool:
    return revision == EXPECTED_SCHEMA_REVISION or (
        not agent_definitions_enabled and revision == "20261225_0028")

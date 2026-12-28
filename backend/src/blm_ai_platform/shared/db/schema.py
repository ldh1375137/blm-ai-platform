"""M1允许0029；未启用Agent定义时兼容0028，M2调度层另核对0030。"""

EXPECTED_SCHEMA_REVISION = "20261228_0030"


def schema_revision_supported(revision: str, *, agent_definitions_enabled: bool) -> bool:
    return revision in {EXPECTED_SCHEMA_REVISION, "20261228_0029"} or (
        not agent_definitions_enabled and revision == "20261225_0028")

"""M1兼容0029起；M2调度要求0030起，检查点另核对0031。"""

EXPECTED_SCHEMA_REVISION = "20261228_0031"


def schema_revision_supported(revision: str, *, agent_definitions_enabled: bool) -> bool:
    return revision in {EXPECTED_SCHEMA_REVISION, "20261228_0030", "20261228_0029"} or (
        not agent_definitions_enabled and revision == "20261225_0028")

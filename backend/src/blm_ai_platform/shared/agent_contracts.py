"""内部执行委派只携带任务租约，不接受员工身份或业务地址"""

from pydantic import BaseModel, ConfigDict, Field


class AgentLeaseInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    run_id: int = Field(gt=0, lt=2**63)
    lease_owner: str = Field(pattern=r"^[A-Za-z0-9_-]{1,100}$")
    fence_token: int = Field(gt=0)


class AgentCycleInput(AgentLeaseInput):
    round: int = Field(ge=0, le=7)


class AgentToolInput(AgentLeaseInput):
    name: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_]{0,63}$")
    contract_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    arguments: dict

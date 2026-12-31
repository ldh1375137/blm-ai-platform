"""首版只接收服务端注册的只读模板，不接受代码、任意节点或执行身份。"""

import json
import re
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

ObjectId = Annotated[str, Field(pattern=r"^[1-9][0-9]{0,18}$")]
ToolName = Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9_]{0,63}$")]


class AgentSchema(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)


class AgentLimits(AgentSchema):
    max_model_calls: int = Field(default=8, ge=1, le=8)
    max_tool_calls: int = Field(default=20, ge=0, le=20)
    parallel_reads: int = Field(default=2, ge=1, le=2)
    parallel_writes: Literal[1] = 1
    max_tokens: int | None = Field(default=None, ge=1, le=1000000)
    max_cost: str | None = Field(default=None, pattern=r"^(0|[1-9][0-9]{0,17})(\.[0-9]{1,6})?$")
    currency: Literal[1, 2] = 1
    run_timeout_seconds: int | None = Field(default=None, ge=1, le=86400)
    node_timeout_seconds: int | None = Field(default=None, ge=1, le=3600)
    approval_ttl_seconds: int | None = Field(default=None, ge=1, le=86400)

    @model_validator(mode="after")
    def consistent(self):
        if self.max_cost is not None and Decimal(self.max_cost) <= 0:
            raise ValueError("金额上限必须大于零")
        if self.node_timeout_seconds and self.run_timeout_seconds and self.node_timeout_seconds > self.run_timeout_seconds:
            raise ValueError("节点时限不能超过任务总时限")
        return self


class AgentDraftLimits(AgentLimits):
    max_model_calls: int | None = Field(default=None, ge=1, le=8)
    max_tool_calls: int | None = Field(default=None, ge=0, le=20)
    parallel_reads: int | None = Field(default=None, ge=1, le=2)
    currency: Literal[1, 2] | None = None


Key = Annotated[str, Field(pattern=r"^n[1-9][0-9]{0,5}$")]
TOKEN = re.compile(r"\{\{(input|n[1-9][0-9]{0,5})((?:\.[\w-]+)*)\}\}")


class Node(AgentSchema):
    id: Key
    kind: Literal["model", "agent", "tool", "condition", "merge"]
    title: str = Field(min_length=1, max_length=60)
    x: int = Field(ge=0, le=3000)
    y: int = Field(ge=0, le=2000)
    target: str = Field(default="", max_length=64)
    mapping: str = Field(default="", max_length=4000)
    match: str = Field(default="", max_length=200)


class Edge(AgentSchema):
    source: Key
    target: Key
    branch: Literal["always", "yes", "no"] = "always"


def levels(nodes, edges):
    pending = {n["id"]: set() for n in nodes}
    for edge in edges:
        pending[edge["target"]].add(edge["source"])
    result = []
    while pending:
        ready = [key for key, deps in pending.items() if not deps]
        if not ready:
            raise ValueError("工作流不能包含循环连线")
        result.append(ready)
        for key in ready:
            del pending[key]
        for deps in pending.values():
            deps.difference_update(ready)
    return result


class Workflow(AgentSchema):
    nodes: list[Node] = Field(min_length=1, max_length=12)
    edges: list[Edge] = Field(default_factory=list, max_length=36)

    @model_validator(mode="after")
    def valid(self):
        by_id = {n.id: n for n in self.nodes}
        if len(by_id) != len(self.nodes):
            raise ValueError("节点编号必须唯一")
        links = set()
        for edge in self.edges:
            if edge.source not in by_id or edge.target not in by_id or (edge.source, edge.target) in links:
                raise ValueError("连线重复或节点不存在")
            if (by_id[edge.source].kind == "condition") != (edge.branch != "always"):
                raise ValueError("判断节点必须指定分支，其他节点只支持普通连线")
            links.add((edge.source, edge.target))
        layers = levels(**self.model_dump())
        if len(layers) > 8:
            raise ValueError("工作流最多 8 层")
        if len(set(by_id) - {s for s, _ in links}) != 1:
            raise ValueError("请将分支汇聚到唯一输出节点")
        for node in self.nodes:
            if not node.title.strip():
                raise ValueError("节点名称不能为空")
            if node.kind in {"model", "agent"} and not re.fullmatch(r"[1-9]\d{0,18}", node.target):
                raise ValueError("请选择模型或已发布成员")
            if node.kind in {"model", "agent"} and int(node.target) >= 2**63:
                raise ValueError("节点引用超出范围")
            if node.kind == "condition" and (not node.match.strip() or
                    {e.branch for e in self.edges if e.source == node.id} != {"yes", "no"}):
                raise ValueError("判断节点须填写关键词并连接命中和未命中两个出口")
            if node.kind == "tool":
                if not node.target or not isinstance(json.loads(node.mapping), dict):
                    raise ValueError("工具参数必须为 JSON 对象")
            if node.kind == "merge" and not any(t == node.id for _, t in links):
                raise ValueError("汇聚节点需要上游输入")
            if len(TOKEN.findall(node.mapping)) > 24 or "{{" in TOKEN.sub("", node.mapping):
                raise ValueError("映射格式错误或超过 24 个引用")
            for ref, _ in TOKEN.findall(node.mapping):
                if ref != "input" and (ref, node.id) not in links:
                    raise ValueError("映射只能使用任务输入和直接相连的上游节点")
        return self


class WorkflowDebug(AgentSchema):
    workflow: Workflow
    question: str = Field(min_length=1, max_length=8000)
    samples: dict[Key, Annotated[str, Field(max_length=8000)]] = Field(default_factory=dict, max_length=12)


class AgentNode(AgentSchema):
    agent_id: ObjectId
    goal: str = Field(min_length=1, max_length=500)
    when_contains: str = Field(default="", max_length=100)


class Coordination(AgentSchema):
    mode: Literal["single", "team", "flow", "graph"] = "single"
    workflow: Workflow | None = None
    specialty: str = Field(default="", max_length=300)
    delegatable: bool = False
    review: bool = False
    nodes: list[AgentNode] = Field(default_factory=list, max_length=5)

    @model_validator(mode="after")
    def validate_nodes(self):
        if self.mode == "graph":
            if not self.workflow or self.nodes or self.delegatable or self.review:
                raise ValueError("可视化工作流只接受画布配置")
            return self
        if self.workflow is not None:
            raise ValueError("只有可视化工作流可以携带画布")
        if self.mode == "single":
            if self.nodes or self.review or (self.delegatable and not self.specialty.strip()):
                raise ValueError("普通 Agent 开放协同时须填写擅长领域，不能配置子节点或复核")
        elif self.delegatable or not self.nodes:
            raise ValueError("编排必须有节点，且不能作为子 Agent")
        if len({node.agent_id for node in self.nodes}) != len(self.nodes):
            raise ValueError("不能重复引用同一 Agent")
        for index, node in enumerate(self.nodes):
            if int(node.agent_id) >= 2**63 or not node.goal.strip():
                raise ValueError("请填写有效的节点和职责")
            if node.when_contains and (self.mode != "flow" or not index or not node.when_contains.strip()):
                raise ValueError("只有工作流的后续节点可配置执行条件")
        return self


class AgentDraft(AgentSchema):
    coordination: Coordination = Field(default_factory=Coordination)
    template: Literal["readonly-tools-v1"] = "readonly-tools-v1"
    instructions: str = Field(default="", max_length=8000)
    model_product_id: str = Field(default="0", pattern=r"^(0|[1-9][0-9]{0,18})$")
    skill_version_ids: list[ObjectId] = Field(default_factory=list, max_length=20)
    tools: list[ToolName] = Field(default_factory=list, max_length=20)
    limits: AgentDraftLimits = Field(default_factory=AgentDraftLimits)

    @field_validator("limits", mode="before")
    @classmethod
    def accept_explicit_limits(cls, value):
        if isinstance(value, AgentLimits) and not isinstance(value, AgentDraftLimits):
            return value.model_dump()
        return value

    @model_validator(mode="after")
    def unique_references(self):
        if len(set(self.tools)) != len(self.tools) or len(set(self.skill_version_ids)) != len(self.skill_version_ids):
            raise ValueError("Skill版本和工具不能重复")
        if any(int(value) >= 2**63 for value in [self.model_product_id, *self.skill_version_ids]):
            raise ValueError("引用ID超出范围")
        return self


class AgentPreview(AgentSchema):
    id: str = Field(pattern=r"^(0|[1-9][0-9]{0,18})$")
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=2000)
    draft: AgentDraft


class AgentCreate(AgentSchema):
    code: str = Field(pattern=r"^[a-z][a-z0-9-]{0,99}$")
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=2000)
    draft: AgentDraft = Field(default_factory=AgentDraft)

    @model_validator(mode="after")
    def name_required(self):
        if not self.name.strip():
            raise ValueError("Agent名称不能为空")
        return self


class AgentEdit(AgentSchema):
    lock_version: int = Field(ge=0)
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=2000)
    draft: AgentDraft

    @model_validator(mode="after")
    def name_required(self):
        if not self.name.strip():
            raise ValueError("Agent名称不能为空")
        return self


class AgentDelete(AgentSchema):
    lock_version: int = Field(ge=0)


class AgentCandidate(AgentSchema):
    draft_lock_version: int = Field(ge=0)

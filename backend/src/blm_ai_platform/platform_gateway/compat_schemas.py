"""客户端兼容协议的显式子集；工具由客户端执行，不接收身份或发送地址覆盖"""

import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


def text_parts(value):
    if isinstance(value, str):
        return
    if not isinstance(value, list):
        raise ValueError("仅支持文本内容")
    for part in value:
        if not isinstance(part, dict) or part.get("type") not in ("input_text", "output_text"):
            raise ValueError("仅支持文本内容")
        if set(part) - {"type", "text", "annotations"} or not isinstance(part.get("text"), str):
            raise ValueError("文本内容格式不受支持")
        if part.get("annotations"):
            raise ValueError("暂不支持内容注解")


class CompatibleInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    model: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{0,63}$")
    stream: bool = False

    def reservation_messages(self, route):
        payload = self.provider_payload(route)
        payload.pop("model", None)
        return [{"role": "user", "content": json.dumps(payload, ensure_ascii=False)}]


class ResponsesInput(CompatibleInput):
    input: str | list[dict] = Field(default="")
    instructions: str = Field(default="", max_length=32000)
    max_output_tokens: int | None = Field(default=None, ge=1, le=8192)
    tools: list[dict] = Field(default_factory=list, max_length=64)
    tool_choice: str | dict = "auto"
    reasoning: dict | None = None
    text: dict | None = None
    store: Literal[False] = False
    parallel_tool_calls: Literal[True] = True
    include: list[str] = Field(default_factory=list, max_length=0)
    prompt_cache_key: str | None = Field(default=None, max_length=300)

    @model_validator(mode="before")
    @classmethod
    def strict_flags(cls, value):
        if isinstance(value, dict) and any(name in value and type(value[name]) is not bool
            for name in ("store", "parallel_tool_calls")):
            raise ValueError("store和parallel_tool_calls必须为布尔值")
        return value

    @property
    def max_tokens(self):
        return self.max_output_tokens

    def set_output_limit(self, limit):
        self.max_output_tokens = limit

    @model_validator(mode="after")
    def supported_contract(self):
        if type(self.store) is not bool or type(self.parallel_tool_calls) is not bool:
            raise ValueError("store和parallel_tool_calls必须为布尔值")
        if not self.input and not self.instructions:
            raise ValueError("input和instructions至少提供一项")
        if isinstance(self.input, list):
            if len(self.input) > 128:
                raise ValueError("最多128条上下文项")
            allowed = {
                "message": {"type", "id", "role", "content", "status"},
                "function_call": {"type", "id", "call_id", "name", "arguments", "status"},
                "function_call_output": {"type", "id", "call_id", "output", "status"},
                "custom_tool_call": {"type", "id", "call_id", "name", "input", "status"},
                "custom_tool_call_output": {"type", "id", "call_id", "output", "status"},
                "reasoning": {"type", "id", "content", "summary", "status"},
            }
            for item in self.input:
                kind = item.get("type", "message")
                if not isinstance(kind, str) or kind not in allowed or set(item) - allowed[kind]:
                    raise ValueError("不支持该上下文项或参数")
                if kind == "message":
                    if item.get("role") not in ("user", "assistant", "system", "developer"):
                        raise ValueError("无效消息角色")
                    text_parts(item.get("content"))
                elif kind == "reasoning":
                    if item.get("summary"):
                        raise ValueError("不支持推理摘要回传")
                    content = item.get("content", [])
                    if not isinstance(content, list):
                        raise ValueError("推理内容必须为列表")
                    for part in content:
                        if not isinstance(part, dict) or set(part) != {"type", "text"} or part.get("type") != "reasoning_text" or not isinstance(part.get("text"), str):
                            raise ValueError("不支持该推理内容")
                else:
                    if not isinstance(item.get("call_id"), str) or not item["call_id"]:
                        raise ValueError("工具项必须提供call_id")
                    if kind.endswith("_output"):
                        text_parts(item.get("output"))
                    elif not isinstance(item.get("name"), str) or not isinstance(
                        item.get("arguments" if kind == "function_call" else "input"), str
                    ):
                        raise ValueError("工具调用格式无效")
                    if kind == "custom_tool_call" and item.get("name") != "apply_patch":
                        raise ValueError("仅支持apply_patch自定义工具")
        for tool in self.tools:
            kind = tool.get("type")
            keys = {"type", "name", "description", "parameters", "strict"} if kind == "function" else {
                "type", "name", "description", "format"
            }
            if kind not in ("function", "custom") or set(tool) - keys or not isinstance(tool.get("name"), str):
                raise ValueError("仅支持客户端function和apply_patch工具")
            if kind == "custom" and tool["name"] != "apply_patch":
                raise ValueError("仅支持apply_patch自定义工具")
            if kind == "function" and (not isinstance(tool.get("parameters", {}), dict) or
                type(tool.get("strict", False)) is not bool):
                raise ValueError("函数parameters或strict格式无效")
        names = {tool["name"] for tool in self.tools}
        if isinstance(self.tool_choice, str):
            if self.tool_choice not in {"auto", "none", "required"}:
                raise ValueError("不支持该tool_choice")
        elif set(self.tool_choice) != {"type", "name"} or self.tool_choice.get("type") not in (
            "function", "custom"
        ) or not isinstance(self.tool_choice.get("name"), str) or self.tool_choice.get("name") not in names:
            raise ValueError("指定工具必须已声明")
        if self.reasoning is not None and (set(self.reasoning) - {"effort", "summary"} or
            self.reasoning.get("effort", "none") not in ("none", "low", "high", "max") or
            self.reasoning.get("summary", "none") not in (None, "none")):
            raise ValueError("不支持该推理参数或摘要")
        if self.text is not None and (set(self.text) != {"format"} or
            self.text["format"] != {"type": "text"}):
            raise ValueError("当前仅支持普通文本输出，不静默忽略verbosity或结构化参数")
        if len(self.model_dump_json().encode()) > 256000:
            raise ValueError("包含工具定义的输入不得超过256000字节")
        return self

    def provider_payload(self, route):
        value = self.model_dump(exclude_none=True, exclude={"include", "prompt_cache_key"})
        value["model"] = route["model_code"]
        prompt = route.get("system_prompt") or ""
        value["instructions"] = "\n\n".join(part for part in (prompt, self.instructions) if part)
        value["reasoning"] = self.reasoning or {"effort": "none"}
        return value


class CompatibleCompletionInput(CompatibleInput):
    messages: list[dict] = Field(min_length=1, max_length=128)
    max_tokens: int | None = Field(default=None, ge=1, le=8192)
    tools: list[dict] = Field(default_factory=list, max_length=64)
    tool_choice: str | dict = "auto"
    stream_options: dict | None = None
    temperature: float | None = Field(default=None, ge=0, le=2)
    top_p: float | None = Field(default=None, gt=0, le=1)
    n: Literal[1] = 1

    @model_validator(mode="before")
    @classmethod
    def strict_count(cls, value):
        if isinstance(value, dict) and "n" in value and type(value["n"]) is not int:
            raise ValueError("n必须为整数1")
        return value

    def set_output_limit(self, limit):
        self.max_tokens = limit

    @model_validator(mode="after")
    def supported_contract(self):
        for message in self.messages:
            if set(message) - {"role", "content", "tool_calls", "tool_call_id", "name"}:
                raise ValueError("不支持该消息参数")
            if message.get("role") not in ("system", "user", "assistant", "tool"):
                raise ValueError("不支持该消息角色")
            content = message.get("content")
            if content is not None and not isinstance(content, str):
                raise ValueError("仅支持文本消息")
            calls = message.get("tool_calls", [])
            if not isinstance(calls, list):
                raise ValueError("tool_calls必须为列表")
            if calls and message["role"] != "assistant":
                raise ValueError("仅assistant消息可含工具调用")
            if not content and not calls and message["role"] != "tool":
                raise ValueError("消息不能为空")
            if message["role"] == "tool" and (not isinstance(message.get("tool_call_id"), str) or
                                               not isinstance(content, str)):
                raise ValueError("工具结果必须提供tool_call_id和文本内容")
            for call in calls:
                if not isinstance(call, dict) or set(call) != {"id", "type", "function"} or call["type"] != "function" or not isinstance(call["id"], str):
                    raise ValueError("工具调用格式不受支持")
                if not isinstance(call["function"], dict) or set(call["function"]) != {"name", "arguments"} or not all(
                    isinstance(item, str) for item in call["function"].values()
                ):
                    raise ValueError("函数调用格式不受支持")
        functions = []
        for tool in self.tools:
            if set(tool) != {"type", "function"} or tool["type"] != "function" or not isinstance(tool["function"], dict):
                raise ValueError("仅支持function工具")
            functions.append({"type": "function", **tool["function"]})
        choice = self.tool_choice
        if isinstance(choice, dict):
            if set(choice) != {"type", "function"} or choice.get("type") != "function" or not isinstance(choice["function"], dict) or set(choice["function"]) != {"name"}:
                raise ValueError("指定工具格式无效")
            choice = {"type": "function", "name": choice["function"]["name"]}
        ResponsesInput(input="validate", tools=functions, tool_choice=choice, model=self.model)
        if type(self.n) is not int:
            raise ValueError("n必须为整数1")
        if self.stream_options is not None and (not self.stream or
            set(self.stream_options) != {"include_usage"} or type(self.stream_options["include_usage"]) is not bool):
            raise ValueError("stream_options仅支持流式include_usage布尔值")
        if len(self.model_dump_json().encode()) > 256000:
            raise ValueError("包含工具定义的输入不得超过256000字节")
        return self

    def provider_payload(self, route):
        value = self.model_dump(exclude_none=True)
        value["model"] = route["model_code"]
        prompt = route.get("system_prompt")
        value["messages"] = ([{"role": "system", "content": prompt}] if prompt else []) + self.messages
        if self.stream:
            value["stream_options"] = {"include_usage": True}
        if route["provider_code"] == "qwen":
            value["enable_thinking"] = False
        else:
            value["thinking"] = {"type": "disabled"}
        return value

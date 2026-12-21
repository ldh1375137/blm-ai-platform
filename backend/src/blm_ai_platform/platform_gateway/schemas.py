"""两家厂商共用的文本响应契约，只返回最终回答与实际用量"""

from typing import Literal

from pydantic import BaseModel, Field


class ProviderModel(BaseModel):
    """厂商模型发现结果，不等于已发布的员工逻辑模型"""

    id: str = Field(min_length=1, max_length=200)
    object: Literal["model"] = "model"
    owned_by: str = "deepseek"
    name: str | None = None
    context_window: int | None = Field(default=None, gt=0)
    max_output_tokens: int | None = Field(default=None, gt=0)


class ModelList(BaseModel):
    """校验厂商目录结构，忽略未接入的能力元数据"""

    object: Literal["list"]
    data: list[ProviderModel]


class TokenUsage(BaseModel):
    """只展示厂商返回的实际Token统计，不估算金额"""

    prompt_tokens: int = Field(ge=0, strict=True)
    completion_tokens: int = Field(ge=0, strict=True)
    total_tokens: int = Field(ge=0, strict=True)


class AssistantMessage(BaseModel):
    """仅接收最终回答，不向产品透传模型隐式思维过程"""

    role: Literal["assistant"]
    content: str | None


class ChatChoice(BaseModel):
    message: AssistantMessage
    finish_reason: str


class ProviderChatResponse(BaseModel):
    model: str
    choices: list[ChatChoice] = Field(min_length=1)
    usage: TokenUsage


class ChatResult(BaseModel):
    """管理员单轮调试结果，不保存会话正文"""

    model: str
    content: str
    finish_reason: str
    usage: TokenUsage

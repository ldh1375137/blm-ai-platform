"""按服务隔离读取运行配置和内部调用凭据"""

from typing import Literal

from pydantic import AnyHttpUrl, BaseModel, ConfigDict, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

type ServiceName = Literal["platform-gateway", "auth-service", "mcp-gateway", "maintenance-worker"]


class ServiceCredential(BaseModel):
    """限制一个调用方向的凭据和最大允许范围"""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    secret: SecretStr = Field(repr=False)
    scopes: frozenset[str]

    @field_validator("secret")
    @classmethod
    def validate_secret(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value().encode("utf-8")) < 32:
            raise ValueError("服务凭据必须至少包含 32 字节")
        return value


class InternalTarget(ServiceCredential):
    """配置固定的内部服务地址，不接受客户端提供的转发地址"""

    url: AnyHttpUrl

    @field_validator("url")
    @classmethod
    def validate_url(cls, value: AnyHttpUrl) -> AnyHttpUrl:
        if value.username or value.password or value.query or value.fragment or value.path not in (None, "/"):
            raise ValueError("内部地址只能包含协议、主机和端口")
        return value


class ServiceSettings(BaseSettings):
    """每个服务只读取自身前缀下的环境变量"""

    model_config = SettingsConfigDict(extra="forbid", hide_input_in_errors=True)

    service_name: ServiceName
    environment: Literal["local", "test", "production"] = "local"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    docs_enabled: bool = True
    internal_timeout_seconds: float = Field(default=3.0, gt=0, le=30)
    internal_token_ttl_seconds: int = Field(default=60, ge=1, le=300)
    trusted_callers: dict[ServiceName, ServiceCredential] = Field(default_factory=dict, repr=False)
    internal_targets: dict[ServiceName, InternalTarget] = Field(default_factory=dict, repr=False)


def load_settings(service_name: ServiceName) -> ServiceSettings:
    """固定服务身份，只允许环境变量覆盖本服务的运行参数"""
    prefix = f"BLM_{service_name.upper().replace('-', '_')}_"
    return ServiceSettings(service_name=service_name, _env_prefix=prefix)

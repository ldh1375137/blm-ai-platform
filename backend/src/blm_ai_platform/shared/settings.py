"""按服务隔离读取运行配置和内部调用凭据"""

from typing import Literal

from pydantic import AnyHttpUrl, BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

type ServiceName = Literal["platform-gateway", "auth-service", "mcp-gateway", "business-mcp", "maintenance-worker", "agent-worker"]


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


class MySQLSettings(BaseModel):
    """按字段注入连接信息，避免在连接串中拼接或回显密码"""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    host: str = "127.0.0.1"
    port: int = Field(default=3306, ge=1, le=65535)
    database: str = "blm_ai_platform"
    username: str = Field(min_length=1)
    password: SecretStr = Field(repr=False)
    pool_size: int = Field(default=5, ge=1, le=20)
    max_overflow: int = Field(default=5, ge=0, le=20)
    connect_timeout_seconds: float = Field(default=2, gt=0, le=10)
    server_public_key_file: str | None = None


class RedisSettings(BaseModel):
    """本地 Redis 协议兼容服务的独立连接池配置"""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    host: str = "127.0.0.1"
    port: int = Field(default=6379, ge=1, le=65535)
    database: int = Field(default=0, ge=0, le=15)
    username: str = "default"
    password: SecretStr = Field(repr=False)
    max_connections: int = Field(default=10, ge=1, le=50)


class MigrationSettings(BaseSettings):
    """迁移只读取专用账号，不回退使用服务账号或 root"""

    model_config = SettingsConfigDict(
        env_prefix="BLM_MIGRATION_", env_nested_delimiter="__", extra="forbid", hide_input_in_errors=True,
    )

    mysql: MySQLSettings = Field(repr=False)


class ServiceSettings(BaseSettings):
    """每个服务只读取自身前缀下的环境变量"""

    model_config = SettingsConfigDict(extra="forbid", hide_input_in_errors=True, env_nested_delimiter="__")

    service_name: ServiceName
    environment: Literal["local", "test", "production"] = "local"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    docs_enabled: bool = True
    agent_definitions_enabled: bool = False
    agent_sandbox_enabled: bool = False
    agent_runtime_enabled: bool = False
    rag_url: str = ""
    rag_token: SecretStr | None = Field(default=None, repr=False)
    agent_default_limits: dict[str, int | str] = Field(default_factory=dict)
    internal_timeout_seconds: float = Field(default=3.0, gt=0, le=30)
    internal_token_ttl_seconds: int = Field(default=60, ge=1, le=300)
    trusted_callers: dict[ServiceName, ServiceCredential] = Field(default_factory=dict, repr=False)
    internal_targets: dict[ServiceName, InternalTarget] = Field(default_factory=dict, repr=False)
    mysql: MySQLSettings | None = Field(default=None, repr=False)
    redis: RedisSettings | None = Field(default=None, repr=False)
    storage_required: bool = True
    storage_check_timeout_seconds: float = Field(default=3, gt=0, le=10)
    login_session_ttl_seconds: int = Field(default=28800, ge=300, le=86400)
    model_credentials_master_key: SecretStr | None = Field(default=None, repr=False)
    feishu_app_id: str = Field(default="", max_length=80)
    feishu_app_secret: SecretStr | None = Field(default=None, repr=False)
    feishu_tenant_key: str = Field(default="", max_length=80)
    feishu_redirect_uri: str = "http://192.168.2.235:5137/api/v1/auth/feishu/callback"
    feishu_bootstrap_admin_open_id: str = Field(default="", max_length=80)
    mcp_allowed_origins: list[str] = Field(default_factory=list)
    mcp_server_tokens: dict[str, SecretStr] = Field(default_factory=dict, repr=False)
    wms_test_properties_file: str = ""
    business_api_tools_file: str = ""
    business_api_allowed_origins: list[str] = Field(default_factory=lambda: [
        "https://ams-test.uparcel.cn", "https://wms-test.uparcel.cn", "https://oms-test.uparcel.cn"])
    business_password_master_key: SecretStr | None = Field(default=None, repr=False)
    business_token_master_key: SecretStr | None = Field(default=None, repr=False)

    @model_validator(mode="after")
    def validate_storage_requirement(self):
        if self.service_name == "business-mcp":
            if self.mysql or self.redis:
                raise ValueError("业务 MCP 不配置存储凭据")
            self.storage_required = False
        elif not self.storage_required and self.environment != "test":
            raise ValueError("只有隔离测试环境可以跳过存储就绪检查")
        return self


def load_settings(service_name: ServiceName) -> ServiceSettings:
    """固定服务身份，只允许环境变量覆盖本服务的运行参数"""
    prefix = f"BLM_{service_name.upper().replace('-', '_')}_"
    return ServiceSettings(service_name=service_name, _env_prefix=prefix)

"""本地账号接口的输入契约，供HTTP与离线初始化共同使用"""

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator


class LoginInput(BaseModel):
    """账号不区分大小写，密码按原值校验"""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    username: str = Field(min_length=3, max_length=64, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]*$")
    password: SecretStr = Field(min_length=1, max_length=128, repr=False)

    @field_validator("username")
    @classmethod
    def normalize_username(cls, value: str) -> str:
        return value.lower()


class CreateAccountInput(LoginInput):
    """管理员创建普通员工，不接受客户端传入管理员标识"""

    password: SecretStr = Field(min_length=12, max_length=128, repr=False)
    display_name: str = Field(min_length=1, max_length=100)

    @field_validator("display_name")
    @classmethod
    def validate_display_name(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("显示名称不能为空白")
        return value.strip()


class PasswordInput(BaseModel):
    """本人修改密码需要提供当前密码"""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    current_password: SecretStr = Field(min_length=1, max_length=128, repr=False)
    new_password: SecretStr = Field(min_length=12, max_length=128, repr=False)

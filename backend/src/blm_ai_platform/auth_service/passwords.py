"""使用现有 cryptography 依赖保存和校验本地密码"""

import secrets

from cryptography.exceptions import InvalidKey
from cryptography.hazmat.primitives.kdf.argon2 import Argon2id


def hash_password(password: str) -> str:
    """每次使用独立盐，返回包含算法参数的 PHC 密码摘要"""
    return Argon2id(
        salt=secrets.token_bytes(16), length=32, iterations=3, lanes=4, memory_cost=65536,
    ).derive_phc_encoded(password.encode("utf-8"))


def verify_password(password: str, password_hash: str) -> bool:
    """密码不匹配时返回 False，不向接口暴露摘要或底层异常"""
    try:
        Argon2id.verify_phc_encoded(password.encode("utf-8"), password_hash)
    except InvalidKey:
        return False
    return True

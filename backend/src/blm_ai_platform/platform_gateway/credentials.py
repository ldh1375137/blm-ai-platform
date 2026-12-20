"""使用已有cryptography认证加密实现，主密钥独立于数据库与仓库"""

from cryptography.fernet import Fernet, InvalidToken
from pydantic import SecretStr

from blm_ai_platform.shared.errors import AppError


def credential_cipher(master_key: SecretStr | None) -> Fernet:
    if master_key is None:
        raise AppError(503, "model_master_key_missing", "模型凭据解密主密钥未配置")
    try:
        return Fernet(master_key.get_secret_value().encode("ascii"))
    except (ValueError, UnicodeError):
        raise AppError(503, "model_master_key_invalid", "模型凭据主密钥格式无效") from None


def encrypt_credential(master_key: SecretStr | None, value: SecretStr) -> str:
    return credential_cipher(master_key).encrypt(value.get_secret_value().encode()).decode("ascii")


def decrypt_credential(master_key: SecretStr | None, ciphertext: str, version: int) -> SecretStr:
    if version != 1:
        raise AppError(503, "model_encryption_version", "模型凭据加密版本暂不支持")
    try:
        return SecretStr(credential_cipher(master_key).decrypt(ciphertext.encode()).decode())
    except (InvalidToken, UnicodeError, ValueError):
        raise AppError(503, "model_decryption_failed", "模型凭据无法解密，请核对本机主密钥") from None

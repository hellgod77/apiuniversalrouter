"""Authentication and secret-storage primitives for the v15 control plane."""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
from pathlib import Path
from typing import Optional, Tuple

from cryptography.fernet import Fernet, InvalidToken


PASSWORD_SCHEME = "scrypt-v1"
PASSWORD_N = 1 << 14
PASSWORD_R = 8
PASSWORD_P = 1
PASSWORD_LENGTH = 32
MIN_PASSWORD_LENGTH = 8


def _b64encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


def _b64decode(value: str) -> bytes:
    padding = "=" * (-len(value) % 4)
    return base64.urlsafe_b64decode((value + padding).encode("ascii"))


def hash_password(password: str) -> str:
    if len(password or "") < MIN_PASSWORD_LENGTH:
        raise ValueError(
            f"Password must contain at least {MIN_PASSWORD_LENGTH} characters."
        )
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=PASSWORD_N,
        r=PASSWORD_R,
        p=PASSWORD_P,
        dklen=PASSWORD_LENGTH,
    )
    return "$".join(
        (
            PASSWORD_SCHEME,
            str(PASSWORD_N),
            str(PASSWORD_R),
            str(PASSWORD_P),
            _b64encode(salt),
            _b64encode(digest),
        )
    )


def verify_password(password: str, encoded: str) -> bool:
    try:
        scheme, n, r, p, salt_text, digest_text = str(encoded).split("$", 5)
        if scheme != PASSWORD_SCHEME:
            return False
        candidate = hashlib.scrypt(
            password.encode("utf-8"),
            salt=_b64decode(salt_text),
            n=int(n),
            r=int(r),
            p=int(p),
            dklen=len(_b64decode(digest_text)),
        )
        return hmac.compare_digest(candidate, _b64decode(digest_text))
    except (TypeError, ValueError, OverflowError):
        return False


def token_digest(token: str) -> str:
    return hashlib.sha256(str(token).encode("utf-8")).hexdigest()


def generate_session_token() -> str:
    return secrets.token_urlsafe(48)


def generate_csrf_token() -> str:
    return secrets.token_urlsafe(32)


def generate_router_key() -> Tuple[str, str, str]:
    token = f"tank_sk_{secrets.token_urlsafe(36)}"
    return token, token[:12], token[-6:]


def generate_bootstrap_token() -> str:
    return secrets.token_urlsafe(24)


class SecretBox:
    """Fernet-backed credential encryption with a local key file fallback."""

    def __init__(self, key_path: Path, environment_key: Optional[str] = None):
        configured_key_path = os.environ.get("TANK_ENCRYPTION_KEY_FILE", "").strip()
        self.key_path = Path(configured_key_path).resolve() if configured_key_path else Path(key_path)
        self.key_path.parent.mkdir(parents=True, exist_ok=True)
        key_text = environment_key or os.environ.get("TANK_ENCRYPTION_KEY", "").strip()
        if key_text:
            key = key_text.encode("ascii")
        elif self.key_path.exists():
            key = self.key_path.read_bytes().strip()
        else:
            key = Fernet.generate_key()
            temporary = self.key_path.with_suffix(self.key_path.suffix + ".tmp")
            temporary.write_bytes(key + b"\n")
            try:
                os.chmod(temporary, 0o600)
            except OSError:
                pass
            temporary.replace(self.key_path)
        self._fernet = Fernet(key)
        self.receipt_secret = hashlib.sha256(key + b"/client-receipt-v1").digest()

    def encrypt(self, value: str) -> str:
        if value is None:
            return ""
        return self._fernet.encrypt(str(value).encode("utf-8")).decode("ascii")

    def decrypt(self, value: str) -> str:
        if not value:
            return ""
        try:
            return self._fernet.decrypt(str(value).encode("ascii")).decode("utf-8")
        except (InvalidToken, UnicodeDecodeError, ValueError) as exc:
            raise ValueError("Stored credential cannot be decrypted with the active key.") from exc

    def encrypt_bytes(self, value: bytes) -> bytes:
        """Encrypt retained binary artifacts with the same local key as credentials."""
        return self._fernet.encrypt(bytes(value or b""))

    def decrypt_bytes(self, value: bytes) -> bytes:
        try:
            return self._fernet.decrypt(bytes(value or b""))
        except InvalidToken as exc:
            raise ValueError("Stored artifact cannot be decrypted with the active key.") from exc

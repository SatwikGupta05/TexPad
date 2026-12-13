"""Symmetric encryption at rest for user-supplied API keys and tunnel tokens."""

from __future__ import annotations

import os
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken


class SecretStore:
    """Encrypts and decrypts sensitive credentials using Fernet."""

    def __init__(self, key_bytes: bytes) -> None:
        self._fernet = Fernet(key_bytes)

    @classmethod
    def from_settings(cls, data_dir: Path) -> "SecretStore":
        env_key = os.environ.get("PRISM_SECRET_KEY", "").strip()
        if env_key:
            return cls(env_key.encode("utf-8"))

        data_dir.mkdir(parents=True, exist_ok=True)
        key_file = data_dir / ".secret.key"
        if key_file.is_file():
            raw = key_file.read_bytes().strip()
            return cls(raw)

        generated = Fernet.generate_key()
        key_file.write_bytes(generated)
        return cls(generated)

    def encrypt(self, plaintext: str) -> str:
        """Encrypt a secret string into a UTF-8 Fernet token."""
        if not plaintext:
            return ""
        return self._fernet.encrypt(plaintext.encode("utf-8")).decode("utf-8")

    def decrypt(self, ciphertext: str) -> str:
        """Decrypt a stored Fernet token back into plaintext."""
        if not ciphertext:
            return ""
        try:
            return self._fernet.decrypt(ciphertext.encode("utf-8")).decode("utf-8")
        except InvalidToken as exc:
            raise ValueError("Stored credential could not be decrypted.") from exc

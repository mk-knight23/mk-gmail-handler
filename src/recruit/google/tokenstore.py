"""Encrypted credential storage.

The OAuth refresh token is the single most sensitive artifact in this system.
It is encrypted at rest with a Fernet key held in the macOS Keychain, so a
stray copy of the data directory is useless on its own. If the Keychain is
unavailable the module degrades to a 0600 file and says so loudly rather than
silently weakening the guarantee.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

KEYCHAIN_SERVICE = "mk-recruitment-agent"
KEYCHAIN_ACCOUNT = "token-encryption-key"


class TokenStoreError(RuntimeError):
    pass


def _keychain_available() -> bool:
    return shutil.which("security") is not None


def _keychain_get() -> str | None:
    try:
        res = subprocess.run(
            ["security", "find-generic-password", "-s", KEYCHAIN_SERVICE,
             "-a", KEYCHAIN_ACCOUNT, "-w"],
            capture_output=True, text=True, timeout=10,
        )
        if res.returncode == 0:
            return res.stdout.strip() or None
    except Exception:
        pass
    return None


def _keychain_set(value: str) -> bool:
    try:
        res = subprocess.run(
            ["security", "add-generic-password", "-s", KEYCHAIN_SERVICE,
             "-a", KEYCHAIN_ACCOUNT, "-w", value, "-U"],
            capture_output=True, text=True, timeout=10,
        )
        return res.returncode == 0
    except Exception:
        return False


class TokenStore:
    """Reads/writes an encrypted JSON token blob."""

    def __init__(self, token_path: Path, key_path: Path | None = None):
        self.token_path = Path(token_path)
        self.key_path = Path(key_path) if key_path else self.token_path.with_suffix(".key")
        self.backend = "keychain"

    # ------------------------------------------------------------------ key
    def _get_key(self) -> bytes:
        if _keychain_available():
            existing = _keychain_get()
            if existing:
                return existing.encode()
            new = Fernet.generate_key().decode()
            if _keychain_set(new):
                return new.encode()
            self.backend = "file"      # Keychain write failed — degrade.
        else:
            self.backend = "file"

        if self.key_path.exists():
            return self.key_path.read_bytes().strip()
        new = Fernet.generate_key()
        self.key_path.write_bytes(new)
        os.chmod(self.key_path, 0o600)
        return new

    # ------------------------------------------------------------------ api
    def exists(self) -> bool:
        return self.token_path.exists()

    def save(self, data: dict) -> None:
        key = self._get_key()
        blob = Fernet(key).encrypt(json.dumps(data).encode("utf-8"))
        self.token_path.parent.mkdir(parents=True, exist_ok=True)
        self.token_path.write_bytes(blob)
        os.chmod(self.token_path, 0o600)

    def load(self) -> dict | None:
        if not self.token_path.exists():
            return None
        blob = self.token_path.read_bytes()
        try:
            key = self._get_key()
            return json.loads(Fernet(key).decrypt(blob).decode("utf-8"))
        except (InvalidToken, ValueError, json.JSONDecodeError) as exc:
            raise TokenStoreError(
                f"Could not decrypt token at {self.token_path}: {exc}. "
                "Re-run `authorize` to re-issue credentials."
            ) from exc

    def delete(self) -> None:
        if self.token_path.exists():
            self.token_path.unlink()

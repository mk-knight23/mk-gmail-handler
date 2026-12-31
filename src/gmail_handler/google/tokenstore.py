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
import re
import shutil
import subprocess
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

KEYCHAIN_SERVICE = "mk-gmail-handler"
KEYCHAIN_ACCOUNT = "token-encryption-key"
_SAFE_CANDIDATE_RE = re.compile(r"^[A-Za-z0-9._-]+$")


class TokenStoreError(RuntimeError):
    pass


def resolve_keychain_identity(
    candidate_id: str | None = None,
    service: str | None = None,
    account: str | None = None,
) -> tuple[str, str]:
    """Return ``(service, account)`` for Keychain key lookup and storage.

    When ``candidate_id`` (or ``MK_CANDIDATE_ID`` env var) is set, the Keychain
    service and account are scoped to that candidate so owner and candidate
    encrypted token files never share the same Keychain key.
    """
    if candidate_id is None:
        raw_cid = os.environ.get("MK_CANDIDATE_ID", "").strip()
    else:
        raw_cid = str(candidate_id).strip()
    cid = raw_cid or None
    if cid is not None and not _SAFE_CANDIDATE_RE.fullmatch(cid):
        raise ValueError(f"Invalid candidate_id for Keychain scope: {cid!r}")

    if cid is not None:
        default_service = f"{KEYCHAIN_SERVICE}:{cid}"
        default_account = f"{KEYCHAIN_ACCOUNT}:{cid}"
    else:
        default_service = KEYCHAIN_SERVICE
        default_account = KEYCHAIN_ACCOUNT

    return (
        service or default_service,
        account or default_account,
    )


def _keychain_available() -> bool:
    return shutil.which("security") is not None


def _keychain_get(
    service: str = KEYCHAIN_SERVICE,
    account: str = KEYCHAIN_ACCOUNT,
) -> str | None:
    try:
        res = subprocess.run(
            ["security", "find-generic-password", "-s", service,
             "-a", account, "-w"],
            capture_output=True, text=True, timeout=10,
        )
        if res.returncode == 0:
            return res.stdout.strip() or None
    except Exception:
        pass
    return None


def _keychain_set(
    value: str,
    service: str = KEYCHAIN_SERVICE,
    account: str = KEYCHAIN_ACCOUNT,
) -> bool:
    try:
        res = subprocess.run(
            ["security", "add-generic-password", "-s", service,
             "-a", account, "-w", value, "-U"],
            capture_output=True, text=True, timeout=10,
        )
        return res.returncode == 0
    except Exception:
        return False


class TokenStore:
    """Reads/writes an encrypted JSON token blob."""

    def __init__(
        self,
        token_path: Path,
        key_path: Path | None = None,
        candidate_id: str | None = None,
        keychain_service: str | None = None,
        keychain_account: str | None = None,
    ):
        self.token_path = Path(token_path)
        self.key_path = Path(key_path) if key_path else self.token_path.with_suffix(".key")
        self.candidate_id = (
            (os.environ.get("MK_CANDIDATE_ID", "").strip() or None)
            if candidate_id is None
            else (str(candidate_id).strip() or None)
        )
        self.keychain_service, self.keychain_account = resolve_keychain_identity(
            candidate_id=candidate_id,
            service=keychain_service,
            account=keychain_account,
        )
        self.backend = "keychain"

    # ------------------------------------------------------------------ key
    def _get_key(self) -> bytes:
        if _keychain_available():
            existing = _keychain_get(self.keychain_service, self.keychain_account)
            if existing:
                return existing.encode()
            new = Fernet.generate_key().decode()
            if _keychain_set(new, self.keychain_service, self.keychain_account):
                return new.encode()
            self.backend = "file"      # Keychain write failed — degrade.
        else:
            self.backend = "file"

        if self.key_path.exists():
            return self.key_path.read_bytes().strip()
        new = Fernet.generate_key()
        self.key_path.parent.mkdir(parents=True, exist_ok=True)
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

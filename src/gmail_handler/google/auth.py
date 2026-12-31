"""Google OAuth 2.0 for the recruitment agent.

Scopes are deliberately minimal — exactly what the agent needs to read and
reply to mail and to read/create interview events:

    gmail.modify      read mail, manage labels, mark read
    gmail.send        send replies
    calendar.events   read the calendar and create interview events

No Drive, Sheets, Docs or Contacts access is requested.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import Flow

from .tokenstore import TokenStore

SCOPES = [
    "https://www.googleapis.com/auth/gmail.modify",
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/calendar.events",
]

READONLY_SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
]

DEFAULT_REDIRECT = "http://localhost:1"
_TRUTHY = {"1", "true", "yes", "on"}


def resolve_scopes(
    readonly: bool | None = None,
    scopes: list[str] | tuple[str, ...] | None = None,
) -> list[str]:
    """Resolve OAuth scopes for ``GoogleAuth``.

    Explicit ``scopes`` takes precedence. Otherwise ``readonly=True`` (or
    ``MK_GMAIL_READONLY`` truthy when ``readonly is None``) selects
    ``READONLY_SCOPES``; default remains ``SCOPES`` for outbound workflows.
    """
    if scopes is not None:
        return list(scopes)
    if readonly is None:
        env_val = os.environ.get("MK_GMAIL_READONLY", "").strip().lower()
        is_readonly = env_val in _TRUTHY
    else:
        is_readonly = bool(readonly)
    return list(READONLY_SCOPES if is_readonly else SCOPES)


class AuthError(RuntimeError):
    pass


def _pkce_pair() -> tuple[str, str]:
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(48)).decode().rstrip("=")
    challenge = base64.urlsafe_b64encode(
        hashlib.sha256(verifier.encode()).digest()
    ).decode().rstrip("=")
    return verifier, challenge


class GoogleAuth:
    def __init__(self, client_secret_path: Path, token_path: Path,
                 pending_path: Path, readonly: bool | None = None,
                 scopes: list[str] | tuple[str, ...] | None = None,
                 candidate_id: str | None = None):
        self.client_secret_path = Path(client_secret_path)
        self.pending_path = Path(pending_path)
        self.scopes = resolve_scopes(readonly=readonly, scopes=scopes)
        self.readonly = self.scopes == READONLY_SCOPES
        self.store = TokenStore(Path(token_path), candidate_id=candidate_id)

    # ------------------------------------------------------------------ setup
    def has_client_secret(self) -> bool:
        return self.client_secret_path.exists()

    def is_authenticated(self) -> bool:
        return self.store.exists()

    # -------------------------------------------------------------- authorize
    def build_auth_url(self, redirect_uri: str = DEFAULT_REDIRECT,
                       login_hint: str | None = None) -> str:
        if not self.has_client_secret():
            raise AuthError(
                f"No OAuth client secret at {self.client_secret_path}. "
                "Provide one with `mk_gmail_handler.py authorize --client-secret PATH`."
            )
        flow = Flow.from_client_secrets_file(
            str(self.client_secret_path), scopes=self.scopes, redirect_uri=redirect_uri
        )
        verifier, challenge = _pkce_pair()
        kwargs = dict(
            access_type="offline",
            include_granted_scopes="true",
            prompt="consent",
            code_challenge=challenge,
            code_challenge_method="S256",
        )
        if login_hint:
            kwargs["login_hint"] = login_hint
        url, state = flow.authorization_url(**kwargs)

        self.pending_path.parent.mkdir(parents=True, exist_ok=True)
        self.pending_path.write_text(json.dumps({
            "state": state,
            "code_verifier": verifier,
            "redirect_uri": redirect_uri,
            "scopes": list(self.scopes),
        }))
        os.chmod(self.pending_path, 0o600)
        return url

    def exchange_code(self, code_or_url: str) -> dict:
        if not self.pending_path.exists():
            raise AuthError("No pending authorization — run the authorize step first.")
        pending = json.loads(self.pending_path.read_text())
        redirect_uri = pending.get("redirect_uri", DEFAULT_REDIRECT)

        code = code_or_url.strip()
        if code.startswith("http"):
            qs = parse_qs(urlparse(code).query)
            if "error" in qs:
                raise AuthError(f"Authorization denied: {qs['error'][0]}")
            if "code" not in qs:
                raise AuthError("Redirect URL contained no authorization code.")
            code = qs["code"][0]

        flow = Flow.from_client_secrets_file(
            str(self.client_secret_path), scopes=self.scopes, redirect_uri=redirect_uri
        )
        try:
            flow.fetch_token(code=code, code_verifier=pending.get("code_verifier"))
        except Exception as exc:               # noqa: BLE001 - surfaced verbatim
            raise AuthError(f"Token exchange failed: {exc}") from exc

        creds = flow.credentials
        payload = {
            "token": creds.token,
            "refresh_token": creds.refresh_token,
            "token_uri": creds.token_uri,
            "client_id": creds.client_id,
            "client_secret": creds.client_secret,
            "scopes": list(creds.scopes or self.scopes),
        }
        if not payload.get("refresh_token"):
            raise AuthError(
                "Google did not return a refresh token. Revoke the app's access at "
                "https://myaccount.google.com/permissions and authorize again."
            )
        self.store.save(payload)
        self.pending_path.unlink(missing_ok=True)
        return {"status": "authorized", "scopes": payload["scopes"]}

    # ------------------------------------------------------------------- use
    def credentials(self, refresh: bool = True) -> Credentials:
        payload = self.store.load()
        if not payload:
            raise AuthError("Not authenticated. Run `mk_gmail_handler.py authorize`.")
        creds = Credentials.from_authorized_user_info(payload, self.scopes)
        if refresh and (not creds.valid or not creds.token):
            if not creds.refresh_token:
                raise AuthError("No refresh token; re-run `mk_gmail_handler.py authorize`.")
            creds.refresh(Request())
            payload["token"] = creds.token
            self.store.save(payload)
        return creds

    def status(self) -> dict:
        if not self.store.exists():
            return {"authenticated": False, "reason": "no token on disk"}
        try:
            payload = self.store.load()
        except Exception as exc:               # noqa: BLE001
            return {"authenticated": False, "reason": str(exc)}
        scopes = payload.get("scopes") or []
        missing = [s for s in self.scopes if s not in scopes]
        return {
            "authenticated": True,
            "storage": self.store.backend,
            "scopes": scopes,
            "required_scopes": list(self.scopes),
            "readonly": self.readonly,
            "missing_scopes": missing,
            "has_refresh_token": bool(payload.get("refresh_token")),
        }

    def revoke(self) -> None:
        self.store.delete()
        self.pending_path.unlink(missing_ok=True)

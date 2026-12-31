"""Focused tests for Defects C, D, and E:
- C: Configurable CDP port (--cdp-port / MK_CDP_PORT / cfg, default 9222)
- D: Read-only OAuth scope selection (READONLY_SCOPES / readonly=True / MK_GMAIL_READONLY)
- E: Candidate-scoped Keychain identity in TokenStore
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load_browser_inbox():
    spec = importlib.util.spec_from_file_location(
        "browser_inbox_test", ROOT / "scripts" / "ops" / "browser_inbox.py"
    )
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


def _fake_playwright(monkeypatch, captured_endpoints: list[str]):
    """Stub playwright.sync_api.sync_playwright without touching Chrome."""
    page = MagicMock()
    page.url = "https://mail.google.com/mail/u/0/#inbox"
    page.inner_text.return_value = "Inbox"
    def _fake_eval(expr: str):
        if "SignOutOptions" in expr:
            return "user@example.invalid"
        if "results?" in expr:
            return "1-1 of 1"
        return [{"id": "t1", "email": "r@example.invalid", "name": "R",
                 "subject": "Hello", "snippet": "Hi", "date": "10:00",
                 "unread": True, "attach": False}]

    page.evaluate.side_effect = _fake_eval
    locator = MagicMock()
    locator.count.return_value = 0
    page.locator.return_value = locator

    ctx = MagicMock()
    ctx.pages = [page]
    ctx.new_page.return_value = page

    browser = MagicMock()
    browser.contexts = [ctx]

    pw = MagicMock()

    def _connect(endpoint: str):
        captured_endpoints.append(endpoint)
        return browser

    pw.chromium.connect_over_cdp.side_effect = _connect
    sync_pw_mod = SimpleNamespace(sync_playwright=lambda: SimpleNamespace(start=lambda: pw))
    monkeypatch.setitem(sys.modules, "playwright", SimpleNamespace(sync_api=sync_pw_mod))
    monkeypatch.setitem(sys.modules, "playwright.sync_api", sync_pw_mod)


# ----------------------------------------------------------------- Defect C
def test_resolve_cdp_port_precedence_and_validation(monkeypatch):
    from gmail_handler.config import Config
    from gmail_handler.google.browser_mail import cdp_url, resolve_cdp_port

    monkeypatch.delenv("MK_CDP_PORT", raising=False)
    assert resolve_cdp_port() == 9222
    assert cdp_url() == "http://127.0.0.1:9222"

    cfg = Config(raw={"browser": {"cdp_port": 9444}})
    assert resolve_cdp_port(cfg=cfg) == 9444

    monkeypatch.setenv("MK_CDP_PORT", "9333")
    assert resolve_cdp_port(cfg=cfg) == 9333
    assert resolve_cdp_port(cdp_port=9555, cfg=cfg) == 9555
    assert cdp_url(cdp_port=9555, cfg=cfg) == "http://127.0.0.1:9555"

    for bad in ("abc", 0, -1, 65536):
        with pytest.raises(ValueError):
            resolve_cdp_port(cdp_port=bad)


def test_browser_mailer_uses_configured_cdp_port(monkeypatch):
    from gmail_handler.google.browser_mail import BrowserMailer

    seen: list[str] = []
    _fake_playwright(monkeypatch, seen)
    monkeypatch.setenv("MK_CDP_PORT", "9229")

    with BrowserMailer():
        pass
    with BrowserMailer(cdp_port=9331):
        pass

    assert seen == ["http://127.0.0.1:9229", "http://127.0.0.1:9331"]


def test_browser_inbox_cdp_port_cli_env_and_scrape(monkeypatch, tmp_path):
    mod = _load_browser_inbox()
    seen: list[str] = []
    _fake_playwright(monkeypatch, seen)

    monkeypatch.delenv("MK_CDP_PORT", raising=False)
    res = mod.scrape(max_rows=5, max_pages=1, cdp_port=9445)
    assert res["ok"] is True
    assert seen[-1] == "http://127.0.0.1:9445"

    monkeypatch.setenv("MK_CDP_PORT", "9556")
    res2 = mod.scrape(max_rows=5, max_pages=1)
    assert res2["ok"] is True
    assert seen[-1] == "http://127.0.0.1:9556"

    # CLI --cdp-port overrides env
    captured_calls: list[dict] = []

    def _fake_scrape(**kwargs):
        captured_calls.append(kwargs)
        return {
            "ok": True, "account": "a@b.invalid", "url": "https://mail.google.com",
            "total_scraped": 0, "unread": 0, "rows": [],
        }

    monkeypatch.setattr(mod, "scrape", _fake_scrape)
    monkeypatch.setattr(mod.os, "_exit", lambda code: (_ for _ in ()).throw(SystemExit(code)))
    out_file = tmp_path / "snap.json"
    with pytest.raises(SystemExit) as exc:
        mod.main(["--cdp-port", "9667", "--out", str(out_file)])
    assert exc.value.code == 0
    assert captured_calls[0]["cdp_port"] == 9667


# ----------------------------------------------------------------- Defect D
def test_auth_scope_selection_readonly_vs_default(monkeypatch, tmp_path):
    from gmail_handler.google.auth import READONLY_SCOPES, SCOPES, GoogleAuth, resolve_scopes

    assert READONLY_SCOPES == ["https://www.googleapis.com/auth/gmail.readonly"]
    assert "https://www.googleapis.com/auth/gmail.send" in SCOPES

    monkeypatch.delenv("MK_GMAIL_READONLY", raising=False)
    assert resolve_scopes() == SCOPES
    assert resolve_scopes(readonly=True) == READONLY_SCOPES

    monkeypatch.setenv("MK_GMAIL_READONLY", "1")
    assert resolve_scopes() == READONLY_SCOPES
    assert resolve_scopes(readonly=False) == SCOPES

    secret = tmp_path / "client_secret.json"
    secret.write_text("{}")
    auth_ro = GoogleAuth(secret, tmp_path / "ro_tok.enc", tmp_path / "ro_pend.json",
                         readonly=True, candidate_id="MK-0002")
    assert auth_ro.scopes == READONLY_SCOPES
    assert auth_ro.readonly is True
    assert auth_ro.store.candidate_id == "MK-0002"

    auth_rw = GoogleAuth(secret, tmp_path / "rw_tok.enc", tmp_path / "rw_pend.json",
                         readonly=False)
    assert auth_rw.scopes == SCOPES
    assert auth_rw.readonly is False


def test_auth_flow_and_status_use_readonly_scopes(monkeypatch, tmp_path):
    from gmail_handler.google import auth as auth_mod
    from gmail_handler.google.auth import READONLY_SCOPES, GoogleAuth

    monkeypatch.delenv("MK_GMAIL_READONLY", raising=False)
    monkeypatch.setattr("gmail_handler.google.tokenstore._keychain_available", lambda: False)

    secret = tmp_path / "client_secret.json"
    secret.write_text("{}")
    gauth = GoogleAuth(secret, tmp_path / "tok.enc", tmp_path / "pend.json", readonly=True)

    flow_scopes: list[list[str]] = []
    fake_creds = SimpleNamespace(
        token="tok-value",
        refresh_token="ref-value",
        token_uri="https://oauth2.googleapis.com/token",
        client_id="cid",
        client_secret="csec",
        scopes=list(READONLY_SCOPES),
    )

    class _FakeFlow:
        def __init__(self, scopes):
            self.scopes = scopes
            self.credentials = fake_creds

        def authorization_url(self, **kwargs):
            return ("https://accounts.google.com/o/oauth2/auth?state=s1", "s1")

        def fetch_token(self, **kwargs):
            return None

    def _from_secrets(path, scopes, redirect_uri):
        flow_scopes.append(list(scopes))
        return _FakeFlow(scopes)

    monkeypatch.setattr(auth_mod.Flow, "from_client_secrets_file", staticmethod(_from_secrets))

    url = gauth.build_auth_url()
    assert url.startswith("https://accounts.google.com/")
    res = gauth.exchange_code("dummy-auth-code")
    assert res["scopes"] == READONLY_SCOPES
    assert flow_scopes == [READONLY_SCOPES, READONLY_SCOPES]

    seen_cred_scopes: list[list[str]] = []

    def _fake_from_auth_info(info, scopes):
        seen_cred_scopes.append(list(scopes))
        return SimpleNamespace(valid=True, token=info["token"], refresh_token=info["refresh_token"])

    monkeypatch.setattr(auth_mod.Credentials, "from_authorized_user_info",
                        staticmethod(_fake_from_auth_info))
    gauth.credentials(refresh=False)
    assert seen_cred_scopes == [READONLY_SCOPES]

    st = gauth.status()
    assert st["authenticated"] is True
    assert st["readonly"] is True
    assert st["required_scopes"] == READONLY_SCOPES
    assert st["missing_scopes"] == []


# ----------------------------------------------------------------- Defect E
def test_tokenstore_candidate_scoping_isolates_keychain_keys(monkeypatch, tmp_path):
    from gmail_handler.google import tokenstore as ts_mod
    from gmail_handler.google.tokenstore import (
        KEYCHAIN_ACCOUNT,
        KEYCHAIN_SERVICE,
        TokenStore,
        TokenStoreError,
        resolve_keychain_identity,
    )

    monkeypatch.delenv("MK_CANDIDATE_ID", raising=False)
    assert resolve_keychain_identity() == (KEYCHAIN_SERVICE, KEYCHAIN_ACCOUNT)
    assert resolve_keychain_identity("MK-0002") == (
        f"{KEYCHAIN_SERVICE}:MK-0002",
        f"{KEYCHAIN_ACCOUNT}:MK-0002",
    )

    monkeypatch.setenv("MK_CANDIDATE_ID", "cand-99")
    assert resolve_keychain_identity() == (
        f"{KEYCHAIN_SERVICE}:cand-99",
        f"{KEYCHAIN_ACCOUNT}:cand-99",
    )

    with pytest.raises(ValueError):
        resolve_keychain_identity("../bad")

    # Simulate an in-memory Keychain keyed by (service, account)
    keychain: dict[tuple[str, str], str] = {}
    monkeypatch.setattr(ts_mod, "_keychain_available", lambda: True)
    monkeypatch.setattr(ts_mod, "_keychain_get",
                        lambda service=KEYCHAIN_SERVICE, account=KEYCHAIN_ACCOUNT: keychain.get((service, account)))

    def _kc_set(value, service=KEYCHAIN_SERVICE, account=KEYCHAIN_ACCOUNT):
        keychain[(service, account)] = value
        return True

    monkeypatch.setattr(ts_mod, "_keychain_set", _kc_set)

    monkeypatch.delenv("MK_CANDIDATE_ID", raising=False)
    owner_store = TokenStore(tmp_path / "owner_token.enc")
    cand_store = TokenStore(tmp_path / "cand_token.enc", candidate_id="MK-0002")

    assert (owner_store.keychain_service, owner_store.keychain_account) != (
        cand_store.keychain_service, cand_store.keychain_account
    )

    owner_store.save({"refresh_token": "owner-ref", "scopes": ["a"]})
    cand_store.save({"refresh_token": "cand-ref", "scopes": ["b"]})

    assert len(keychain) == 2
    assert owner_store.load()["refresh_token"] == "owner-ref"
    assert cand_store.load()["refresh_token"] == "cand-ref"

    # Cross-decryption must fail because owner and candidate use distinct Keychain keys.
    owner_pointing_at_cand = TokenStore(tmp_path / "cand_token.enc")
    with pytest.raises(TokenStoreError):
        owner_pointing_at_cand.load()


def test_keychain_subprocess_passes_scoped_service_and_account(monkeypatch):
    from gmail_handler.google import tokenstore as ts_mod

    calls: list[list[str]] = []

    def _fake_run(cmd, **kwargs):
        calls.append(cmd)
        return SimpleNamespace(returncode=0, stdout="secret-key\n")

    monkeypatch.setattr(ts_mod.subprocess, "run", _fake_run)
    assert ts_mod._keychain_get("svc:cand1", "acct:cand1") == "secret-key"
    assert ts_mod._keychain_set("kval", "svc:cand1", "acct:cand1") is True

    assert calls[0][:6] == ["security", "find-generic-password", "-s", "svc:cand1", "-a", "acct:cand1"]
    assert calls[1][:8] == ["security", "add-generic-password", "-s", "svc:cand1", "-a", "acct:cand1", "-w", "kval"]

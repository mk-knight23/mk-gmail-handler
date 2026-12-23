"""Configuration loading for the recruitment agent."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _deep_get(d: dict, path: str, default: Any = None) -> Any:
    cur: Any = d
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return default
        cur = cur[part]
    return cur


@dataclass
class Config:
    raw: dict
    root: Path = PROJECT_ROOT

    # --- convenience accessors -------------------------------------------------
    def get(self, path: str, default: Any = None) -> Any:
        return _deep_get(self.raw, path, default)

    @property
    def account_email(self) -> str:
        return self.get("account.email")

    @property
    def timezone(self) -> str:
        return self.get("account.timezone", "Asia/Kolkata")

    def _resolve_path(self, raw_path: str | os.PathLike) -> Path:
        p = Path(raw_path).expanduser()
        return p.resolve() if p.is_absolute() else (self.root / p).resolve()

    @property
    def db_path(self) -> Path:
        return self._resolve_path(self.get("paths.db", "data/recruitment.db"))

    @property
    def log_dir(self) -> Path:
        return self._resolve_path(self.get("paths.logs", "logs"))

    @property
    def ledger_path(self) -> Path:
        return self._resolve_path(self.get("paths.ledger", "applications.csv"))

    @property
    def profile_json_path(self) -> Path:
        return self._resolve_path(self.get("paths.profile_json", "knowledge/profile.json"))

    @property
    def answers_json_path(self) -> Path:
        return self._resolve_path(self.get("paths.answers_json", "knowledge/answers.json"))

    @property
    def resume_dir_path(self) -> Path:
        return self._resolve_path(self.get("paths.resume_dir", "knowledge/resumes"))

    @property
    def resume_verified_path(self) -> Path:
        return self._resolve_path(self.get("paths.resume_verified_text", "data/resume_ai_verified.txt"))

    @property
    def stop_file(self) -> Path:
        return self._resolve_path(self.get("safety.stop_file", "STOP"))

    @property
    def allowed_auto_categories(self) -> set[str]:
        return set(self.get("allowed_auto_categories")
                   or self.get("mode.allowed_auto_categories") or [])

    @property
    def always_escalate_categories(self) -> set[str]:
        return set(self.get("always_escalate_categories")
                   or self.get("mode.always_escalate_categories") or [])

    def ensure_dirs(self) -> None:
        for p in (self.db_path.parent, self.log_dir, self.root / "data"):
            p.mkdir(parents=True, exist_ok=True)


_cached: Config | None = None


def load_config(path: str | os.PathLike | None = None, *, reload: bool = False) -> Config:
    global _cached
    if _cached is not None and not reload and path is None:
        return _cached
    explicit = path or os.environ.get("MK_HANDLER_CONFIG")
    cfg_path = Path(explicit or PROJECT_ROOT / "config.yaml").expanduser().resolve()
    raw = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
    # Environment overrides for a couple of operational switches.
    if os.environ.get("RECRUIT_MODE"):
        raw.setdefault("mode", {})["default"] = os.environ["RECRUIT_MODE"]
    root = cfg_path.parent if explicit else PROJECT_ROOT
    cfg = Config(raw=raw, root=root)
    cfg.ensure_dirs()
    if path is None:
        _cached = cfg
    return cfg

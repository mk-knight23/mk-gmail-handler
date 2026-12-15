"""Operator notifications.

A recruitment agent that needs approval is useless if the request sits
silently in a database. This pushes a macOS banner and appends to a log so
there is always a visible trail.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import time
from pathlib import Path


class Notifier:
    def __init__(self, log_path: Path, macos_banner: bool = True):
        self.log_path = Path(log_path)
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self.macos_banner = macos_banner and shutil.which("osascript") is not None

    def __call__(self, title: str, message: str, detail: dict | None = None) -> None:
        self.send(title, message, detail or {})

    def send(self, title: str, message: str, detail: dict | None = None) -> None:
        entry = {
            "ts": time.time(),
            "title": title,
            "message": message,
            "detail": detail or {},
        }
        with self.log_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")

        if self.macos_banner:
            safe_title = title.replace('"', "'")[:80]
            safe_msg = message.replace('"', "'")[:200]
            script = (
                f'display notification "{safe_msg}" with title "{safe_title}" '
                f'sound name "Glass"'
            )
            try:
                subprocess.run(["osascript", "-e", script],
                               capture_output=True, timeout=8)
            except Exception:
                pass

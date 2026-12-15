"""Tiny text helpers (no dependencies)."""
from __future__ import annotations

import html
import re

_TAG = re.compile(r"<[^>]+>")
_BLOCK = re.compile(r"(?is)<(script|style)\b.*?</\1>")


def html_to_text(s: str | None) -> str:
    """Strip HTML tags and collapse whitespace. Plain text passes through."""
    if not s:
        return ""
    if "<" not in s:
        return s
    t = _BLOCK.sub(" ", s)
    t = _TAG.sub(" ", t)
    t = html.unescape(t)
    return re.sub(r"\s+", " ", t).strip()

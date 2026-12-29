"""Gmail channel: the only place in the system that talks to Gmail.

All network access is behind this interface so the pipeline can be exercised
end-to-end against fakes with no credentials and no risk of sending.
"""

from __future__ import annotations

import base64
import re
import time
from dataclasses import dataclass, field
from email.mime.base import MIMEBase
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email import encoders
from html import unescape
from pathlib import Path
from typing import Any



@dataclass
class InboundMessage:
    id: str
    thread_id: str
    rfc_message_id: str
    from_addr: str
    from_name: str
    reply_to: str
    to_addr: str
    subject: str
    received_at: float
    snippet: str
    body_text: str
    label_ids: list[str] = field(default_factory=list)
    attachments: list[dict] = field(default_factory=list)
    is_auto_submitted: bool = False

    @property
    def has_attachment(self) -> bool:
        return bool(self.attachments)


def _decode_b64(data: str) -> str:
    if not data:
        return ""
    padded = data + "=" * (-len(data) % 4)
    try:
        return base64.urlsafe_b64decode(padded).decode("utf-8", "replace")
    except Exception:
        return ""


def _strip_html(html: str) -> str:
    html = re.sub(r"(?is)<(script|style).*?</\1>", " ", html)
    html = re.sub(r"(?i)<br\s*/?>", "\n", html)
    html = re.sub(r"(?i)</p>", "\n\n", html)
    text = re.sub(r"<[^>]+>", " ", html)
    text = unescape(text)
    text = re.sub(r"[ \t]{2,}", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _walk_parts(payload: dict, out: dict) -> None:
    """Collect text/plain, text/html and attachment metadata."""
    mime = (payload.get("mimeType") or "").lower()
    body = payload.get("body") or {}
    filename = payload.get("filename") or ""

    if filename and body.get("attachmentId"):
        out["attachments"].append({
            "filename": filename,
            "mime_type": mime,
            "size": body.get("size", 0),
            "attachment_id": body.get("attachmentId"),
        })
    elif mime == "text/plain" and body.get("data"):
        out["plain"].append(_decode_b64(body["data"]))
    elif mime == "text/html" and body.get("data"):
        out["html"].append(_decode_b64(body["data"]))

    for part in payload.get("parts") or []:
        _walk_parts(part, out)


class GmailChannel:
    """Thin wrapper over the Gmail REST API."""

    def __init__(self, credentials, user: str = "me", *, can_send=None):
        self.can_send = can_send
        from googleapiclient.discovery import build
        self.service = build("gmail", "v1", credentials=credentials, cache_discovery=False)
        self.user = user
        self._label_cache: dict[str, str] = {}

    # ------------------------------------------------------------- discovery
    def profile(self) -> dict:
        return self.service.users().getProfile(userId=self.user).execute()

    def list_messages(self, query: str, max_results: int = 50) -> list[str]:
        ids: list[str] = []
        page_token = None
        while len(ids) < max_results:
            resp = self.service.users().messages().list(
                userId=self.user, q=query, maxResults=min(100, max_results - len(ids)),
                pageToken=page_token,
            ).execute()
            for m in resp.get("messages", []):
                ids.append(m["id"])
            page_token = resp.get("nextPageToken")
            if not page_token:
                break
        return ids

    # ------------------------------------------------------------------ read
    def get_message(self, message_id: str) -> InboundMessage:
        raw = self.service.users().messages().get(
            userId=self.user, id=message_id, format="full"
        ).execute()
        return self._parse(raw)

    def _parse(self, raw: dict) -> InboundMessage:
        payload = raw.get("payload") or {}
        headers = {h["name"].lower(): h["value"] for h in payload.get("headers", [])}
        collected = {"plain": [], "html": [], "attachments": []}
        _walk_parts(payload, collected)

        body = "\n".join(collected["plain"]).strip()
        if not body and collected["html"]:
            body = _strip_html("\n".join(collected["html"]))

        # Strip quoted history so classification sees only the new content.
        body = split_reply(body)[0]

        from_raw = headers.get("from", "")
        m = re.match(r'^\s*"?([^"<]*?)"?\s*<([^>]+)>', from_raw)
        from_name = (m.group(1).strip() if m else "").strip()
        from_addr = (m.group(2).strip() if m else from_raw).strip().strip("<>")

        internal = raw.get("internalDate")
        received = int(internal) / 1000.0 if internal else time.time()

        return InboundMessage(
            id=raw["id"],
            thread_id=raw.get("threadId", ""),
            rfc_message_id=headers.get("message-id", ""),
            from_addr=from_addr,
            from_name=from_name,
            reply_to=headers.get("reply-to", ""),
            to_addr=headers.get("to", ""),
            subject=headers.get("subject", ""),
            received_at=received,
            snippet=raw.get("snippet", ""),
            body_text=body,
            label_ids=raw.get("labelIds", []),
            attachments=collected["attachments"],
            is_auto_submitted=("auto-submitted" in headers
                               and headers["auto-submitted"].lower() != "no"),
        )

    def get_thread(self, thread_id: str) -> list[InboundMessage]:
        raw = self.service.users().threads().get(
            userId=self.user, id=thread_id, format="full"
        ).execute()
        return [self._parse(m) for m in raw.get("messages", [])]

    # ----------------------------------------------------------------- labels
    def list_labels(self) -> dict[str, str]:
        resp = self.service.users().labels().list(userId=self.user).execute()
        return {lbl["name"]: lbl["id"] for lbl in resp.get("labels", [])}

    def ensure_label(self, name: str) -> str:
        if name in self._label_cache:
            return self._label_cache[name]
        labels = self.list_labels()
        if name in labels:
            self._label_cache[name] = labels[name]
            return labels[name]
        created = self.service.users().labels().create(
            userId=self.user,
            body={"name": name, "labelListVisibility": "labelShow",
                  "messageListVisibility": "show"},
        ).execute()
        self._label_cache[name] = created["id"]
        return created["id"]

    def modify_labels(self, message_id: str, add: list[str] | None = None,
                      remove: list[str] | None = None) -> None:
        self.service.users().messages().modify(
            userId=self.user, id=message_id,
            body={"addLabelIds": add or [], "removeLabelIds": remove or []},
        ).execute()

    # ------------------------------------------------------------------ write
    def _build_mime(self, to_addr: str, subject: str, body: str,
                    from_addr: str | None = None,
                    in_reply_to: str | None = None,
                    references: str | None = None,
                    attachments: list[str] | None = None) -> str:
        if attachments:
            msg = MIMEMultipart()
            msg.attach(MIMEText(body, "plain", "utf-8"))
            for path in attachments:
                p = Path(path)
                part = MIMEBase("application", "octet-stream")
                part.set_payload(p.read_bytes())
                encoders.encode_base64(part)
                part.add_header("Content-Disposition",
                                f'attachment; filename="{p.name}"')
                msg.attach(part)
        else:
            msg = MIMEText(body, "plain", "utf-8")

        msg["To"] = to_addr
        msg["Subject"] = subject
        if from_addr:
            msg["From"] = from_addr
        if in_reply_to:
            msg["In-Reply-To"] = in_reply_to
            msg["References"] = references or in_reply_to

        return base64.urlsafe_b64encode(msg.as_bytes()).decode()

    def send(self, *, to_addr: str, subject: str, body: str,
             thread_id: str | None = None, in_reply_to: str | None = None,
             references: str | None = None, attachments: list[str] | None = None,
             from_addr: str | None = None) -> dict:
        raw = self._build_mime(to_addr, subject, body, from_addr,
                               in_reply_to, references, attachments)
        payload: dict[str, Any] = {"raw": raw}
        if thread_id:
            payload["threadId"] = thread_id
        if self.can_send is None or not self.can_send():
            raise PermissionError("Gmail sending disabled")
        return self.service.users().messages().send(
            userId=self.user, body=payload
        ).execute()

    def create_draft(self, *, to_addr: str, subject: str, body: str,
                     thread_id: str | None = None,
                     in_reply_to: str | None = None,
                     references: str | None = None,
                     attachments: list[str] | None = None,
                     from_addr: str | None = None) -> dict:
        raw = self._build_mime(to_addr, subject, body, from_addr,
                               in_reply_to, references, attachments)
        message: dict[str, Any] = {"raw": raw}
        if thread_id:
            message["threadId"] = thread_id
        return self.service.users().drafts().create(
            userId=self.user, body={"message": message}
        ).execute()


# --------------------------------------------------------------------- helpers
QUOTE_MARKERS = [
    r"^-{2,}\s*Original Message\s*-{2,}$",
    r"^On .{5,120} wrote:$",
    r"^From:\s.+$",
    r"^_{5,}$",
    r"^Sent from my ",
]


def split_reply(text: str) -> tuple[str, str]:
    """Split a message into (new content, quoted history)."""
    if not text:
        return "", ""
    lines = text.splitlines()
    cut = len(lines)
    for i, line in enumerate(lines):
        stripped = line.strip()
        for pat in QUOTE_MARKERS:
            if re.match(pat, stripped, re.I):
                cut = i
                break
        if cut != len(lines):
            break
        if stripped.startswith(">"):
            cut = i
            break
    new = "\n".join(lines[:cut]).strip()
    old = "\n".join(lines[cut:]).strip()
    return new or text.strip(), old

"""Render a Gmail message (or draft) as text for the model.

Everything an e-mail carries — headers, body, attachment names — is written by
the sender, so the whole rendering goes inside the untrusted-content wrapper
(``cn_extras.output.wrap_untrusted(kind="email")``). Only ids, counts and
pagination stay outside. Pure functions, no Google API calls.
"""

import re
from dataclasses import dataclass, field
from typing import Dict, List, Literal, Optional

from cn_extras.extract import is_extractable, normalize_mime_type
from cn_extras.extract_local import html_to_text
from cn_extras.mime import (
    AttachmentPart,
    BodyPart,
    get_header,
    walk_attachments,
    walk_bodies,
)
from cn_extras.output import clean_label

BodyFormat = Literal["text", "html"]

ATTACHED_BODY_SEPARATOR = "--- body of attached e-mail ---"
# Lines inside a body that imitate our separators (this module's and the
# thread separator of gmail_tools) lose their leading marker so a message
# can't fake another message's header.
_SEPARATOR_LOOKALIKE = re.compile(
    r"^(\s*)(=== Message |--- body of attached e-mail)", re.IGNORECASE | re.MULTILINE
)


def defuse_separators(text: str) -> str:
    return _SEPARATOR_LOOKALIKE.sub(lambda m: f"{m.group(1)}(quoted) {m.group(2)}", text)

# Address lists can be long; keep them on one line but don't cut them short.
_ADDRESS_LIMIT = 2000
_HEADERS = ("From", "To", "Cc", "Bcc", "Reply-To", "Date", "Subject")


def human_size(n: int) -> str:
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.1f} KB"
    return f"{n / (1024 * 1024):.1f} MB"


@dataclass
class RenderedMessage:
    message_id: str
    thread_id: str
    sender: str
    header_lines: List[str]
    body: str
    attachments: List[AttachmentPart]
    notes: List[str] = field(default_factory=list)

    def text(self, *, include_attachments: bool = True) -> str:
        """The untrusted part: headers, body and attachment list."""
        parts = ["\n".join(self.header_lines), self.body.strip() or "(empty body)"]
        if include_attachments and self.attachments:
            lines, hidden = format_attachment_lines(self.attachments, False)
            parts.append(
                "Attachments (read with gmail_read_attachment, save with "
                "gmail_download_attachment; use this message_id):\n" + "\n".join(lines)
                + (
                    f"\n  ({hidden} small inline image(s) hidden as likely "
                    "signatures/logos; see gmail_list_attachments)"
                    if hidden
                    else ""
                )
            )
        return "\n\n".join(parts)


def format_attachment_lines(
    parts: List[AttachmentPart], include_inline_images: bool
) -> "tuple[List[str], int]":
    """One line per attachment; returns (lines, number hidden as signature images)."""
    shown = [p for p in parts if include_inline_images or not p.likely_signature_image]
    lines = []
    for p in shown:
        flags = []
        if p.in_attached_message:
            flags.append("inside attached e-mail")
        if p.likely_signature_image:
            flags.append("likely signature image")
        if p.disposition == "inline":
            flags.append("inline")
        lines.append(
            f"  - part_id: {clean_label(p.part_id)} | {clean_label(p.filename)}"
            f" | {clean_label(normalize_mime_type(p.mime_type, p.filename))}"
            f" | {human_size(p.size_bytes)} | extractable: {is_extractable(p.mime_type, p.filename)}"
            + (f" | {', '.join(flags)}" if flags else "")
        )
    return lines, len(parts) - len(shown)


def _select_body(
    bodies: List[BodyPart], body_format: BodyFormat, notes: List[str]
) -> str:
    own = [b for b in bodies if not b.in_attached_message]
    nested = [b for b in bodies if b.in_attached_message]
    if any(b.truncated for b in bodies):
        notes.append(
            "a text part could not be inlined or decoded and was skipped; "
            "gmail_list_attachments may list it."
        )

    def pick(parts: List[BodyPart]) -> str:
        plain = [b for b in parts if b.mime_type == "text/plain" and b.text.strip()]
        html = [b for b in parts if b.mime_type == "text/html" and b.text.strip()]
        if body_format == "html":
            chosen = html or plain
            return "\n\n".join(b.text for b in chosen)
        if not plain:
            if html:
                notes.append("body converted from HTML.")
            return "\n\n".join(html_to_text(b.text) for b in html)
        chunks = [b.text.strip() for b in plain]
        # An HTML part that is NOT the alternative of a plain part (e.g. a
        # forwarded HTML body in multipart/mixed) carries its own content.
        extra = [b for b in html if b.parent_mime != "multipart/alternative"]
        if extra:
            notes.append(f"{len(extra)} HTML part(s) converted and appended.")
            chunks.extend(html_to_text(b.text) for b in extra)
        return "\n\n".join(chunks)

    text = defuse_separators(pick(own))
    if nested:
        inner = defuse_separators(pick(nested))
        if inner:
            text += f"\n\n{ATTACHED_BODY_SEPARATOR}\n" + inner
    return text


def render_message(
    message: Dict,
    *,
    body_format: BodyFormat = "text",
    label_names: Optional[Dict[str, str]] = None,
) -> RenderedMessage:
    payload = message.get("payload") or {}
    notes: List[str] = []
    header_lines = []
    for name in _HEADERS:
        value = get_header(payload, name)
        if value:
            limit = _ADDRESS_LIMIT if name in ("To", "Cc", "Bcc") else 500
            header_lines.append(f"{name}: {clean_label(value, limit=limit)}")
    label_ids = message.get("labelIds") or []
    if label_ids:
        names = [clean_label(str((label_names or {}).get(i, i))) for i in label_ids]
        header_lines.append("Labels: " + ", ".join(names))

    body = _select_body(walk_bodies(payload), body_format, notes)
    stats: Dict = {}
    attachments = walk_attachments(payload, stats)
    if stats.get("truncated"):
        notes.append("unusually large MIME tree; only the first parts were inspected.")

    return RenderedMessage(
        message_id=str(message.get("id") or "?"),
        thread_id=str(message.get("threadId") or "?"),
        sender=get_header(payload, "From"),
        header_lines=header_lines,
        body=body,
        attachments=attachments,
        notes=notes,
    )

"""One-time, short-lived download links for original files (memory only).

``gmail_download_attachment`` and ``drive_download`` fetch a file with the
user's Google credentials, park the bytes here and return
``https://<external>/download/<token>``. ``GET /download/<token>`` serves the
bytes once, then forgets them; unused entries expire after ``CN_DOWNLOAD_TTL_S``.
Nothing is written to disk (CLAUDE.md), so the store is per process: with more
than one replica a link may 404.

Threat model: whoever holds the URL within the TTL gets the file once, like
upstream's ``/attachments/{id}`` (1 h, multi-use) but stricter: 256-bit token,
single use, short TTL, bounded memory. No IP binding: with claude.ai the MCP
call comes from Anthropic's servers and the download from the user's machine.
The token is never logged (``cn_extras.log_hygiene`` redacts the access log).
"""

import hashlib
import logging
import os
import re
import secrets
import threading
import time
import urllib.parse
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional

from starlette.requests import Request
from starlette.responses import PlainTextResponse, Response

from core.attachment_storage import sanitize_attachment_filename
from core.file_limits import get_max_file_bytes
from core.server import server

logger = logging.getLogger(__name__)

DEFAULT_TTL_S = 600
DEFAULT_MAX_TOTAL_BYTES = 100 * 1024 * 1024
DEFAULT_MAX_PENDING_PER_USER = 5
DEFAULT_MAX_FILE_BYTES = 25 * 1024 * 1024
# One user may hold at most this share of the total buffer (but always one
# maximum-size file), so a runaway loop can't block everyone else.
USER_SHARE_OF_TOTAL = 4

# secrets.token_urlsafe(32) is always 43 URL-safe characters.
TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{43}$")
_MIME_RE = re.compile(r"^[\w.+-]+/[\w.+-]+$")


def _env_int(name: str, default: int, minimum: int = 1) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        logger.warning("[handoff] %s=%r is not an integer; using %d", name, raw, default)
        return default
    return max(minimum, value)


def ttl_seconds() -> int:
    return _env_int("CN_DOWNLOAD_TTL_S", DEFAULT_TTL_S)


def max_total_bytes() -> int:
    return _env_int("CN_DOWNLOAD_MAX_TOTAL_BYTES", DEFAULT_MAX_TOTAL_BYTES)


def max_pending_per_user() -> int:
    return _env_int("CN_DOWNLOAD_MAX_PENDING_PER_USER", DEFAULT_MAX_PENDING_PER_USER)


def max_file_bytes() -> int:
    return get_max_file_bytes() or DEFAULT_MAX_FILE_BYTES


def max_bytes_per_user() -> int:
    return max(max_total_bytes() // USER_SHARE_OF_TOTAL, max_file_bytes())


def safe_download_name(filename: str) -> str:
    """A filename safe to write in the current directory: no path, no leading
    dot or dash (``.zshrc``, ``-``), no quote or backslash."""
    name = sanitize_attachment_filename(filename or "")
    name = name.lstrip(".-").replace("'", "_").replace("\\", "_").replace('"', "_")
    return name or "attachment"


class HandoffRefused(Exception):
    """The file could not be parked; the message is safe to show the model."""


@dataclass
class Entry:
    data: bytes
    filename: str
    mime_type: str
    user: str
    created_at: float
    expires_at: float


@dataclass
class Handoff:
    token: str
    filename: str
    mime_type: str
    size: int
    sha256: str
    expires_at: float


class HandoffStore:
    def __init__(self, clock: Callable[[], float] = time.time):
        self._clock = clock
        self._entries: Dict[str, Entry] = {}
        self._lock = threading.Lock()

    def _sweep(self, now: float) -> None:
        expired = [t for t, e in self._entries.items() if e.expires_at <= now]
        for t in expired:
            del self._entries[t]

    def put(self, data: bytes, *, filename: str, mime_type: str, user: str) -> Handoff:
        size = len(data)
        if size == 0:
            raise HandoffRefused("the file is empty; nothing to download.")
        if size > max_file_bytes():
            raise HandoffRefused("the file is larger than this server's download limit.")
        now = self._clock()
        with self._lock:
            self._sweep(now)
            # Plan which of the user's oldest links would make room (count and
            # byte caps), refuse if the shared buffer would still overflow, and
            # only then evict: a refused call never costs working links.
            mine = sorted(
                (t for t, e in self._entries.items() if e.user == user),
                key=lambda t: self._entries[t].created_at,
            )
            my_bytes = sum(len(self._entries[t].data) for t in mine)
            evict: List[str] = []
            while mine and (
                len(mine) >= max_pending_per_user()
                or my_bytes + size > max_bytes_per_user()
            ):
                oldest = mine.pop(0)
                my_bytes -= len(self._entries[oldest].data)
                evict.append(oldest)
            total = sum(len(e.data) for e in self._entries.values())
            freed = sum(len(self._entries[t].data) for t in evict)
            if total - freed + size > max_total_bytes():
                raise HandoffRefused(
                    "the server's download buffer is full; download the links you "
                    "already have, or try again in a few minutes."
                )
            for t in evict:
                del self._entries[t]
            token = secrets.token_urlsafe(32)
            expires_at = now + ttl_seconds()
            self._entries[token] = Entry(
                data=data,
                filename=filename,
                mime_type=mime_type,
                user=user,
                created_at=now,
                expires_at=expires_at,
            )
            pending = len(self._entries)
        logger.info(
            "[handoff] parked user=%s bytes=%d mime=%s ttl_s=%d pending=%d",
            user,
            size,
            media_type(mime_type),
            ttl_seconds(),
            pending,
        )
        return Handoff(
            token=token,
            filename=filename,
            mime_type=mime_type,
            size=size,
            sha256=hashlib.sha256(data).hexdigest(),
            expires_at=expires_at,
        )

    def pop(self, token: str) -> Optional[Entry]:
        """Return and forget the entry (single use); None when unknown or expired."""
        now = self._clock()
        with self._lock:
            self._sweep(now)
            return self._entries.pop(token, None)

    def pending(self, user: Optional[str] = None) -> List[Entry]:
        with self._lock:
            self._sweep(self._clock())
            return [e for e in self._entries.values() if user is None or e.user == user]


STORE = HandoffStore()


# --- Link and description for the tools --------------------------------------


def download_url(token: str) -> str:
    from auth.oauth_config import get_oauth_config

    base = (get_oauth_config().get_oauth_base_url() or "").rstrip("/")
    insecure_ok = os.getenv("OAUTHLIB_INSECURE_TRANSPORT") == "1"
    if not base.startswith("https://") and not (insecure_ok and base.startswith("http://")):
        raise HandoffRefused(
            "download links need a public https URL (WORKSPACE_EXTERNAL_URL); "
            "the server is not configured for them."
        )
    return f"{base}/download/{token}"


def describe(handoff: Handoff, url: str) -> str:
    from cn_extras.message import human_size
    from cn_extras.output import clean_label

    expires = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(handoff.expires_at))
    minutes = max(1, round(ttl_seconds() / 60))
    return "\n".join(
        [
            f"File: {clean_label(handoff.filename)}",
            f"Type: {clean_label(handoff.mime_type)}",
            f"Size: {human_size(handoff.size)} ({handoff.size} bytes)",
            f"SHA-256: {handoff.sha256}",
            f"Download: single use, valid until {expires} ({minutes} min). Save it "
            "with the command below; do not fetch the URL just to look at it, that "
            "consumes the link. Rerun this tool for a new link.",
            f"URL: {url}",
            f"curl -fSL -o '{safe_download_name(handoff.filename)}' '{url}'",
        ]
    )


# --- Route -------------------------------------------------------------------


def _content_disposition(filename: str) -> str:
    # Browser and curl must agree on the name: both derive from safe_download_name.
    name = safe_download_name(filename)
    ascii_name = re.sub(r"[^\x20-\x7e]", "_", name) or "attachment"
    quoted = urllib.parse.quote(name, safe="")
    return f'attachment; filename="{ascii_name}"; filename*=UTF-8\'\'{quoted}'


# Types a browser would execute or render actively; served as opaque bytes
# instead (the file is still downloaded intact, only the label changes).
_ACTIVE_TYPES = {
    "text/html",
    "application/xhtml+xml",
    "image/svg+xml",
    "text/javascript",
    "application/javascript",
    "text/xml",
    "application/xml",
}


def media_type(mime_type: str) -> str:
    """The MIME type to serve (and to log): validated, never browser-active."""
    mime = (mime_type or "").split(";")[0].strip().lower()
    if not _MIME_RE.match(mime) or mime in _ACTIVE_TYPES:
        return "application/octet-stream"
    return mime


def _not_found() -> PlainTextResponse:
    return PlainTextResponse("Not found", status_code=404, headers={"Cache-Control": "no-store"})


@server.custom_route("/download/{token}", methods=["GET"])
async def download(request: Request):
    """Serve a parked file once. Public by design: the token is the secret."""
    if request.method != "GET":
        # Starlette answers HEAD on GET routes; a HEAD must not consume the link.
        return PlainTextResponse(
            "Method not allowed", status_code=405, headers={"Allow": "GET"}
        )
    token = request.path_params.get("token", "")
    if not TOKEN_RE.match(token):
        return _not_found()
    entry = STORE.pop(token)
    if entry is None:
        return _not_found()
    logger.info(
        "[handoff] served user=%s bytes=%d age_s=%d",
        entry.user,
        len(entry.data),
        time.time() - entry.created_at,
    )
    return Response(
        entry.data,
        media_type=media_type(entry.mime_type),
        headers={
            "Content-Disposition": _content_disposition(entry.filename),
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            "Content-Security-Policy": "default-src 'none'; sandbox",
        },
    )

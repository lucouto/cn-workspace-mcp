"""Per-user daily usage counter that survives redeploys.

Stores, per UTC day and per address, how many times each tool was called,
how many calls failed, and how many OCR pages were billed. Tool names and
numbers only: no file IDs, names, queries or content. Kept for
CN_USAGE_RETENTION_DAYS (default 90) days, then dropped.

The file lives next to the OAuth store on the persistent volume
(``$FASTMCP_HOME/../usage/usage.json``, i.e. ``/data/usage/usage.json`` in
production) or at CN_USAGE_FILE. With neither set, counting is off.
Writes are atomic (temp file + rename) and guarded by an flock, so the admin
CLI can purge a user while the server runs. Counting never breaks a tool
call: any storage error is logged and swallowed.
"""

import datetime as dt
import fcntl
import json
import logging
import os
import tempfile
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Dict, Optional

from fastmcp.server.middleware import Middleware

logger = logging.getLogger(__name__)

DEFAULT_RETENTION_DAYS = 90
ERRORS = "_errors"
OCR_PAGES = "_ocr_pages"

_lock = threading.Lock()

Data = Dict[str, Dict[str, Dict[str, int]]]  # day -> email -> counter -> n


def usage_file() -> Optional[Path]:
    configured = os.getenv("CN_USAGE_FILE", "").strip()
    if configured:
        return Path(configured)
    home = os.getenv("FASTMCP_HOME", "").strip()
    if home:
        return Path(home).parent / "usage" / "usage.json"
    return None


def retention_days() -> int:
    raw = os.getenv("CN_USAGE_RETENTION_DAYS", "").strip()
    try:
        value = int(raw) if raw else DEFAULT_RETENTION_DAYS
    except ValueError:
        value = DEFAULT_RETENTION_DAYS
    return max(1, value)


def _today() -> dt.date:
    return dt.datetime.now(dt.timezone.utc).date()


@contextmanager
def _locked(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with _lock, open(path.with_suffix(".lock"), "a") as lock_file:
        fcntl.flock(lock_file, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock_file, fcntl.LOCK_UN)


def _read(path: Path) -> Data:
    try:
        with open(path) as f:
            data = json.load(f)
    except FileNotFoundError:
        return {}
    return data if isinstance(data, dict) else {}


def _write(path: Path, data: Data) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".usage-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(data, f, separators=(",", ":"), sort_keys=True)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _prune(data: Data, today: dt.date) -> None:
    cutoff = (today - dt.timedelta(days=retention_days() - 1)).isoformat()
    for day in [d for d in data if d < cutoff]:
        del data[day]


def _bump(email: str, counter: str, amount: int = 1) -> None:
    path = usage_file()
    if path is None or not email or amount <= 0:
        return
    try:
        today = _today()
        with _locked(path):
            data = _read(path)
            _prune(data, today)
            day = data.setdefault(today.isoformat(), {})
            user = day.setdefault(email.strip().lower(), {})
            user[counter] = user.get(counter, 0) + amount
            _write(path, data)
    except Exception as exc:  # never fail the tool call over a counter
        logger.warning("[usage] could not record usage: %s", type(exc).__name__)


def record_call(email: Optional[str], tool: str, ok: bool) -> None:
    if not email:
        return
    _bump(email, tool)
    if not ok:
        _bump(email, ERRORS)


def record_ocr_pages(email: Optional[str], pages: int) -> None:
    if email:
        _bump(email, OCR_PAGES, pages)


def load(path: Optional[Path] = None) -> Data:
    path = path or usage_file()
    if path is None:
        return {}
    with _locked(path):
        return _read(path)


def purge(email: str, path: Optional[Path] = None) -> int:
    """Delete one address's counters on every day. Returns the days touched."""
    path = path or usage_file()
    if path is None or not path.exists():
        return 0
    target = email.strip().lower()
    with _locked(path):
        data = _read(path)
        touched = 0
        for day in list(data):
            if data[day].pop(target, None) is not None:
                touched += 1
                if not data[day]:
                    del data[day]
        if touched:
            _write(path, data)
    return touched


def summarize(data: Data, days: int, today: Optional[dt.date] = None) -> Dict[str, dict]:
    """Per address over the last ``days`` days: calls, errors, OCR pages,
    active days, last day seen, and per-tool call counts."""
    today = today or _today()
    cutoff = (today - dt.timedelta(days=days - 1)).isoformat()
    out: Dict[str, dict] = {}
    for day in sorted(d for d in data if d >= cutoff):
        for email, counters in data[day].items():
            row = out.setdefault(
                email,
                {"calls": 0, "errors": 0, "ocr_pages": 0, "active_days": 0,
                 "last_seen": day, "tools": {}},
            )
            row["active_days"] += 1
            row["last_seen"] = day
            for name, n in counters.items():
                if name == ERRORS:
                    row["errors"] += n
                elif name == OCR_PAGES:
                    row["ocr_pages"] += n
                else:
                    row["calls"] += n
                    row["tools"][name] = row["tools"].get(name, 0) + n
    return out


def _caller_email() -> Optional[str]:
    try:
        from fastmcp.server.dependencies import get_access_token

        token = get_access_token()
    except Exception:
        return None
    if token is None:
        return None
    claims = getattr(token, "claims", None) or {}
    return claims.get("email") or getattr(token, "email", None)


def _is_error_result(result) -> bool:
    content = getattr(result, "content", None) or []
    first = content[0] if content else None
    text = getattr(first, "text", None)
    return bool(getattr(result, "is_error", False)) or (
        isinstance(text, str) and text.startswith("Error:")
    )


class UsageMiddleware(Middleware):
    """Count each tool call per caller. Registered inside the allowlist
    middleware, so refused calls are never counted."""

    async def on_call_tool(self, context, call_next):
        tool = getattr(getattr(context, "message", None), "name", None) or "unknown"
        email = _caller_email()
        try:
            result = await call_next(context)
        except Exception:
            record_call(email, tool, ok=False)
            raise
        record_call(email, tool, ok=not _is_error_result(result))
        return result

"""Usage counter: storage, retention, purge, middleware, admin CLI."""

import asyncio
import datetime as dt
import json

import pytest
from fastmcp import Client, FastMCP
from fastmcp.exceptions import ToolError

from cn_extras import admin, quota, usage


@pytest.fixture
def usage_path(tmp_path, monkeypatch):
    path = tmp_path / "usage" / "usage.json"
    monkeypatch.setenv("CN_USAGE_FILE", str(path))
    return path


@pytest.fixture(autouse=True)
def _restore_event_loop():
    yield
    asyncio.set_event_loop(asyncio.new_event_loop())


def _set_today(monkeypatch, day):
    monkeypatch.setattr(usage, "_today", lambda: day)


def test_off_without_a_location(tmp_path):
    assert usage.usage_file() is None
    usage.record_call("a@x.org", "drive_read", ok=True)  # no error, no file
    assert list(tmp_path.iterdir()) == []


def test_default_location_is_next_to_fastmcp_home(monkeypatch):
    monkeypatch.setenv("FASTMCP_HOME", "/data/fastmcp")
    assert str(usage.usage_file()) == "/data/usage/usage.json"


def test_counts_calls_errors_and_ocr_pages(usage_path):
    usage.record_call("A@x.org", "drive_read", ok=True)
    usage.record_call("a@x.org", "drive_read", ok=False)
    usage.record_call("a@x.org", "whoami", ok=True)
    usage.record_ocr_pages("a@x.org", 3)
    usage.record_call(None, "whoami", ok=True)  # anonymous: ignored
    day = usage._today().isoformat()
    data = json.loads(usage_path.read_text())
    assert data == {
        day: {"a@x.org": {"drive_read": 2, "whoami": 1, "_errors": 1, "_ocr_pages": 3}}
    }
    row = usage.summarize(data, 30)["a@x.org"]
    assert row["calls"] == 3 and row["errors"] == 1 and row["ocr_pages"] == 3
    assert row["tools"] == {"drive_read": 2, "whoami": 1}
    assert row["active_days"] == 1 and row["last_seen"] == day


def test_stores_no_content(usage_path):
    usage.record_call("a@x.org", "drive_read", ok=True)
    text = usage_path.read_text()
    assert set(json.loads(text)[usage._today().isoformat()]["a@x.org"]) == {"drive_read"}


def test_old_days_are_dropped(usage_path, monkeypatch):
    monkeypatch.setenv("CN_USAGE_RETENTION_DAYS", "90")
    _set_today(monkeypatch, dt.date(2026, 1, 1))
    usage.record_call("a@x.org", "whoami", ok=True)
    _set_today(monkeypatch, dt.date(2026, 3, 31))  # day 90 counting Jan 1
    usage.record_call("a@x.org", "whoami", ok=True)
    assert "2026-01-01" in usage.load()
    _set_today(monkeypatch, dt.date(2026, 4, 1))  # day 91: Jan 1 goes
    usage.record_call("a@x.org", "whoami", ok=True)
    assert sorted(usage.load()) == ["2026-03-31", "2026-04-01"]


def test_summarize_window(monkeypatch):
    data = {
        "2026-09-01": {"a@x.org": {"whoami": 1}},
        "2026-09-27": {"a@x.org": {"whoami": 2}, "b@x.org": {"drive_read": 1}},
    }
    rows = usage.summarize(data, 7, today=dt.date(2026, 9, 27))
    assert rows["a@x.org"]["calls"] == 2 and rows["a@x.org"]["active_days"] == 1
    rows = usage.summarize(data, 30, today=dt.date(2026, 9, 27))
    assert rows["a@x.org"]["calls"] == 3 and rows["a@x.org"]["active_days"] == 2
    assert rows["a@x.org"]["last_seen"] == "2026-09-27"


def test_purge_removes_only_that_user(usage_path):
    usage.record_call("a@x.org", "whoami", ok=True)
    usage.record_call("b@x.org", "whoami", ok=True)
    assert usage.purge("A@x.org") == 1
    day = usage.load()[usage._today().isoformat()]
    assert list(day) == ["b@x.org"]
    assert usage.purge("a@x.org") == 0


def test_storage_error_never_breaks_the_call(tmp_path, monkeypatch):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    monkeypatch.setenv("CN_USAGE_FILE", str(blocker / "usage.json"))  # parent is a file
    usage.record_call("a@x.org", "whoami", ok=True)  # logs a warning, no raise


def test_corrupt_file_is_not_fatal(usage_path):
    usage_path.parent.mkdir(parents=True)
    usage_path.write_text("[1, 2]")
    usage.record_call("a@x.org", "whoami", ok=True)
    assert usage.load()[usage._today().isoformat()]["a@x.org"] == {"whoami": 1}


def test_quota_settle_feeds_ocr_pages(usage_path):
    quota.reset_for_tests()
    key = quota.reserve("a@x.org", 5)
    quota.settle(key, 5, 2)
    assert usage.load()[usage._today().isoformat()]["a@x.org"] == {"_ocr_pages": 2}


@pytest.mark.asyncio
async def test_middleware_counts_real_tool_calls(usage_path, monkeypatch):
    monkeypatch.setattr(usage, "_caller_email", lambda: "a@x.org")
    mcp = FastMCP("t")
    mcp.add_middleware(usage.UsageMiddleware())

    @mcp.tool
    def fine() -> str:
        return "ok"

    @mcp.tool
    def soft_error() -> str:
        return "Error: nope"

    @mcp.tool
    def boom() -> str:
        raise ToolError("bad")

    async with Client(mcp) as client:
        await client.call_tool("fine")
        await client.call_tool("soft_error")
        with pytest.raises(Exception):
            await client.call_tool("boom")
        await client.list_tools()  # not a tool call: not counted
    counters = usage.load()[usage._today().isoformat()]["a@x.org"]
    assert counters == {"fine": 1, "soft_error": 1, "boom": 1, "_errors": 2}


def test_server_registers_usage_inside_allowlist():
    from core.server import server
    from cn_extras.auth_provider import AllowlistMiddleware, register_middleware

    register_middleware()
    kinds = [type(m) for m in server.middleware]
    assert kinds.index(AllowlistMiddleware) < kinds.index(usage.UsageMiddleware)


def test_admin_usage_command(usage_path, capsys):
    usage.record_call("a@x.org", "drive_read", ok=True)
    usage.record_call("a@x.org", "drive_read", ok=True)
    usage.record_ocr_pages("a@x.org", 4)
    usage.record_call("b@x.org", "whoami", ok=False)
    assert admin.main(["usage", "--days", "7"]) == 0
    out = capsys.readouterr().out
    lines = [line for line in out.splitlines() if "@" in line]
    assert lines[0].startswith("a@x.org\t2\t0\t4\t1\t")
    assert lines[0].endswith("drive_read 2")
    assert lines[1].startswith("b@x.org\t1\t1\t0\t1\t")
    assert "-- 2 active user(s)" in out


def test_admin_usage_when_off(capsys):
    assert admin.main(["usage"]) == 2
    assert "off" in capsys.readouterr().out

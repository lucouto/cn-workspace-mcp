"""gmail_download_attachment and drive_download: parked bytes + one-time link."""

import hashlib
import logging
import re

import pytest
from starlette.testclient import TestClient

import cn_extras.drive_tools as dt
from cn_extras.drive_tools import ExportFailed, drive_download
from cn_extras.tools import gmail_download_attachment, gmail_read_attachment
from core.file_limits import FileTooLargeError
from core.server import server
from core.tool_registry import get_tool_components
from tests.cn_extras import fixtures as fx
from tests.cn_extras.test_drive_tools import _meta, drive  # noqa: F401 (fixture)
from tests.cn_extras.test_tools import _service, _text, _unwrap

async_test = pytest.mark.asyncio

download_attachment = _unwrap(gmail_download_attachment)
read_attachment = _unwrap(gmail_read_attachment)
download_drive = _unwrap(drive_download)

URL_RE = re.compile(r"^URL: (https://gws\.example\.org/download/([A-Za-z0-9_-]{43}))$", re.M)


@pytest.fixture(autouse=True)
def external_url(monkeypatch):
    from auth.oauth_config import reload_oauth_config

    monkeypatch.setenv("WORKSPACE_EXTERNAL_URL", "https://gws.example.org")
    reload_oauth_config()
    yield
    monkeypatch.delenv("WORKSPACE_EXTERNAL_URL")
    reload_oauth_config()


@pytest.fixture(scope="module")
def client():
    return TestClient(server.http_app())


def _link(text):
    m = URL_RE.search(text)
    assert m, text
    return m.group(1), m.group(2)


def test_tools_are_registered_read_only():
    tools = get_tool_components(server)
    for name in ("gmail_download_attachment", "drive_download"):
        assert tools[name].annotations.readOnlyHint is True


class TestGmailDownload:
    @async_test
    async def test_pdf_is_parked_and_served_once(self, client):
        pdf = fx.text_pdf("Rapport annuel")
        svc = _service(attachment_data=pdf)
        text = _text(await download_attachment(svc, "u@x.org", message_id="msg-1", part_id="1"))
        assert "File: rapport.pdf" in text and "Type: application/pdf" in text
        assert f"SHA-256: {hashlib.sha256(pdf).hexdigest()}" in text
        assert "single use" in text
        url, token = _link(text)
        assert f"curl -fSL -o 'rapport.pdf' '{url}'" in text
        r = client.get(f"/download/{token}")
        assert r.status_code == 200 and r.content == pdf
        assert r.headers["content-type"] == "application/pdf"
        assert client.get(f"/download/{token}").status_code == 404

    @async_test
    async def test_any_type_is_accepted(self, client):
        msg = fx.gmail_message(
            "m", [fx.gmail_part("1", "application/zip", "archive.zip", attachment_id="Z", size=4)]
        )
        text = _text(await download_attachment(_service(msg, b"PK\x03\x04"), "u@x.org", message_id="m", part_id="1"))
        _, token = _link(text)
        assert client.get(f"/download/{token}").content == b"PK\x03\x04"

    @async_test
    async def test_inline_data_part(self):
        text = _text(await download_attachment(_service(), "u@x.org", message_id="msg-1", part_id="2"))
        assert "File: liste.csv" in text and "Type: text/csv" in text

    @async_test
    async def test_lookup_error_and_too_large(self, monkeypatch):
        text = _text(await download_attachment(_service(), "u@x.org", message_id="msg-1"))
        assert text.startswith("Error:") and "part_id" in text
        monkeypatch.setenv("WORKSPACE_MCP_MAX_FILE_BYTES", "1000")
        svc = _service()
        text = _text(await download_attachment(svc, "u@x.org", message_id="msg-1", part_id="1"))
        assert "too large" in text
        svc.users().messages().attachments().get().execute.assert_not_called()

    @async_test
    async def test_buffer_full_is_a_clean_error(self, monkeypatch):
        monkeypatch.setenv("CN_DOWNLOAD_MAX_TOTAL_BYTES", "1")
        text = _text(await download_attachment(_service(attachment_data=b"xx"), "u@x.org", message_id="msg-1", part_id="1"))
        assert text.startswith("Error:") and "buffer is full" in text

    @async_test
    async def test_no_https_base_is_an_error_not_a_link(self, monkeypatch):
        from auth.oauth_config import reload_oauth_config

        monkeypatch.setenv("WORKSPACE_EXTERNAL_URL", "http://gws.example.org")
        monkeypatch.delenv("OAUTHLIB_INSECURE_TRANSPORT", raising=False)
        reload_oauth_config()
        text = _text(await download_attachment(_service(attachment_data=b"xx"), "u@x.org", message_id="msg-1", part_id="1"))
        assert text.startswith("Error:") and "http://" not in text

    @async_test
    async def test_read_attachment_points_to_download_for_unsupported_types(self):
        msg = fx.gmail_message(
            "m", [fx.gmail_part("1", "application/zip", "a.zip", attachment_id="Z", size=10)]
        )
        text = _text(await read_attachment(_service(msg, b"PK\x03\x04"), "u@x.org", message_id="m", part_id="1"))
        assert "Not readable" in text and "gmail_download_attachment" in text

    @async_test
    async def test_logs_never_contain_filename_or_token(self, caplog):
        caplog.set_level(logging.INFO)
        text = _text(await download_attachment(_service(attachment_data=b"data"), "u@x.org", message_id="msg-1", part_id="1"))
        _, token = _link(text)
        logged = " ".join(r.getMessage() for r in caplog.records)
        assert "rapport.pdf" not in logged and token not in logged


class TestDriveDownload:
    @async_test
    async def test_native_doc_defaults_to_docx(self, drive, client):  # noqa: F811
        drive.meta = _meta(dt.GOOGLE_DOC, name="Compte rendu")
        drive.exports = {dt.EXPORT_FORMATS["docx"][0]: b"PK docx bytes"}
        text = _text(await download_drive(None, "u@x.org", file_id="F1"))
        assert "File: Compte rendu.docx" in text
        assert drive.calls == [("export", dt.EXPORT_FORMATS["docx"][0])]
        _, token = _link(text)
        r = client.get(f"/download/{token}")
        assert r.content == b"PK docx bytes"
        assert r.headers["content-type"].startswith("application/vnd.openxmlformats")

    @async_test
    async def test_sheet_slides_drawing_defaults(self, drive):  # noqa: F811
        for mime, fmt in ((dt.GOOGLE_SHEET, "xlsx"), (dt.GOOGLE_SLIDES, "pptx"), (dt.GOOGLE_DRAWING, "png")):
            drive.meta = _meta(mime, name="X")
            drive.exports = {dt.EXPORT_FORMATS[fmt][0]: b"bytes"}
            text = _text(await download_drive(None, "u@x.org", file_id="F1"))
            assert f"File: X.{fmt}" in text

    @async_test
    async def test_explicit_export_format(self, drive):  # noqa: F811
        drive.meta = _meta(dt.GOOGLE_DOC, name="Doc.pdf")
        drive.exports = {"application/pdf": b"%PDF"}
        text = _text(await download_drive(None, "u@x.org", file_id="F1", export_format="pdf"))
        assert "File: Doc.pdf" in text and "Type: application/pdf" in text

    @async_test
    async def test_uploaded_file_as_is(self, drive):  # noqa: F811
        drive.meta = _meta("application/zip", name="photos.zip", size="3")
        drive.media = b"PK\x03\x04"
        text = _text(await download_drive(None, "u@x.org", file_id="F1", export_format="pdf"))
        assert "File: photos.zip" in text and "Type: application/zip" in text
        assert "export_format applies to Google-native files only" in text
        assert drive.calls == [("media", "F1")]

    @async_test
    async def test_folder_other_native_refusal_and_too_large(self, drive, monkeypatch):  # noqa: F811
        drive.meta = _meta(dt.GOOGLE_FOLDER, name="Dossier")
        assert "is a folder" in _text(await download_drive(None, "u@x.org", file_id="F1"))
        drive.meta = _meta("application/vnd.google-apps.form", name="Form")
        assert "Error:" in _text(await download_drive(None, "u@x.org", file_id="F1"))
        drive.meta = _meta(dt.GOOGLE_DOC, name="Big")
        drive.exports = {dt.EXPORT_FORMATS["docx"][0]: ExportFailed("exportSizeLimitExceeded")}
        text = _text(await download_drive(None, "u@x.org", file_id="F1"))
        assert "refused" in text and "10 MB" in text
        drive.exports = {dt.EXPORT_FORMATS["docx"][0]: FileTooLargeError("x", 1, 1)}
        assert "too large" in _text(await download_drive(None, "u@x.org", file_id="F1"))
        monkeypatch.setenv("WORKSPACE_MCP_MAX_FILE_BYTES", "10")
        drive.meta = _meta("application/zip", name="z.zip", size="999")
        assert "too large" in _text(await download_drive(None, "u@x.org", file_id="F1"))

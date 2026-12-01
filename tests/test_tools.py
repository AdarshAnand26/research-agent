"""Offline unit tests for tools, cache, and simulated failure hook."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest
import requests

from agent.cache import configure_cache
from agent.tools import TOOLS, call_tool, get_tool_descriptions
from agent.tools.base import (
    fail,
    ok,
    reset_simulated_failure,
    set_simulated_failure,
)
from agent.tools.calculator import calculate
from agent.tools.fetch import fetch_page
from agent.tools.search import web_search


@pytest.fixture(autouse=True)
def _clean_env_and_cache(tmp_path, monkeypatch):
    reset_simulated_failure()
    monkeypatch.delenv("SIMULATE_FAILURE", raising=False)
    configure_cache(enabled=False, cache_dir=tmp_path / "cache")
    yield
    reset_simulated_failure()


def test_ok_and_fail_shape():
    res_ok = ok({"x": 1})
    assert res_ok == {"ok": True, "data": {"x": 1}, "error": None, "retryable": False}

    res_fail = fail("boom", retryable=True)
    assert res_fail == {"ok": False, "data": None, "error": "boom", "retryable": True}


def test_calculator_valid_expressions():
    assert calculate("2 + 3 * 4")["data"]["result"] == 14
    assert calculate("(100 - 80) / 80 * 100")["data"]["result"] == 25.0
    assert calculate("-5 + 2 ** 3")["data"]["result"] == 3
    assert calculate("17 // 5")["data"]["result"] == 3
    assert calculate("17 % 5")["data"]["result"] == 2


@pytest.mark.parametrize(
    "expr",
    [
        "__import__('os').system('echo pwned')",
        "open('/etc/passwd').read()",
        "lambda x: x + 1",
        "True + 1",
        "'abc' + 'def'",
        "abs(-5)",
        "x + 1",
        "2 ** 5000",
        "",
    ],
)
def test_calculator_rejects_unsafe_inputs(expr):
    res = calculate(expr)
    assert res["ok"] is False
    assert res["retryable"] is False
    assert res["error"]


def test_calculator_division_by_zero():
    res = calculate("10 / 0")
    assert res["ok"] is False
    assert res["retryable"] is False
    assert "zero" in res["error"].lower()


def test_simulated_failure_fires_exactly_once():
    set_simulated_failure("calculate")
    first = calculate("1 + 1")
    assert first["ok"] is False
    assert first["retryable"] is True
    assert "simulated timeout" in first["error"].lower()

    second = calculate("1 + 1")
    assert second["ok"] is True
    assert second["data"]["result"] == 2


def test_simulated_failure_via_env_var(monkeypatch):
    monkeypatch.setenv("SIMULATE_FAILURE", "web_search")
    first = web_search("zomato competitors")
    assert first["ok"] is False
    assert first["retryable"] is True

    with patch("agent.tools.search.DDGS") as mock_ddgs:
        mock_ddgs.return_value.text.return_value = [
            {"title": "Swiggy", "href": "https://swiggy.com", "body": "Food delivery"}
        ]
        second = web_search("zomato competitors")
    assert second["ok"] is True
    assert len(second["data"]) == 1


def test_web_search_empty_results_is_retryable():
    with patch("agent.tools.search.DDGS") as mock_ddgs:
        mock_ddgs.return_value.text.return_value = []
        res = web_search("nonexistent_company_xyz_12345")
    assert res["ok"] is False
    assert res["retryable"] is True


def test_web_search_normalizes_results():
    with patch("agent.tools.search.DDGS") as mock_ddgs:
        mock_ddgs.return_value.text.return_value = [
            {"title": "Zomato Overview", "href": "https://example.com/zomato", "body": "Snippet text"},
        ]
        res = web_search("Zomato", max_results=3)
    assert res["ok"] is True
    assert res["data"] == [
        {"title": "Zomato Overview", "url": "https://example.com/zomato", "snippet": "Snippet text"}
    ]


def test_fetch_page_strips_boilerplate_and_extracts_text():
    html = """
    <html>
      <head><title>Competitor Report</title><style>body{color:red}</style></head>
      <body>
        <nav>Home | About | Login</nav>
        <script>console.log("secret");</script>
        <main><p>Zomato competes with Swiggy in Indian food delivery and quick commerce via Blinkit and Instamart across major metro cities.</p></main>
        <footer>Copyright 2026</footer>
      </body>
    </html>
    """
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.url = "https://example.com/report"
    mock_resp.headers = {"Content-Type": "text/html; charset=utf-8"}
    mock_resp.text = html

    with patch("agent.tools.fetch.requests.get", return_value=mock_resp):
        res = fetch_page("https://example.com/report")

    assert res["ok"] is True
    text = res["data"]["text"]
    assert "Zomato competes with Swiggy" in text
    assert "console.log" not in text
    assert "Copyright 2026" not in text
    assert "Home | About" not in text


def test_fetch_page_errors_and_retryable_flags():
    with patch("agent.tools.fetch.requests.get", side_effect=requests.Timeout("timed out")):
        res_timeout = fetch_page("https://example.com/slow")
    assert res_timeout["ok"] is False
    assert res_timeout["retryable"] is True

    resp_404 = MagicMock(status_code=404, headers={}, text="Not found")
    with patch("agent.tools.fetch.requests.get", return_value=resp_404):
        res_404 = fetch_page("https://example.com/missing")
    assert res_404["ok"] is False
    assert res_404["retryable"] is False

    resp_503 = MagicMock(status_code=503, headers={}, text="Unavailable")
    with patch("agent.tools.fetch.requests.get", return_value=resp_503):
        res_503 = fetch_page("https://example.com/busy")
    assert res_503["ok"] is False
    assert res_503["retryable"] is True

    resp_short = MagicMock(status_code=200, url="https://example.com/empty", headers={"Content-Type": "text/html"}, text="<p>Hi</p>")
    with patch("agent.tools.fetch.requests.get", return_value=resp_short):
        res_short = fetch_page("https://example.com/empty")
    assert res_short["ok"] is False
    assert res_short["retryable"] is False


def test_disk_cache_hits_when_enabled(tmp_path):
    configure_cache(enabled=True, cache_dir=tmp_path / "cache")
    with patch("agent.tools.search.DDGS") as mock_ddgs:
        mock_ddgs.return_value.text.return_value = [
            {"title": "Cached Hit", "href": "https://example.com/1", "body": "Body"}
        ]
        first = web_search("cached query", use_cache=True)
        second = web_search("cached query", use_cache=True)

    assert first["ok"] is True
    assert second["ok"] is True
    assert mock_ddgs.return_value.text.call_count == 1


def test_tool_registry_and_dispatcher():
    assert set(TOOLS.keys()) == {"web_search", "fetch_page", "calculate"}
    desc = get_tool_descriptions()
    assert "web_search" in desc and "fetch_page" in desc and "calculate" in desc and "llm_synthesize" in desc

    bad = call_tool("nonexistent", {})
    assert bad["ok"] is False
    assert bad["retryable"] is False

    missing = call_tool("calculate", {})
    assert missing["ok"] is False
    assert "missing required argument" in missing["error"].lower()


def _make_searchable_pdf_bytes(text: str) -> bytes:
    import io
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    writer = PdfWriter()
    page = writer.add_blank_page(612, 792)
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)})}
    )
    stream = DecodedStreamObject()
    escaped = text.replace("(", "\\(").replace(")", "\\)")
    stream.set_data(f"BT /F1 12 Tf 72 720 Td ({escaped}) Tj ET".encode("latin-1"))
    page[NameObject("/Contents")] = writer._add_object(stream)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def test_fetch_page_extracts_searchable_pdf_and_truncates_to_max_chars():
    pdf_text = (
        "Eternal Limited formerly Zomato reported annual revenue of 20243 crore in FY26 "
        "driven by Blinkit quick commerce expansion and food delivery margin improvements across India."
    )
    pdf_bytes = _make_searchable_pdf_bytes(pdf_text)

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.url = "https://www.bseindia.com/xml-data/corpfiling/AttachLive/report.pdf"
    mock_resp.headers = {"Content-Type": "application/pdf"}
    mock_resp.content = pdf_bytes

    with patch("agent.tools.fetch.requests.get", return_value=mock_resp):
        res = fetch_page("https://www.bseindia.com/xml-data/corpfiling/AttachLive/report.pdf", max_chars=200)

    assert res["ok"] is True
    assert "Eternal Limited formerly Zomato" in res["data"]["text"]
    assert "20243" in res["data"]["text"]
    assert len(res["data"]["text"]) <= 203  # max_chars=200 + "..."


def test_fetch_page_rejects_encrypted_and_scanned_pdfs():
    import io
    from pypdf import PdfWriter

    # Encrypted PDF
    enc_writer = PdfWriter()
    enc_writer.add_blank_page(612, 792)
    enc_writer.encrypt("secret")
    enc_buf = io.BytesIO()
    enc_writer.write(enc_buf)

    mock_enc = MagicMock(
        status_code=200,
        url="https://example.com/locked.pdf",
        headers={"Content-Type": "application/octet-stream"},
        content=enc_buf.getvalue(),
    )
    with patch("agent.tools.fetch.requests.get", return_value=mock_enc):
        res_enc = fetch_page("https://example.com/locked.pdf")
    assert res_enc["ok"] is False
    assert res_enc["retryable"] is False
    assert "encrypted" in res_enc["error"].lower()

    # Scanned / blank PDF (no extractable text)
    scan_writer = PdfWriter()
    scan_writer.add_blank_page(612, 792)
    scan_buf = io.BytesIO()
    scan_writer.write(scan_buf)

    mock_scan = MagicMock(
        status_code=200,
        url="https://example.com/scanned.pdf",
        headers={"Content-Type": "application/pdf"},
        content=scan_buf.getvalue(),
    )
    with patch("agent.tools.fetch.requests.get", return_value=mock_scan):
        res_scan = fetch_page("https://example.com/scanned.pdf")
    assert res_scan["ok"] is False
    assert res_scan["retryable"] is False
    assert "scanned" in res_scan["error"].lower() or "insufficient text" in res_scan["error"].lower()

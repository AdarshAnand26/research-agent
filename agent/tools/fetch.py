"""Web page and PDF fetcher using requests, BeautifulSoup, and pypdf."""

from __future__ import annotations

import io
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup
from pypdf import PdfReader

from agent.cache import get_cache
from agent.tools.base import fail, ok, trigger_simulated_failure_if_armed


DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)
MIN_USEFUL_TEXT_CHARS = 100


def _clean_html(html: str, max_chars: int) -> tuple[str, str]:
    """Strip boilerplate tags and extract page title and normalized text."""
    soup = BeautifulSoup(html, "html.parser")
    title = soup.title.get_text(" ", strip=True) if soup.title else ""

    for tag_name in ("script", "style", "nav", "footer", "noscript"):
        for tag in soup.find_all(tag_name):
            tag.decompose()

    text = soup.get_text(separator=" ", strip=True)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > max_chars:
        text = text[:max_chars].rstrip() + "..."
    return title, text


def _extract_pdf_text(raw_bytes: bytes, url: str, max_chars: int) -> tuple[str | None, str | None, str | None]:
    """Extract cleaned text from PDF bytes. Returns (title, text, error)."""
    if not raw_bytes:
        return None, None, f"Empty PDF payload from {url}"

    try:
        reader = PdfReader(io.BytesIO(raw_bytes))
    except Exception as exc:
        return None, None, f"Failed to parse PDF from {url}: {type(exc).__name__}: {exc}"

    if reader.is_encrypted:
        return None, None, f"Encrypted PDF cannot be extracted without a password: {url}"

    page_texts: list[str] = []
    for page in reader.pages:
        try:
            extracted = page.extract_text() or ""
        except Exception:
            extracted = ""
        if extracted.strip():
            page_texts.append(extracted)

    text = re.sub(r"\s+", " ", " ".join(page_texts)).strip()
    if len(text) < MIN_USEFUL_TEXT_CHARS:
        return (
            None,
            None,
            f"Scanned or image-only PDF yielded insufficient text ({len(text)} chars) from {url}",
        )

    if len(text) > max_chars:
        text = text[:max_chars].rstrip() + "..."

    meta_title = ""
    try:
        if reader.metadata and getattr(reader.metadata, "title", None):
            meta_title = str(reader.metadata.title).strip()
    except Exception:
        meta_title = ""

    fallback_title = Path(urlparse(url).path).name or url
    return meta_title or fallback_title, text, None


def _is_pdf_response(url: str, final_url: str, content_type: str) -> bool:
    """Detect whether the fetched response should be parsed as a PDF."""
    if "pdf" in content_type:
        return True
    if "text/html" in content_type or "xhtml" in content_type:
        return False
    orig_path = urlparse(url).path.lower()
    dest_path = urlparse(final_url).path.lower()
    return orig_path.endswith(".pdf") or dest_path.endswith(".pdf")


def fetch_page(url: str, max_chars: int = 4000, use_cache: bool = True) -> dict[str, Any]:
    """Fetch an HTTP(S) web page or PDF and extract cleaned main text.

    Args:
        url: HTTP or HTTPS URL to fetch.
        max_chars: Maximum characters of cleaned text to return.
        use_cache: Whether to read/write the on-disk cache.

    Returns:
        Uniform tool result dict with {url, title, text, char_count}.
    """
    try:
        trigger_simulated_failure_if_armed("fetch_page")

        if not isinstance(url, str) or not url.strip():
            return fail("URL must be a non-empty string.", retryable=False)

        clean_url = url.strip()
        parsed = urlparse(clean_url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            return fail(f"Invalid HTTP(S) URL: {clean_url}", retryable=False)

        try:
            char_limit = max(200, min(int(max_chars), 20000))
        except (TypeError, ValueError):
            char_limit = 4000

        cache = get_cache()
        cache_key = {"url": clean_url, "max_chars": char_limit}
        if use_cache:
            cached = cache.get("fetch_page", cache_key)
            if isinstance(cached, dict) and cached.get("text"):
                return ok(cached)

        response = requests.get(
            clean_url,
            timeout=10,
            headers={
                "User-Agent": DEFAULT_USER_AGENT,
                "Accept": "text/html,application/xhtml+xml,application/pdf,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.9",
            },
        )

        status = response.status_code
        if status == 429 or 500 <= status < 600:
            return fail(f"HTTP {status} fetching {clean_url}", retryable=True)
        if status >= 400:
            return fail(f"HTTP {status} fetching {clean_url}", retryable=False)

        final_url = str(getattr(response, "url", None) or clean_url)
        content_type = response.headers.get("Content-Type", "").lower()

        if _is_pdf_response(clean_url, final_url, content_type):
            title, text, pdf_err = _extract_pdf_text(response.content, final_url, max_chars=char_limit)
            if pdf_err or not text:
                return fail(pdf_err or f"Failed to extract PDF text from {final_url}", retryable=False)
        else:
            if "octet-stream" in content_type or "image/" in content_type or "video/" in content_type:
                return fail(f"Unsupported non-HTML content type '{content_type}' at {clean_url}", retryable=False)

            title, text = _clean_html(response.text, max_chars=char_limit)
            if len(text) < MIN_USEFUL_TEXT_CHARS:
                return fail(
                    f"Extracted text too short ({len(text)} chars) from {clean_url}",
                    retryable=False,
                )

        payload = {
            "url": final_url,
            "title": title or "",
            "text": text,
            "char_count": len(text),
        }

        if use_cache:
            cache.set("fetch_page", cache_key, payload)

        return ok(payload)
    except TimeoutError as exc:
        return fail(str(exc), retryable=True)
    except requests.Timeout as exc:
        return fail(f"Timeout fetching {url}: {exc}", retryable=True)
    except requests.ConnectionError as exc:
        return fail(f"Connection error fetching {url}: {exc}", retryable=True)
    except requests.RequestException as exc:
        return fail(f"Request error fetching {url}: {exc}", retryable=False)
    except Exception as exc:
        return fail(f"Unexpected error fetching {url}: {type(exc).__name__}: {exc}", retryable=False)

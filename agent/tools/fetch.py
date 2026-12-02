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
from agent.config import (
    DEFAULT_FETCH_MAX_CHARS,
    DEFAULT_USER_AGENT,
    FETCH_TIMEOUT_S,
    MAX_FETCH_MAX_CHARS,
    MIN_FETCH_MAX_CHARS,
    MIN_USEFUL_TEXT_CHARS,
)
from agent.tools.base import fail, ok, trigger_simulated_failure_if_armed


def _clean_html(html, max_chars):
    soup = BeautifulSoup(html, "html.parser")
    title = soup.title.get_text(" ", strip=True) if soup.title else ""

    for tag_name in ("script", "style", "nav", "footer", "noscript"):
        for tag in soup.find_all(tag_name):
            tag.decompose()

    text = re.sub(r"\s+", " ", soup.get_text(separator=" ", strip=True)).strip()
    if len(text) > max_chars:
        text = text[:max_chars].rstrip() + "..."
    return title, text


def _extract_pdf_text(raw_bytes, url, max_chars):
    if not raw_bytes:
        return None, None, f"Empty PDF payload from {url}"

    try:
        reader = PdfReader(io.BytesIO(raw_bytes))
    except Exception as exc:
        return None, None, f"Failed to parse PDF from {url}: {type(exc).__name__}: {exc}"

    if reader.is_encrypted:
        return None, None, f"Encrypted PDF cannot be extracted without a password: {url}"

    page_texts = []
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


def _is_pdf_response(url, final_url, content_type):
    if "pdf" in content_type:
        return True
    if "text/html" in content_type or "xhtml" in content_type:
        return False
    return urlparse(url).path.lower().endswith(".pdf") or urlparse(final_url).path.lower().endswith(".pdf")


def _clamp_max_chars(max_chars):
    try:
        return max(MIN_FETCH_MAX_CHARS, min(int(max_chars), MAX_FETCH_MAX_CHARS))
    except (TypeError, ValueError):
        return DEFAULT_FETCH_MAX_CHARS


def _parse_response_body(response, clean_url, char_limit):
    final_url = str(getattr(response, "url", None) or clean_url)
    content_type = response.headers.get("Content-Type", "").lower()

    if _is_pdf_response(clean_url, final_url, content_type):
        title, text, pdf_err = _extract_pdf_text(response.content, final_url, max_chars=char_limit)
        if pdf_err or not text:
            return None, fail(pdf_err or f"Failed to extract PDF text from {final_url}", retryable=False)
        return (final_url, title or "", text), None

    if "octet-stream" in content_type or "image/" in content_type or "video/" in content_type:
        return None, fail(f"Unsupported non-HTML content type '{content_type}' at {clean_url}", retryable=False)

    title, text = _clean_html(response.text, max_chars=char_limit)
    if len(text) < MIN_USEFUL_TEXT_CHARS:
        return None, fail(f"Extracted text too short ({len(text)} chars) from {clean_url}", retryable=False)
    return (final_url, title, text), None


def fetch_page(
    url: str,
    max_chars: int = DEFAULT_FETCH_MAX_CHARS,
    use_cache: bool = True,
) -> dict[str, Any]:
    """Fetch an HTTP(S) web page or PDF and extract cleaned main text."""
    try:
        trigger_simulated_failure_if_armed("fetch_page")

        if not isinstance(url, str) or not url.strip():
            return fail("URL must be a non-empty string.", retryable=False)

        clean_url = url.strip()
        parsed = urlparse(clean_url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            return fail(f"Invalid HTTP(S) URL: {clean_url}", retryable=False)

        char_limit = _clamp_max_chars(max_chars)
        cache = get_cache()
        cache_key = {"url": clean_url, "max_chars": char_limit}
        if use_cache:
            cached = cache.get("fetch_page", cache_key)
            if isinstance(cached, dict) and cached.get("text"):
                return ok(cached)

        response = requests.get(
            clean_url,
            timeout=FETCH_TIMEOUT_S,
            headers={
                "User-Agent": DEFAULT_USER_AGENT,
                "Accept": "text/html,application/xhtml+xml,application/pdf,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.9",
            },
        )
        if response.status_code == 429 or 500 <= response.status_code < 600:
            return fail(f"HTTP {response.status_code} fetching {clean_url}", retryable=True)
        if response.status_code >= 400:
            return fail(f"HTTP {response.status_code} fetching {clean_url}", retryable=False)

        parsed_body, err_result = _parse_response_body(response, clean_url, char_limit)
        if err_result is not None:
            return err_result

        final_url, title, text = parsed_body
        payload = {"url": final_url, "title": title, "text": text, "char_count": len(text)}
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

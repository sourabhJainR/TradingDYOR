from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
import hashlib
import ipaddress
import socket
from typing import Any
from urllib.parse import urlparse

import requests

MAX_SOURCE_BYTES = 1_000_000
MAX_SOURCE_URLS = 8
DEFAULT_TIMEOUT = 5.0
_BLOCKED_TAGS = {"script", "style", "nav", "footer", "header", "aside", "noscript", "svg"}


class _ArticleText(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.skip = 0
        self.capture = 0
        self.parts: list[str] = []
        self.in_title = False
        self.title: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if tag in _BLOCKED_TAGS:
            self.skip += 1
        elif tag in {"article", "main", "p"}:
            self.capture += 1
        elif tag == "title":
            self.in_title = True

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in _BLOCKED_TAGS and self.skip:
            self.skip -= 1
        elif tag in {"article", "main", "p"} and self.capture:
            self.capture -= 1
        elif tag == "title":
            self.in_title = False

    def handle_data(self, data: str) -> None:
        value = " ".join(data.split())
        if not value:
            return
        if self.in_title:
            self.title.append(value)
        if self.capture and not self.skip:
            self.parts.append(value)


def _public_host(host: str) -> tuple[bool, str | None]:
    if not host or host.lower() in {"localhost", "localhost.localdomain"}:
        return False, "host_not_public"
    try:
        literal = ipaddress.ip_address(host)
        return (literal.is_global, None if literal.is_global else "host_not_public")
    except ValueError:
        pass
    try:
        addresses = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except OSError:
        return False, "dns_unavailable"
    resolved = {item[4][0].split("%", 1)[0] for item in addresses}
    if not resolved or any(not ipaddress.ip_address(address).is_global for address in resolved):
        return False, "host_not_public"
    return True, None


def _validated_url(url: str) -> tuple[str | None, str | None]:
    if not isinstance(url, str) or len(url) > 2048:
        return None, "invalid_url"
    try:
        parsed = urlparse(url.strip())
    except ValueError:
        return None, "invalid_url"
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        return None, "https_url_required"
    allowed, reason = _public_host(parsed.hostname)
    if not allowed:
        return None, reason
    return url.strip(), None


def verify_article_source(
    url: str,
    *,
    session: Any = requests,
    timeout: float = DEFAULT_TIMEOUT,
    max_bytes: int = MAX_SOURCE_BYTES,
) -> dict[str, Any]:
    """Verify a publisher URL and hash extracted article text without retaining its body."""
    safe_url, reason = _validated_url(url)
    if reason:
        return {"url": url, "status": "rejected", "reason": reason, "content_hash": None}
    bounded_timeout = max(0.5, min(float(timeout), DEFAULT_TIMEOUT))
    bounded_bytes = max(1024, min(int(max_bytes), MAX_SOURCE_BYTES))
    try:
        response = session.get(
            safe_url, timeout=bounded_timeout, allow_redirects=False, stream=True,
            headers={"User-Agent": "TradingDYOR/1.0 research evidence verifier"},
        )
        try:
            status_code = int(response.status_code)
            if 300 <= status_code < 400:
                return {"url": safe_url, "status": "redirect_pending",
                        "http_status": status_code, "content_hash": None}
            response.raise_for_status()
            content_type = str(response.headers.get("Content-Type", "")).lower()
            if "html" not in content_type and "xhtml" not in content_type:
                return {"url": safe_url, "status": "metadata_only",
                        "http_status": status_code, "content_hash": None,
                        "reason": "publisher response is not HTML"}
            chunks: list[bytes] = []
            total = 0
            for chunk in response.iter_content(chunk_size=32768):
                if not chunk:
                    continue
                total += len(chunk)
                if total > bounded_bytes:
                    return {"url": safe_url, "status": "metadata_only",
                            "http_status": status_code, "content_hash": None,
                            "reason": "response exceeded verification size limit"}
                chunks.append(chunk)
            parser = _ArticleText()
            parser.feed(b"".join(chunks).decode("utf-8", errors="replace"))
            text = " ".join(parser.parts)
            if len(text) < 400:
                return {"url": safe_url, "status": "metadata_only",
                        "http_status": status_code, "content_hash": None,
                        "title": " ".join(parser.title)[:300],
                        "reason": "insufficient accessible article text"}
            digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
            return {
                "url": safe_url, "status": "verified_content", "http_status": status_code,
                "title": " ".join(parser.title)[:300], "content_hash": digest,
                "content_hash_scope": "extracted_article_text",
                "extracted_characters": len(text), "body_retained": False,
            }
        finally:
            close = getattr(response, "close", None)
            if callable(close):
                close()
    except Exception as exc:
        return {"url": safe_url, "status": "unavailable",
                "reason": type(exc).__name__, "content_hash": None}


def _registrable_domain(host: str) -> str:
    labels = host.lower().removeprefix("www.").split(".")
    if len(labels) <= 2:
        return ".".join(labels)
    multi_part_suffixes = {"co.uk", "org.uk", "gov.uk", "ac.uk", "com.au", "net.au",
                           "co.in", "firm.in", "net.in", "org.in", "com.sg", "co.jp",
                           "co.nz", "com.br"}
    suffix = ".".join(labels[-2:])
    return ".".join(labels[-3:]) if suffix in multi_part_suffixes else suffix


def verify_sources(urls: list[str], *, session: Any = requests) -> dict[str, Any]:
    if not isinstance(urls, list):
        raise ValueError("sources must be a list of URLs")
    if len(urls) > MAX_SOURCE_URLS:
        raise ValueError(f"verify at most {MAX_SOURCE_URLS} sources per request")
    unique = list(dict.fromkeys(url.strip() for url in urls if isinstance(url, str) and url.strip()))
    if len(unique) != len(urls):
        raise ValueError("each source must be a non-empty URL string")
    with ThreadPoolExecutor(max_workers=min(4, max(1, len(unique)))) as pool:
        results = list(pool.map(lambda item: verify_article_source(item, session=session), unique))
    verified = [row for row in results if row["status"] == "verified_content"]
    domains = {
        _registrable_domain(urlparse(row["url"]).hostname)
        for row in verified
    }
    content_hashes = {row.get("content_hash") for row in verified if row.get("content_hash")}
    is_verified = len(verified) >= 2 and len(domains) >= 2 and len(content_hashes) >= 2
    return {
        "status": "verified" if is_verified else "insufficient_verification",
        "source_count": len(results), "verified_content_count": len(verified),
        "independent_verified_domains": len(domains),
        "unique_verified_content_hashes": len(content_hashes), "sources": results,
        "body_storage": "hash_only",
    }

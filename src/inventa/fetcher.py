"""SSRF-hardened datasheet downloader and local/Base64 payload loader."""

from __future__ import annotations

import base64
import ipaddress
import re
import socket
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urljoin, urlparse

import httpx

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "InventaDatasheetLibrary/1.0 (+https://modelcontextprotocol.io)"
)


@dataclass(slots=True, frozen=True)
class FetchedPayload:
    """Raw bytes and provenance metadata ready for CAS ingestion."""

    data: bytes
    filename: str
    mime_hint: str
    source_url: str


def validate_url_ssrf(url: str, *, allow_private: bool = False) -> str:
    """Validate URL scheme and verify all DNS-resolved IPs are public unless allow_private=True."""
    parsed = urlparse((url or "").strip())
    if parsed.scheme not in {"http", "https"}:
        raise ValueError(f"Unsupported URL scheme {parsed.scheme!r}; only http/https allowed.")
    if not parsed.hostname:
        raise ValueError("URL is missing a valid hostname.")

    if allow_private:
        return url.strip()

    host = parsed.hostname
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise ValueError(f"DNS resolution failed for {host!r}: {exc}") from exc

    if not infos:
        raise ValueError(f"No IP addresses resolved for {host!r}.")

    for info in infos:
        ip_str = str(info[4][0]).split("%")[0]
        ip_obj = ipaddress.ip_address(ip_str)
        if (
            ip_obj.is_private
            or ip_obj.is_loopback
            or ip_obj.is_link_local
            or ip_obj.is_multicast
            or ip_obj.is_reserved
            or ip_obj.is_unspecified
        ):
            raise ValueError(
                f"SSRF protection blocked non-public address {ip_str} for host {host!r}. "
                "Set INVENTA_ALLOW_PRIVATE_URLS=true only when fetching from trusted LAN hosts."
            )
    return url.strip()


def _extract_filename_from_response(url: str, headers: httpx.Headers) -> str:
    cd = headers.get("content-disposition", "")
    if cd:
        m = re.search(r'filename\*?=(?:UTF-8\'\')?"?([^";\r\n]+)"?', cd, re.IGNORECASE)
        if m:
            return Path(m.group(1).strip()).name
    parsed = urlparse(url)
    path_name = Path(parsed.path).name
    return path_name or "datasheet.pdf"


async def download_datasheet_url(
    url: str,
    *,
    max_bytes: int = 100 * 1024 * 1024,
    allow_private: bool = False,
    timeout_s: float = 45.0,
) -> FetchedPayload:
    """Download a datasheet URL with per-hop SSRF validation and streaming size enforcement."""
    current_url = validate_url_ssrf(url, allow_private=allow_private)
    max_redirects = 5

    async with httpx.AsyncClient(
        follow_redirects=False,
        timeout=httpx.Timeout(timeout_s, connect=12.0),
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/pdf,text/markdown,text/plain,application/octet-stream,*/*;q=0.8",
        },
    ) as client:
        for _ in range(max_redirects + 1):
            async with client.stream("GET", current_url) as resp:
                if resp.status_code in {301, 302, 303, 307, 308}:
                    loc = resp.headers.get("location", "").strip()
                    if not loc:
                        raise ValueError(
                            f"HTTP {resp.status_code} redirect missing Location header."
                        )
                    next_url = urljoin(current_url, loc)
                    current_url = validate_url_ssrf(next_url, allow_private=allow_private)
                    continue

                if resp.status_code >= 400:
                    raise ValueError(
                        f"Failed to download datasheet from {current_url}: HTTP {resp.status_code}."
                    )

                cl_header = resp.headers.get("content-length")
                if cl_header and cl_header.isdigit() and int(cl_header) > max_bytes:
                    raise ValueError(
                        f"Remote file ({cl_header} bytes) exceeds limit ({max_bytes} bytes)."
                    )

                chunks: list[bytes] = []
                total = 0
                async for chunk in resp.aiter_bytes(chunk_size=65536):
                    total += len(chunk)
                    if total > max_bytes:
                        raise ValueError(f"Download aborted: payload exceeded {max_bytes} bytes.")
                    chunks.append(chunk)

                data = b"".join(chunks)
                filename = _extract_filename_from_response(current_url, resp.headers)
                mime_hint = resp.headers.get("content-type", "")
                return FetchedPayload(
                    data=data,
                    filename=filename,
                    mime_hint=mime_hint,
                    source_url=current_url,
                )

        raise ValueError(f"Too many redirects (>{max_redirects}) while fetching {url}.")


def load_local_or_base64_payload(
    *,
    file_path: str = "",
    content_base64: str = "",
    filename: str = "",
    max_bytes: int = 100 * 1024 * 1024,
) -> FetchedPayload:
    """Load bytes from a local filesystem path or Base64 string."""
    if file_path.strip():
        resolved = Path(file_path.strip()).expanduser().resolve()
        if not resolved.is_file():
            raise ValueError(f"Local file not found: {resolved}")
        size = resolved.stat().st_size
        if size > max_bytes:
            raise ValueError(f"File {resolved.name} ({size} bytes) exceeds {max_bytes} bytes.")
        return FetchedPayload(
            data=resolved.read_bytes(),
            filename=filename.strip() or resolved.name,
            mime_hint="",
            source_url="",
        )

    if content_base64.strip():
        raw_b64 = content_base64.strip()
        if "," in raw_b64 and raw_b64.lower().startswith("data:"):
            raw_b64 = raw_b64.split(",", 1)[1]
        data = base64.b64decode(raw_b64, validate=False)
        if len(data) > max_bytes:
            raise ValueError(f"Decoded payload ({len(data)} bytes) exceeds {max_bytes} bytes.")
        return FetchedPayload(
            data=data,
            filename=filename.strip() or "datasheet.pdf",
            mime_hint="",
            source_url="",
        )

    raise ValueError("Provide one of source_url, file_path, or content_base64.")

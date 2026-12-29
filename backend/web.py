"""Downloads pages from links the user gives. This server stands inside a home network, so it
refuses to visit anything that is not on the public internet."""

import ipaddress
import socket
from urllib.parse import urljoin, urlsplit

import httpx2 as httpx

MAX_REDIRECTS = 6
_HEADERS = {
    "user-agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/142.0 Safari/537.36",
    "accept-language": "nl,en;q=0.8",
}


class FetchError(Exception):
    pass


def check_public(url: str) -> None:
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        raise FetchError("bad_link") from None
    if parts.scheme not in ("http", "https") or not parts.hostname or port not in (None, 80, 443):
        raise FetchError("bad_link")
    try:
        found = socket.getaddrinfo(parts.hostname, None, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        raise FetchError("not_reachable") from None
    if any(not ipaddress.ip_address(a[4][0].split("%")[0]).is_global for a in found):
        raise FetchError("bad_link")


def download(url: str, max_bytes: int = 6_000_000) -> tuple[str, bytes, str]:
    """The final address, the content, and its type."""
    with httpx.Client(timeout=25, headers=_HEADERS, follow_redirects=False) as client:
        for _ in range(MAX_REDIRECTS):
            check_public(url)
            try:
                with client.stream("GET", url) as response:
                    if response.is_redirect:
                        url = urljoin(url, response.headers.get("location", ""))
                        continue
                    if response.status_code >= 400:
                        raise FetchError("page_refused")
                    data = bytearray()
                    for chunk in response.iter_bytes():
                        data += chunk
                        if len(data) > max_bytes:
                            raise FetchError("page_too_large")
                    return url, bytes(data), response.headers.get("content-type", "")
            except httpx.HTTPError:
                raise FetchError("not_reachable") from None
    raise FetchError("not_reachable")

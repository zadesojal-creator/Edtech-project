import ipaddress
import socket
from urllib.parse import urlparse, urlunparse
import httpx

BLOCKED_HOSTNAMES = {
    "localhost",
    "localhost.localdomain",
    "ip6-localhost",
    "ip6-loopback",
    "metadata.google.internal",
    "metadata.goog",
    "169.254.169.254",
}

BLOCKED_SUFFIXES = (".local", ".internal", ".localhost", ".arpa")


class UnsafeURLError(ValueError):
    """Raised when a URL fails format validation or SSRF safety checks."""


def _is_public_ip(ip_str: str) -> bool:
    try:
        ip_obj = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    return not (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    )


def validate_and_normalize_url(raw_url: str, resolve_dns: bool = False) -> str:
    """
    Validate URL syntax, enforce http/https, reject embedded credentials,
    block private/loopback/metadata hosts, and optionally verify DNS resolution.
    """
    if not raw_url or not isinstance(raw_url, str):
        raise UnsafeURLError("URL must be a non-empty string.")

    cleaned = raw_url.strip()
    if len(cleaned) > 2048:
        raise UnsafeURLError("URL exceeds maximum allowed length (2048 characters).")

    if "://" not in cleaned:
        raise UnsafeURLError("URL must include http:// or https:// scheme.")

    parsed = urlparse(cleaned)
    scheme = parsed.scheme.lower()
    if scheme not in ("http", "https"):
        raise UnsafeURLError("Only http and https URLs are permitted.")

    if parsed.username or parsed.password:
        raise UnsafeURLError("URLs with embedded credentials are not permitted.")

    hostname = (parsed.hostname or "").strip().lower().rstrip(".")
    if not hostname:
        raise UnsafeURLError("URL does not contain a valid hostname.")

    if hostname in BLOCKED_HOSTNAMES or any(hostname.endswith(s) for s in BLOCKED_SUFFIXES):
        raise UnsafeURLError(f"Hostname '{hostname}' is restricted for security reasons.")

    # Direct IP literal check
    ip_obj = None
    try:
        ip_obj = ipaddress.ip_address(hostname)
    except ValueError:
        ip_obj = None

    if ip_obj is not None:
        if not _is_public_ip(hostname):
            raise UnsafeURLError(f"Non-public IP address '{hostname}' is not permitted.")
    else:
        # Not an IP literal; require at least one dot in public domain names
        if "." not in hostname:
            raise UnsafeURLError(f"Hostname '{hostname}' must be a valid public domain name.")

    if resolve_dns:
        verify_hostname_resolves_publicly(hostname)

    # Normalize scheme & hostname casing, preserve path, strip fragment
    port_part = f":{parsed.port}" if parsed.port else ""
    netloc = f"{hostname}{port_part}"
    path = parsed.path or ""
    if path != "/" and path.endswith("/"):
        path = path.rstrip("/")
    return urlunparse((scheme, netloc, path, "", parsed.query, ""))


def verify_hostname_resolves_publicly(hostname: str) -> None:
    """Resolve hostname via DNS and ensure every returned address is public."""
    try:
        addr_infos = socket.getaddrinfo(hostname, None, proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        raise UnsafeURLError(f"Could not resolve hostname '{hostname}'.") from exc

    if not addr_infos:
        raise UnsafeURLError(f"Hostname '{hostname}' did not resolve to any address.")

    for info in addr_infos:
        ip_str = info[4][0]
        if not _is_public_ip(ip_str):
            raise UnsafeURLError(
                f"Hostname '{hostname}' resolved to restricted non-public IP '{ip_str}'."
            )


async def safe_http_get(
    client: httpx.AsyncClient,
    url: str,
    headers: dict[str, str] | None = None,
    params: dict | None = None,
    max_bytes: int = 2_097_152,
    max_redirects: int = 3,
    resolve_dns: bool = True,
) -> httpx.Response:
    """
    Perform an SSRF-safe GET request:
    - validates initial URL and every redirect target
    - enforces max response size
    """
    current_url = validate_and_normalize_url(url, resolve_dns=resolve_dns)
    for _ in range(max_redirects + 1):
        resp = await client.get(
            current_url,
            headers=headers,
            params=params,
            follow_redirects=False,
        )
        if resp.is_redirect and resp.headers.get("location"):
            next_raw = str(httpx.URL(current_url).join(resp.headers["location"]))
            current_url = validate_and_normalize_url(next_raw, resolve_dns=resolve_dns)
            params = None  # params already applied on first hop
            continue

        content_length = resp.headers.get("content-length")
        if content_length and content_length.isdigit() and int(content_length) > max_bytes:
            raise ValueError(f"Response size ({content_length} bytes) exceeds limit ({max_bytes} bytes).")

        if len(resp.content) > max_bytes:
            raise ValueError(f"Response body exceeds limit ({max_bytes} bytes).")

        return resp

    raise ValueError("Too many redirects encountered while fetching URL.")

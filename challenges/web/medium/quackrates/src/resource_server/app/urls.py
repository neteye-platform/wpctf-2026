"""Reconstruct the public request URL from forwarding headers.

`headers` is any mapping with lowercase keys (Starlette Headers, plain dict,
...), so this module stays dependency-free and unit-testable.
"""
from __future__ import annotations


def _first(header_value: str | None) -> str:
    # X-Forwarded-* may be a proxy chain: "a, b" — the client-facing value is first.
    return header_value.split(",")[0].strip() if header_value else ""


def forwarded_proto(headers) -> str:
    """Public scheme: X-Forwarded-Proto, else 'https' (the public listener is TLS)."""
    proto = _first(headers.get("x-forwarded-proto")).lower()
    return proto or "https"


def forwarded_host_with_port(headers) -> str:
    """Public host[:port] — X-Forwarded-Host preferred, Host as fallback."""
    host = _first(headers.get("x-forwarded-host")) or _first(headers.get("host"))
    return host.strip().lower().rstrip(".")


def routing_host(headers) -> str:
    """Bare hostname (port stripped) used to pick rates vs flag handler (C5)."""
    host = forwarded_host_with_port(headers)
    if host.startswith("["):  # IPv6 literal
        end = host.find("]")
        return host[: end + 1] if end > 0 else host
    return host.split(":", 1)[0]


def normalize_origin(origin: str) -> str:
    """'https://app.ctf.quack' / 'APP.ctf.quack:443' -> 'app.ctf.quack'."""
    value = origin.strip().lower()
    if "://" in value:
        value = value.split("://", 1)[1]
    value = value.split("/", 1)[0].rstrip(".")
    if value.startswith("["):
        return value
    return value.split(":", 1)[0]


def public_url(headers, target: str, default_proto: str = "https",
               host_override: str | None = None) -> str:
    """Reconstruct the public request URL from forwarded headers.

    `target` is the raw request target; query and fragment are STRIPPED per
    RFC 9449 §11.2 before comparison. Scheme/host come from X-Forwarded-Proto
    / X-Forwarded-Host (fallback Host); a default port for the scheme is
    removed so the URL matches what a browser normalizes before signing.

    When `host_override` is given, host and scheme are PINNED to that trusted
    origin over https: the caller already knows the route's public origin, so
    the security-sensitive htu never trusts client-influenceable
    X-Forwarded-Host.
    """
    if host_override:
        scheme = default_proto
        host = host_override
    else:
        scheme = forwarded_proto(headers) or default_proto
        host = forwarded_host_with_port(headers)
    if not host:
        raise ValueError("no Host / X-Forwarded-Host header available")

    # Strip default port for the scheme (browsers do the same when deriving htu).
    # Only :443: the public listener is HTTPS-only, so no :80 case exists.
    if scheme == "https" and host.endswith(":443"):
        host = host[: -len(":443")]

    path = target.split("#", 1)[0].split("?", 1)[0]
    if not path.startswith("/"):
        path = "/" + path

    return f"{scheme}://{host}{path}"

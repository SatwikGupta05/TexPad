"""Server-side URL validation for user-supplied local model tunnels."""

from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlparse


class TunnelURLValidationError(ValueError):
    """Raised when a local model tunnel URL fails HTTPS or SSRF checks."""


_BLOCKED_HOSTNAMES = {
    "localhost",
    "localhost.localdomain",
    "ip6-localhost",
    "ip6-loopback",
    "0.0.0.0",
}


def _is_disallowed_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def validate_tunnel_url(raw_url: str, resolve_dns: bool = True) -> str:
    """Validate an https:// tunnel URL and block localhost or private IP ranges."""
    cleaned = raw_url.strip()
    if not cleaned:
        raise TunnelURLValidationError("Tunnel URL cannot be empty.")

    parsed = urlparse(cleaned)
    if parsed.scheme.lower() != "https":
        raise TunnelURLValidationError(
            "Tunnel URL must use https:// (plain http:// is not allowed)."
        )

    if parsed.username or parsed.password:
        raise TunnelURLValidationError("Embedded credentials in URL are not allowed.")

    hostname = (parsed.hostname or "").strip().lower().rstrip(".")
    if not hostname:
        raise TunnelURLValidationError("Tunnel URL must include a valid hostname.")

    if (
        hostname in _BLOCKED_HOSTNAMES
        or hostname.endswith(".localhost")
        or hostname.endswith(".local")
        or hostname.endswith(".internal")
    ):
        raise TunnelURLValidationError(
            "Localhost and internal hostnames are not allowed."
        )

    # Check literal IP address first
    try:
        ip_obj = ipaddress.ip_address(hostname)
    except ValueError:
        ip_obj = None

    if ip_obj is not None:
        if _is_disallowed_ip(ip_obj):
            raise TunnelURLValidationError(
                "Private, loopback, and link-local IP addresses are not allowed."
            )
    elif resolve_dns:
        try:
            addr_info = socket.getaddrinfo(hostname, parsed.port or 443, type=socket.SOCK_STREAM)
        except socket.gaierror as exc:
            raise TunnelURLValidationError(
                f"Could not resolve hostname '{hostname}'."
            ) from exc

        for entry in addr_info:
            sockaddr = entry[4]
            if not sockaddr:
                continue
            resolved_ip_str = sockaddr[0].split("%")[0]
            try:
                resolved_ip = ipaddress.ip_address(resolved_ip_str)
            except ValueError:
                continue
            if _is_disallowed_ip(resolved_ip):
                raise TunnelURLValidationError(
                    "Tunnel hostname resolves to a private or loopback IP address."
                )

    port_part = f":{parsed.port}" if parsed.port else ""
    base_path = parsed.path.rstrip("/")
    return f"https://{hostname}{port_part}{base_path}"

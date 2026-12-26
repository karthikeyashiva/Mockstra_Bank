"""Production Domain, DNS, TLS/SSL, Redirect, Header & Mixed-Content Verifier for Mockstra Bank."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import re
import socket
import ssl
import sys
from typing import Any
from urllib.parse import urljoin, urlparse

import requests

REQUIRED_SECURITY_HEADERS = {
    "strict-transport-security": "HSTS",
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
    "referrer-policy": "Referrer-Policy",
}
_MIXED_CONTENT_RE = re.compile(r"""(?:src|href|action)=["']http://[^"'\s>]+["']""", re.IGNORECASE)


def resolve_domain_ips(hostname: str) -> dict[str, list[str]]:
    """Resolve IPv4 (A) and IPv6 (AAAA) DNS records cleanly using socket.getaddrinfo."""
    ipv4: list[str] = []
    ipv6: list[str] = []
    for family, _, _, _, sockaddr in socket.getaddrinfo(hostname, None):
        ip = str(sockaddr[0])
        if family == socket.AF_INET and ip not in ipv4:
            ipv4.append(ip)
        elif family == socket.AF_INET6 and ip not in ipv6:
            ipv6.append(ip)
    return {"ipv4": ipv4, "ipv6": ipv6}


def inspect_tls_certificate(
    hostname: str,
    port: int = 443,
    *,
    cafile: str | None = None,
    timeout: float = 8.0,
) -> dict[str, Any]:
    """Verify valid SSL/TLS handshake, SNI hostname matching, cipher protocol, and certificate expiry."""
    ctx = ssl.create_default_context(cafile=cafile)
    ctx.check_hostname = True
    ctx.verify_mode = ssl.CERT_REQUIRED
    with socket.create_connection((hostname, port), timeout=timeout) as sock:
        with ctx.wrap_socket(sock, server_hostname=hostname) as tls_sock:
            cert = tls_sock.getpeercert() or {}
            protocol = tls_sock.version() or "unknown"

    not_after_raw = str(cert.get("notAfter") or "")
    days_remaining: int | None = None
    if not_after_raw:
        exp_dt = datetime.fromtimestamp(ssl.cert_time_to_seconds(not_after_raw), tz=timezone.utc)
        days_remaining = (exp_dt - datetime.now(timezone.utc)).days

    issuer_parts = []
    for rdn in cert.get("issuer", ()):
        for k, v in rdn:
            if k in {"organizationName", "commonName"}:
                issuer_parts.append(str(v))

    return {
        "valid": True,
        "hostnameMatched": True,
        "protocol": protocol,
        "issuer": ", ".join(issuer_parts) or "Verified CA",
        "notAfter": not_after_raw,
        "daysRemaining": days_remaining,
    }


def verify_production_deployment(
    base_url: str,
    *,
    cafile: str | None = None,
    check_http_redirect: bool = True,
    timeout: float = 8.0,
) -> dict[str, Any]:
    """Execute end-to-end DNS, HTTP->HTTPS redirect, TLS, headers, health, and mixed-content verification."""
    parsed = urlparse(base_url.strip())
    if parsed.scheme.lower() != "https" or not parsed.hostname:
        raise ValueError("base_url must use https://<domain>[:port] format.")

    hostname = parsed.hostname
    port = int(parsed.port or 443)
    dns = resolve_domain_ips(hostname)
    if not dns["ipv4"] and not dns["ipv6"]:
        raise RuntimeError(f"No A/AAAA DNS records resolved for {hostname}.")

    tls = inspect_tls_certificate(hostname, port=port, cafile=cafile, timeout=timeout)
    verify_arg: bool | str = cafile if cafile else True

    redirect_info: dict[str, Any] = {"checked": check_http_redirect, "redirectedToHttps": None}
    if check_http_redirect:
        http_port = 80 if port == 443 else port
        http_url = f"http://{hostname}:{http_port}/" if http_port != 80 else f"http://{hostname}/"
        r_http = requests.get(http_url, allow_redirects=False, timeout=timeout)
        loc = str(r_http.headers.get("Location") or "")
        redirect_info = {
            "checked": True,
            "statusCode": r_http.status_code,
            "location": loc,
            "redirectedToHttps": r_http.status_code in {301, 302, 307, 308} and loc.lower().startswith("https://"),
        }

    root_resp = requests.get(base_url.rstrip("/") + "/", timeout=timeout, verify=verify_arg)
    mixed_matches = _MIXED_CONTENT_RE.findall(root_resp.text or "")

    health_url = urljoin(base_url.rstrip("/") + "/", "api/health")
    health_resp = requests.get(health_url, timeout=timeout, verify=verify_arg)
    health_json = health_resp.json()
    health_data = health_json.get("data") if isinstance(health_json, dict) else {}

    hdr_lower = {k.lower(): v for k, v in health_resp.headers.items()}
    root_hdr_lower = {k.lower(): v for k, v in root_resp.headers.items()}
    merged_headers = {**root_hdr_lower, **hdr_lower}
    present_security = {
        h: bool(merged_headers.get(h))
        for h in REQUIRED_SECURITY_HEADERS
    }
    cache_ok = "no-store" in merged_headers.get("cache-control", "").lower()

    all_ok = (
        root_resp.status_code == 200
        and health_resp.status_code == 200
        and isinstance(health_data, dict)
        and health_data.get("status") == "ok"
        and health_data.get("database") == "sqlite"
        and len(mixed_matches) == 0
        and all(present_security.values())
        and cache_ok
        and (not check_http_redirect or bool(redirect_info.get("redirectedToHttps")))
    )

    return {
        "ok": all_ok,
        "domain": hostname,
        "dns": dns,
        "tls": tls,
        "httpRedirect": redirect_info,
        "frontendStatus": root_resp.status_code,
        "mixedContentCount": len(mixed_matches),
        "healthStatus": health_resp.status_code,
        "healthData": health_data,
        "securityHeaders": present_security,
        "apiNoStoreCache": cache_ok,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Verify Mockstra Bank public HTTPS domain, TLS cert, redirects, headers, and /api/health."
    )
    parser.add_argument("base_url", help="Target HTTPS origin (e.g. https://bank.example.com)")
    parser.add_argument("--cafile", default=None, help="Optional CA bundle path for self-signed staging tests")
    parser.add_argument("--skip-http-redirect", action="store_true", help="Skip plain HTTP port 80 check")
    args = parser.parse_args(argv)
    try:
        report = verify_production_deployment(
            args.base_url,
            cafile=args.cafile,
            check_http_redirect=not args.skip_http_redirect,
        )
        print(json.dumps(report, indent=2))
        return 0 if report["ok"] else 2
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, indent=2), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

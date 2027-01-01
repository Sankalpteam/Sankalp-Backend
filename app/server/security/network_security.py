from __future__ import annotations

import os

from fastapi import FastAPI
from starlette.middleware.cors import CORSMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

_PRODUCTION_ENVIRONMENTS = {"prod", "production"}
_DEFAULT_ALLOWED_HOSTS = ("testserver", "localhost", "127.0.0.1")

# The project's own web app, served from GitHub Pages. Its origin is fixed and
# known, and without it the web app cannot reach this backend at all: a browser
# refuses the call before it is sent. The native app is unaffected, because it
# does not make cross-origin calls.
#
# This one is always allowed, alongside whatever INDOONE_ALLOWED_ORIGINS names.
# It was tried as a fallback first, and that was not enough: the variable is
# already set on the running server, and a set value won, so the web app stayed
# blocked. The variable now adds to this origin rather than replacing it.
# The web app answers on two names while it moves: the GitHub Pages address it has used so
# far, and the company subdomain it now has. Both are allowed during the move, so the site
# keeps working on whichever address a person has open, and neither has to be removed in the
# same deploy that adds the other.
#
# A browser sends the origin it was loaded from. An address missing here is not a broken page
# - it is every request refused before it is sent, which looks exactly like the backend being
# down.
_WEB_APP_ORIGINS = (
    # The repository was renamed Sankalpteam/Sankalp, so Pages serves the site from this
    # origin. It was missing: every call the web made to the backend was refused by CORS, and
    # the Plugins screen answered "Connection status unavailable" for every provider - which
    # reads as a broken integration rather than a blocked origin.
    "https://sankalpteam.github.io",
    "https://indooneteam.github.io",
    "https://indoone.indoworkspace.in",
    # The site is moving to the product's own name. Both are allowed while the DNS record
    # and the certificate are being put in place, so the deploy that adds one never has to
    # be the deploy that removes the other.
    "https://sankalp.indoworkspace.in",
    "https://www.sankalp.indoworkspace.in",
    "https://indoworkspace.in",
    "https://www.indoworkspace.in",
)

# The project's own API host names. The web app calls this backend at the address in
# config.js (https://api.sankalp.indoworkspace.in). Like the web origins below, these are
# always allowed: a production host allowlist that predates the host move must not refuse
# the browser's own request before routing (400 "Invalid host header").
_API_HOSTS = (
    "api.sankalp.indoworkspace.in",
    "api.indoworkspace.in",
)

# Kept for the tests and for anything that still reads a single origin.
_WEB_APP_ORIGIN = _WEB_APP_ORIGINS[0]


def _csv_env(name: str) -> list[str]:
    raw = os.getenv(name, "")
    return [item.strip() for item in raw.split(",") if item.strip()]


def _is_production() -> bool:
    return os.getenv("INDOONE_ENV", "development").strip().lower() in _PRODUCTION_ENVIRONMENTS


def allowed_hosts() -> list[str]:
    configured = _csv_env("INDOONE_ALLOWED_HOSTS")
    if not configured and _is_production():
        return []
    hosts = list(_API_HOSTS)
    for host in configured or _DEFAULT_ALLOWED_HOSTS:
        if host not in hosts:
            hosts.append(host)
    return hosts


def allowed_origins() -> list[str]:
    """The project's own web origin, plus whatever the server configures.

    The web origin is always present, so the web app works whether or not
    INDOONE_ALLOWED_ORIGINS has been set. The variable adds any further
    origins a deployment needs.
    """
    origins = list(_WEB_APP_ORIGINS)

    for origin in _csv_env("INDOONE_ALLOWED_ORIGINS"):
        if origin not in origins:
            origins.append(origin)

    return origins


def trusted_proxy_ips() -> list[str]:
    return _csv_env("INDOONE_TRUSTED_PROXY_IPS") or ["127.0.0.1"]


def validate_network_security_config() -> None:
    """Reject unsafe production host, CORS, and proxy-header configuration."""
    hosts = _csv_env("INDOONE_ALLOWED_HOSTS")
    origins = allowed_origins()
    trust_proxy_headers = os.getenv("INDOONE_TRUST_PROXY_HEADERS", "false").strip().lower() == "true"
    proxies = _csv_env("INDOONE_TRUSTED_PROXY_IPS")

    if "*" in hosts:
        raise RuntimeError("INDOONE_ALLOWED_HOSTS must not contain wildcard '*'")
    if _is_production():
        if not hosts:
            raise RuntimeError("INDOONE_ALLOWED_HOSTS must be configured in production")
        if "*" in origins:
            raise RuntimeError("INDOONE_ALLOWED_ORIGINS must not contain wildcard '*' in production")
        if trust_proxy_headers and not proxies:
            raise RuntimeError("INDOONE_TRUSTED_PROXY_IPS must be configured when proxy headers are trusted")
        if trust_proxy_headers and "*" in proxies:
            raise RuntimeError("INDOONE_TRUSTED_PROXY_IPS must not contain wildcard '*'")


def configure_network_security(app: FastAPI) -> None:
    """Install safe Host/CORS/proxy middleware using environment configuration."""
    validate_network_security_config()
    hosts = allowed_hosts()
    if hosts:
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=hosts)

    origins = allowed_origins()
    if origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_credentials=False,
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
            allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
            expose_headers=["X-Request-ID", "X-Process-Time-Ms"],
            max_age=600,
        )

    trust_proxy_headers = os.getenv("INDOONE_TRUST_PROXY_HEADERS", "false").strip().lower() == "true"
    if trust_proxy_headers:
        app.add_middleware(ProxyHeadersMiddleware, trusted_hosts=trusted_proxy_ips())

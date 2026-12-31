"""Who the web server answers: two rules, pure functions of a request's headers and addresses,
so the Handler stays thin and the rules test without a socket. `host_refusal` keeps a site that
re-points its own name at 127.0.0.1 (DNS rebinding) out of every route; `chat_refusal` keeps the
routes that act as this machine's user (the chat, the workspace, the store, the AI settings, search
runs) to this machine and the tailnet."""
from __future__ import annotations

import functools
import ipaddress
import os
import socket

TAILNET = (ipaddress.ip_network("100.64.0.0/10"), ipaddress.ip_network("fd7a:115c:a1e0::/48"))


def in_tailnet(host: str) -> bool:
    try:
        addr = ipaddress.ip_address(host.removeprefix("::ffff:"))
    except ValueError:
        return False
    return any(addr.version == n.version and addr in n for n in TAILNET)


def host_name(host: str) -> str | None:
    """The lowercase name in a Host header without its port, or None for an IP address."""
    host = host.strip().lower()
    if host.startswith("["):  # [::1]:8000
        return None
    name = host.rsplit(":", 1)[0] if host.count(":") == 1 else host
    try:
        ipaddress.ip_address(name)
        return None
    except ValueError:
        return name.rstrip(".")


@functools.cache
def own_names() -> frozenset[str]:
    name = socket.gethostname().lower().rstrip(".")  # not getfqdn: a reverse lookup can stall
    return frozenset({name, name + ".local"} if name else ())


def host_refusal(host: str | None) -> str | None:
    """Why a request's Host (the header's value; None when it sent none) is not one of this server's
    names, or None. A site that re-points its own hostname at 127.0.0.1 (DNS rebinding) is
    same-origin with this server, but its requests still name that site in Host, so every route
    answers only: IP addresses (rebinding needs a name), localhost, MagicDNS names (*.ts.net),
    this machine's hostname and the names in QTLESS_ALLOWED_HOSTS (comma-separated)."""
    if host is None:  # HTTP/1.0 clients; browsers always send it
        return None
    name = host_name(host)
    if name is None or name in own_names():
        return None
    allowed = {h.strip().lower().rstrip(".") for h in os.environ.get("QTLESS_ALLOWED_HOSTS", "").split(",")}
    if name in allowed or name == "localhost" or name.endswith((".localhost", ".ts.net")):
        return None
    return f"this server does not answer to {name}; add it to QTLESS_ALLOWED_HOSTS to allow it"


def chat_refusal(headers, *, loopback: bool, tailnet: bool) -> str | None:
    """Why the chat is refused to a request, or None: `headers` as the Handler holds them, `loopback`
    whether the client is this machine, `tailnet` whether a tailnet peer reached a tailnet address
    the server listens on. The chat runs Claude as this machine's user, so it answers only this
    machine, tailnet peers connecting to a tailnet address the server listens on, and tailnet users
    reaching it through `tailscale serve`, which proxies from loopback and names the user in
    Tailscale-User-Login (QTLESS_TAILNET_USERS, comma-separated logins, narrows that). Anything
    else that comes through a proxy (tailscale funnel from the internet, another reverse proxy) is
    refused."""
    if tailnet and not (headers.get("X-Forwarded-For") or headers.get("Forwarded")):
        return None
    if not loopback:
        return "the chat is only served to this machine and to your tailnet"
    if headers.get("Tailscale-Funnel-Request"):
        return "the chat is not served over tailscale funnel (the public internet)"
    login = headers.get("Tailscale-User-Login")
    if login:
        allowed = {u.strip() for u in os.environ.get("QTLESS_TAILNET_USERS", "").split(",") if u.strip()}
        if allowed and login not in allowed:
            return f"{login} is not in QTLESS_TAILNET_USERS"
        return None
    if headers.get("X-Forwarded-For") or headers.get("Forwarded"):
        return "the chat is not served through a proxy without a tailnet identity"
    return None

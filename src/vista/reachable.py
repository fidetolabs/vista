"""Prove the bound address actually answers, and explain it when it does not.

On macOS the Application Firewall lets a **non-Apple** interpreter bind a
non-loopback address, accept the TCP connection, and tear it down at once. The
server logs nothing, loopback keeps working, and the watcher on the other
machine sees an empty reply -- which reads as a bug in this program. It is not,
and this program is the only thing in a position to say so.
"""
from __future__ import annotations

import http.client
import os
import platform
import socket
import sys


def is_loopback(host: str) -> bool:
    try:
        return socket.inet_aton(host).startswith(b"\x7f") or host in {"localhost", "::1"}
    except OSError:
        return host in {"localhost", "::1"}


def probe(host: str, port: int, *, timeout: float = 3.0) -> str | None:
    """Make one real request to the served address. Return an error, or None."""
    try:
        connection = http.client.HTTPConnection(host, port, timeout=timeout)
        connection.request("GET", "/")
        status = connection.getresponse().status
        connection.close()
    except Exception as exc:  # the failure is the point; any of them
        return f"{type(exc).__name__}: {exc}"
    return None if status < 500 else f"the page answered {status}"


def interpreter() -> str:
    """The real binary, not the venv symlink -- the firewall matches the binary."""
    return os.path.realpath(sys.executable)


def hint(host: str, port: int, error: str) -> str:
    lines = [
        f"vista: bound {host}:{port}, but a request to it failed -- {error}",
        "       Loopback still works, so this is the host and not the page.",
    ]
    if platform.system() == "Darwin":
        binary = interpreter()
        lines += [
            "",
            "       macOS blocks inbound connections to a non-Apple interpreter unless it is",
            "       allow-listed, and a headless process never gets the approval dialog.",
            "       These two lines need your password and allow THIS interpreter to accept",
            f"       inbound connections ({binary}); --remove undoes it:",
            "",
            f"         sudo /usr/libexec/ApplicationFirewall/socketfilterfw --add {binary}",
            f"         sudo /usr/libexec/ApplicationFirewall/socketfilterfw --unblockapp {binary}",
            "",
            "",
            "       Allow-listing may not take: uv launches through .venv/bin/python, whose target",
            "       folder can differ from the path you allowed, and the drop continues.",
            "",
            "       The route with no password at all, and the one to try first: keep vista on",
            "       loopback and let Tailscale's own daemon -- already signed and trusted -- proxy",
            "       to it, then allow the name it serves under:",
            "",
            f"         vista serve ... --port {port} --allow-host <machine>.<tailnet>.ts.net",
            f"         tailscale serve --bg {port}",
        ]
    return "\n".join(lines)

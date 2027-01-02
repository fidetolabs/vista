"""Every framed page, checked against every origin that frames it.

**An ancestor is not just the parent.** `frame-ancestors` is tested against
EVERY frame above the thing being drawn, so a Vela chart inside Lemma's
simulator inside Vista has three origins to satisfy, and one missing port
makes Chrome say *"<host> refused to connect"* -- which reads as a dead server
and sends the next hour at the network instead of at the header.

This has now been diagnosed from a screenshot four times, once per surface.
Run it after starting or restarting ANY of these servers, before telling the
author anything is fixed:

    uv run python scripts/check_frames.py

It states, for each page that is framed somewhere, which origins its policy
admits and which of the known readers it would refuse.
"""
from __future__ import annotations

import json
import sys
import urllib.error
import urllib.parse
import urllib.request

HOST = "seungwon-macbook-pro.tailb45a71.ts.net"

#: Every origin a reader's browser can be sitting in when it frames something.
#: A port is an origin: :8446 and :8447 are as different as two hostnames.
READERS = [
    f"https://{HOST}",            # the demo's own pages
    f"https://{HOST}:8444",       # Lemma's simulator, which frames charts
    f"https://{HOST}:8446",       # the chat app -- the author's own URL
    f"https://{HOST}:8447",       # the standalone pages app
]

#: **A server's root is not the page that gets framed.** Vela answers 404 at
#: `/` with `frame-ancestors 'none'`, which is a true statement about a page
#: nobody embeds; the permissive policy rides on the CHART's own URL. So the
#: addresses to probe are the ones the record says are live, read through
#: Vista's own resolve, plus the simulator page itself.
FRAMED_STATIC = {
    f"https://{HOST}:8444/": "lemma's simulator, framed inside Vista",
}


def live_charts(api: str = "http://127.0.0.1:8806") -> dict[str, str]:
    """Every chart the record says is being drawn somewhere, by its live URL."""
    out: dict[str, str] = {}
    try:
        found = json.load(urllib.request.urlopen(
            f"{api}/api/search?q=&kind=chart&limit=20", timeout=8)).get("found") or []
    except Exception:                               # noqa: BLE001 - reported by caller
        return out
    for row in found:
        where = urllib.parse.quote(row["address"], safe=":/")
        thing = json.load(urllib.request.urlopen(
            f"{api}/api/resolve/{where}", timeout=8))
        url = (thing.get("attributes", {}).get("values") or {}).get("live")
        if url:
            out[url] = f"{row['address']}, as its owner draws it"
    return out


def policy(url: str) -> tuple[int, str | None]:
    """The page's own frame-ancestors, or None when it states none."""
    request = urllib.request.Request(url, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=8) as answer:
            csp = answer.headers.get("content-security-policy") or ""
            code = answer.status
    except urllib.error.HTTPError as exc:          # a 405 still carries headers
        csp = exc.headers.get("content-security-policy") or ""
        code = exc.code
    except Exception as exc:                        # noqa: BLE001 - reported below
        return 0, f"unreachable: {exc}"
    for part in csp.split(";"):
        if part.strip().lower().startswith("frame-ancestors"):
            return code, part.strip()
    return code, None


def main() -> int:
    bad = 0
    for url, what in (FRAMED_STATIC | live_charts()).items():
        code, stated = policy(url)
        print(f"\n{url}  ({what})  HTTP {code}")
        if stated is None:
            print("  states no frame-ancestors: any page may frame it")
            continue
        if stated.startswith("unreachable"):
            print(f"  {stated}")
            bad += 1
            continue
        admitted = stated.split()[1:]
        print(f"  admits: {' '.join(admitted)}")
        refused = [r for r in READERS if r not in admitted
                   and "'self'" not in admitted or r not in admitted]
        refused = [r for r in READERS if r not in admitted]
        if refused:
            bad += 1
            for origin in refused:
                print(f"  REFUSES {origin}")
    print("\n" + ("every reader is admitted everywhere" if not bad
                  else f"{bad} page(s) would show a broken frame"))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())

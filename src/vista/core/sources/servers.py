"""Tool declarations, read from the server that defines them.

A run tells Vista that ``kalman_filter`` was called and whether it finished.
It does not say **what the algorithm is**, and the author's first question
about the pages was exactly that: *which algorithm did it use, and can people
see how that algorithm works.*

Nobody was stating it. The answer is written down already -- an MCP tool
carries its own description and its own parameter schema, written by whoever
wrote the tool -- so this source asks the server for its own words and records
them. Vista writes no explanation of its own, and a server that cannot be read
here declares nothing rather than being described by a guess.

**Reading a registry starts no process.** The server object is built in this
interpreter and asked for its tool list, exactly as :mod:`vista.servers` already
does to declare tool names; no port is bound and no subprocess runs.
"""
from __future__ import annotations

import json

import asyncio
from typing import Any

from vista.core.address import mint
from vista.core.record import Event, Record


def read_tools(server: Any) -> list[dict[str, Any]]:
    """One MCP server's tools, in the server's own words.

    Returns a list of ``{name, description, parameters}``. A tool with no
    description comes back without the key rather than with an empty string:
    *undocumented* and *documented as nothing* are different facts.
    """
    listed = server.list_tools()
    if asyncio.iscoroutine(listed):
        listed = asyncio.run(listed)

    out: list[dict[str, Any]] = []
    for tool in listed:
        schema = dict(getattr(tool, "inputSchema", None) or {})
        properties = dict(schema.get("properties") or {})
        required = set(schema.get("required") or ())
        one: dict[str, Any] = {"name": tool.name}
        if getattr(tool, "description", None):
            one["description"] = tool.description
        if properties:
            one["parameters"] = [
                {
                    "name": field,
                    "type": _type_of(spec),
                    "required": field in required,
                }
                | ({"description": spec["description"]} if spec.get("description") else {})
                for field, spec in properties.items()
            ]
        out.append(one)
    return out


def _type_of(spec: dict[str, Any]) -> str:
    """The schema's own word for the type, without inventing one."""
    if "type" in spec:
        return str(spec["type"])
    for key in ("anyOf", "oneOf", "allOf"):
        if key in spec:
            parts = [_type_of(p) for p in spec[key] if isinstance(p, dict)]
            seen = [p for i, p in enumerate(parts) if p and p not in parts[:i]]
            if seen:
                return " or ".join(seen)
    if "$ref" in spec:
        return str(spec["$ref"]).rsplit("/", 1)[-1]
    return "unstated"


def events(server_name: str, tools: list[dict[str, Any]]) -> list[Event]:
    """Tool declarations as events. Pure: no import, no server, no clock."""
    out: list[Event] = []
    for tool in tools:
        first = (tool.get("description") or "").strip().split("\n")[0].strip()
        fields = {
            "server": server_name,
            "tool": tool["name"],
            # The first line of the tool's own docstring, which is the one
            # sentence its author wrote to say what it does. Composed, never
            # invented: a tool that documented nothing keeps its bare name.
            "title": f"{tool['name']} \u00b7 {first}" if first else tool["name"],
        }
        if "description" in tool:
            fields["description"] = tool["description"]
        if "parameters" in tool:
            fields["parameters"] = tool["parameters"]
        out.append(
            Event(
                server_name,
                mint("tool", server=server_name, tool=tool["name"]),
                "declared",
                fields,
            )
        )
    return out


def record_tools(record: Record, server_name: str, server: Any,
                 simulator: str | None = None) -> int:
    """Read one server's tools and append them. Returns how many landed.

    The address is the same one the agent adapter mints for a call's tool, so
    a declaration read here and a call reported by a run are **the same thing**
    in the record: the algorithm's description lands on the page a reader
    reaches by clicking the call that used it.

    ``simulator`` is the base URL of a page the OWNER serves where this
    algorithm can be run by hand. Vista states it as ``live`` and never opens
    it: the reader's own browser frames the owner's page, which is the whole
    arrangement that keeps the running out of the observability tool. The
    simulator is asked which tools it has -- a tool it does not name gets no
    link, because offering a door that opens onto nothing is worse than
    offering none.
    """
    runnable: set[str] = set()
    if simulator:
        from urllib.request import urlopen
        try:
            with urlopen(f"{simulator.rstrip('/')}/alive", timeout=3) as answer:
                runnable = set(json.loads(answer.read().decode("utf-8"))
                               .get("simulates") or [])
        except Exception:                               # noqa: BLE001
            runnable = set()

    written = 0
    for event in events(server_name, read_tools(server)):
        tool = event.fields.get("tool")
        if simulator and tool in runnable:
            base = simulator.rstrip("/")
            event.fields["live"] = f"{base}/?tool={tool}"
            event.fields["live_probe"] = f"{base}/alive"
        record.append(event)
        written += 1
    return written

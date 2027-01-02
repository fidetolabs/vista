"""The reader's own MCP servers, declared to the chat in the words he already types.

**The author calls his tools through Vista's agent now, so Vista's agent has to
be able to call them.** Until this module existed the chat agent could run one
thing -- ``curl`` against Vista's own six reads -- which answers *what is in the
record* and can never answer *draw me a chart of these values*, because nothing
had drawn one. Qanat, Lemma and Vela speak MCP; the warm provider
(:mod:`vista.chat.live`) already speaks to something that can hold MCP servers;
what was missing was a way for a reader to SAY which ones.

Why a flag and a file, and not a config language
------------------------------------------------

**No new configuration language is invented here, in either form.** That was the
constraint, and it rules out the third option (a ``vista.toml`` with Vista's own
spelling of *what an MCP server is*) outright -- a second dialect of a thing
``~/.codex/config.toml`` already says would have to be translated, and a
translation is a place where a reader's declaration and the server's
understanding of it can differ.

Two spellings are accepted because they answer two different questions:

``--mcp 'NAME=COMMAND ARG ARG...'``
    One server, as ONE shell word, split the way a shell splits it
    (:func:`shlex.split`). This is the primary spelling and the one the help
    documents first, because the words inside the quotes are **exactly the words
    the reader already types to run that server by hand** -- ``uv --directory
    ~/fidetolabs/lemma run lemma`` is a command he has in his history, not a
    schema he has to learn. It is repeatable, so three servers are three flags.
    The quoting is load-bearing rather than cosmetic: an MCP server's argv is
    full of its own ``--flags``, and an unquoted ``--project`` would be read by
    ``argparse`` as an option of ``vista chat``.

``--mcp-config PATH``
    A TOML or JSON file holding ``mcp_servers`` **in Codex's own shape**, so a
    reader who already keeps that table can point at it instead of retyping it.
    Second rather than first because it is an indirection: the flag says what
    will be started on the line that starts it, and a file says *look
    somewhere else*, which is one more thing to be stale.

Both end up as the same object, and that object is handed to ``thread/start``
under ``config`` -- the provider's own configuration shape, which is why neither
spelling is a dialect.

What is NOT negotiable here
---------------------------

**A server declared and unreachable is reported, never dropped.** The
declaration is a promise the reader made to himself; a chat that quietly
answered without the tool it was told to use would be a chat whose answers
cannot be explained. :class:`Declared` therefore carries nothing about health --
health is the provider's to report, in the provider's own words, and
:mod:`vista.chat.live` asks ``mcpServerStatus/list`` for it and passes the
sentence through.

**The declared set is also the allowed set.** :meth:`Servers.allows` is the
mechanical form of *the agent may call these and nothing else*: the provider is
handed these servers and no others, so an undeclared server has nothing to call,
and a tool call naming one anyway is refused by name rather than recorded as
though it had happened.
"""
from __future__ import annotations

import json
import shlex
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

#: The key Codex's own configuration holds its servers under, and the one this
#: module writes. Spelled the way the TOML spells it, not camelCased: this is
#: the provider's vocabulary and translating it is the mistake the module
#: docstring refuses.
MCP_SERVERS = "mcp_servers"


class DeclarationRefused(ValueError):
    """A declaration that cannot be read, refused with the reason named.

    Raised rather than skipped. A reader who asked for three servers and got two
    would have an agent that answers differently from the one he described, and
    nothing on screen would say which two.
    """


@dataclass(frozen=True)
class Declared:
    """One MCP server a reader asked the chat agent to be able to call.

    The argv is the reader's, whole: Vista does not resolve the command against
    ``PATH``, does not expand a relative path and does not check that the file
    exists. All three would be Vista deciding what the reader meant, and the
    provider is about to try the real thing and say what happened in its own
    words -- which is a better sentence than any check here could write.
    """

    name: str
    command: str
    args: tuple[str, ...] = ()

    def as_config(self) -> dict[str, Any]:
        """This server as Codex's own config table for it."""
        entry: dict[str, Any] = {"command": self.command}
        if self.args:
            entry["args"] = list(self.args)
        return entry


def from_flag(text: str) -> Declared:
    """``NAME=COMMAND ARG ARG...`` as one server.

    The right-hand side is split by :func:`shlex.split`, so a path with a space
    in it survives being quoted inside the flag and the reader's own quoting
    means what it means everywhere else he types it.
    """
    if not isinstance(text, str) or "=" not in text:
        raise DeclarationRefused(
            f"--mcp takes NAME=COMMAND with its arguments, as one quoted word; "
            f"got {text!r}"
        )
    name, _, rest = text.partition("=")
    name = name.strip()
    if not name:
        raise DeclarationRefused(f"--mcp needs a name before the '='; got {text!r}")
    try:
        words = shlex.split(rest.strip())
    except ValueError as exc:
        raise DeclarationRefused(
            f"--mcp {name}: the command does not quote evenly ({exc})"
        ) from exc
    if not words:
        raise DeclarationRefused(
            f"--mcp {name}: nothing to run. Say the command you would type "
            "yourself, e.g. --mcp 'lemma=uv --directory ~/lemma run lemma'"
        )
    return Declared(name=name, command=words[0], args=tuple(words[1:]))


def from_file(path: str | Path) -> list[Declared]:
    """Every server in a TOML or JSON file holding Codex's own ``mcp_servers``.

    The table may sit at the top level or under ``mcp_servers``; both are
    accepted because both are what a reader has on disk -- a whole
    ``config.toml`` holds the key, and a file written for this flag alone often
    does not. Accepting both is not two shapes: it is one shape, found at the
    one place or the other.
    """
    where = Path(path).expanduser()
    try:
        text = where.read_text(encoding="utf-8")
    except OSError as exc:
        raise DeclarationRefused(f"--mcp-config {where}: {exc}") from exc

    loaded: Any
    if where.suffix.lower() == ".json":
        try:
            loaded = json.loads(text)
        except ValueError as exc:
            raise DeclarationRefused(f"--mcp-config {where} is not JSON: {exc}") from exc
    else:
        import tomllib

        try:
            loaded = tomllib.loads(text)
        except tomllib.TOMLDecodeError as exc:
            raise DeclarationRefused(f"--mcp-config {where} is not TOML: {exc}") from exc

    if not isinstance(loaded, dict):
        raise DeclarationRefused(
            f"--mcp-config {where}: expected a table of servers, "
            f"got {type(loaded).__name__}"
        )
    table = loaded.get(MCP_SERVERS, loaded)
    if not isinstance(table, dict):
        raise DeclarationRefused(
            f"--mcp-config {where}: {MCP_SERVERS} must be a table of servers"
        )

    out: list[Declared] = []
    for name, entry in table.items():
        if not isinstance(entry, dict) or not entry.get("command"):
            raise DeclarationRefused(
                f"--mcp-config {where}: server {name!r} needs 'command', "
                "the program that speaks MCP on stdio"
            )
        args = entry.get("args") or []
        if isinstance(args, str) or not isinstance(args, (list, tuple)):
            raise DeclarationRefused(
                f"--mcp-config {where}: server {name!r} wants 'args' as a list"
            )
        out.append(Declared(name=str(name), command=str(entry["command"]),
                            args=tuple(str(one) for one in args)))
    return out


class Servers:
    """The servers this chat may call, and the only place that set is stated.

    Built once from the command line and handed to the provider and to the
    recorder alike, so *what the agent may call*, *what the provider is told
    about* and *what the record will accept a call against* are one list rather
    than three that can drift.
    """

    def __init__(self, declared: Iterable[Declared] = ()) -> None:
        self.declared: dict[str, Declared] = {}
        for one in declared:
            if one.name in self.declared:
                raise DeclarationRefused(
                    f"two servers are both called {one.name!r}; an MCP server's "
                    "name is how its calls are addressed, so it has to be unique"
                )
            self.declared[one.name] = one

    def __bool__(self) -> bool:
        return bool(self.declared)

    def __len__(self) -> int:
        return len(self.declared)

    @property
    def names(self) -> list[str]:
        return list(self.declared)

    def allows(self, server: str) -> bool:
        """Whether a tool call naming ``server`` is one the reader asked for.

        **This is the safety rule in its mechanical form.** The provider is
        handed exactly these servers, so an undeclared one has nothing to
        connect to; this answers the second half -- a call that names one
        anyway is refused in a sentence rather than recorded as work.
        """
        return str(server) in self.declared

    def config(self) -> dict[str, Any]:
        """The ``config`` object ``thread/start`` is given for these servers.

        Empty when nothing was declared, which matters: an empty
        ``mcp_servers`` table and no table at all mean the same thing to the
        provider, and sending neither keeps the handshake of a chat with no
        servers byte-identical to what it was before this module existed.
        """
        if not self.declared:
            return {}
        return {MCP_SERVERS: {name: one.as_config()
                              for name, one in self.declared.items()}}


def read(flags: Iterable[str] = (), files: Iterable[str] = ()) -> Servers:
    """Everything the command line declared, in the order it was declared.

    Files first, flags second, because a flag is typed at the moment of
    starting and a file was written earlier: when both name one server, the
    word typed on the line wins and the reader can see why.
    """
    declared: dict[str, Declared] = {}
    for path in files or ():
        for one in from_file(path):
            declared[one.name] = one
    for flag in flags or ():
        one = from_flag(flag)
        declared[one.name] = one
    return Servers(declared.values())

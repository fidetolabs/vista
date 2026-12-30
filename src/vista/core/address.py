"""The address book: one name per thing, and every part of it supplied by its owner.

The claim this module exists to keep: **Vista never invents an identifier.** An
accession number is EDGAR's, a definition name is the project's, a tool name is
the server's own, and a call index is the emitter's. When a source did not send
the part an address needs, the mint *refuses by name* -- it does not fall back
to a placeholder, a hash, a counter or the string ``"unknown"``. A placeholder
is the one failure mode that cannot be seen downstream: two different things
quietly share one address and the graph joins them.

The shape is ``owner:kind/part/part...``:

================================================  ==========================
``vista:run/run-7``                               one agent run
``vista:server/lemma``                            one server, as it named itself
``vista:tool/lemma/kalman_filter``                one tool on it
``vista:call/run-7/lemma/kalman_filter/3``        the 3rd call of that tool
``qanat:project/apple-run``                       one Qanat project
``qanat:definition/apple-run/metrics``            one definition in it
``qanat:table/apple-run/metrics``                 the table it produces
``qanat:filing/0000320193-24-000123``             one filing, by accession
``qanat:section/0000320193-24-000123/7``          one section of it
``qanat:metric/apple-run/gross_margin``           one metric
``lemma:result/3``                                what one Lemma call returned
``vela:chart/7``                                  one chart, as Vela named it
================================================  ==========================

Two properties the rest of Vista leans on, and neither is decoration:

* **Two sources naming one thing mint one address.** The run log saying a call
  read a filing and the lineage saying a metric came from that filing meet at
  ``qanat:filing/0000320193-24-000123`` without anyone reconciling them. That is
  the whole reason the graph joins at all.
* **Downstream never parses an address for meaning.** The record, the
  projections, the resolver and the API pass it whole. :func:`parse` exists for
  routing and for tests, and reads no further than owner and kind.

Nothing here touches a clock, a file or a network.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

#: The tools whose words Vista is allowed to repeat. An owner outside this set
#: is refused: it would mean an address minted for something no server in the
#: estate claims, which is the start of Vista inventing a subject.
OWNERS = ("vista", "qanat", "lemma", "vela")

#: Every kind, the owner it belongs to, and the parts its address carries -- in
#: order. The part names are the *source's* field names on purpose, so a
#: refusal can say which field nobody sent.
KINDS: dict[str, tuple[str, tuple[str, ...]]] = {
    "run": ("vista", ("run",)),
    "server": ("vista", ("server",)),
    "tool": ("vista", ("server", "tool")),
    "call": ("vista", ("run", "server", "tool", "call")),
    # The beginning of the story. A filer is EDGAR's own CIK, so a company is
    # the one thing on the research chain with a name nobody has to invent --
    # and without it a backwards walk ends on an accession number instead of on
    # whoever filed it.
    "company": ("qanat", ("cik",)),
    "project": ("qanat", ("project",)),
    "definition": ("qanat", ("project", "name")),
    "table": ("qanat", ("project", "name")),
    "filing": ("qanat", ("accession",)),
    "section": ("qanat", ("accession", "section")),
    "metric": ("qanat", ("project", "metric")),
    "result": ("lemma", ("call",)),
    "chart": ("vela", ("chart",)),
}

#: What a part may contain once it is a part. Deliberately permissive about the
#: *characters* -- an accession number has dashes, a definition name has
#: underscores, a Korean project name has Hangul -- and absolute about the two
#: that would break the shape: a slash would add a part, a colon a second owner.
_FORBIDDEN = re.compile(r"[:/]")


class AddressRefused(ValueError):
    """An address that cannot be minted, refused at the mint with the reason.

    Raised in preference to returning something usable, because every caller of
    :func:`mint` is writing a fact into the record and a fact about the wrong
    subject is worse than no fact.
    """


@dataclass(frozen=True)
class Address:
    """One address, and the two things anyone downstream may ask it.

    It compares and hashes as its string, so a ``set`` of addresses is a set of
    things and two sources naming one thing collapse to one member.
    """

    owner: str
    kind: str
    parts: tuple[str, ...]

    def __str__(self) -> str:
        return f"{self.owner}:{self.kind}/" + "/".join(self.parts)

    def __eq__(self, other: object) -> bool:
        if isinstance(other, Address):
            return str(self) == str(other)
        if isinstance(other, str):
            return str(self) == other
        return NotImplemented

    def __hash__(self) -> int:
        return hash(str(self))

    @property
    def prefix(self) -> str:
        """``owner:kind``, which is what a stream filter subscribes to."""
        return f"{self.owner}:{self.kind}"


def mint(kind: str, **parts: object) -> Address:
    """Build the address for one thing, or refuse and say which field is missing.

    Every value must be a word the owner itself supplied. ``None``, an empty
    string and a string of spaces are all *absent*, and all three refuse --
    absence is the normal shape of a field an emitter chose not to send, and
    filling it is how two things come to share one name.

    >>> str(mint("filing", accession="0000320193-24-000123"))
    'qanat:filing/0000320193-24-000123'
    >>> mint("filing", accession=None)
    Traceback (most recent call last):
    vista.core.address.AddressRefused: qanat:filing needs 'accession' and nobody sent it
    """
    if kind not in KINDS:
        raise AddressRefused(
            f"no such kind {kind!r}; Vista knows {', '.join(sorted(KINDS))}"
        )
    owner, expected = KINDS[kind]

    extra = set(parts) - set(expected)
    if extra:
        raise AddressRefused(
            f"{owner}:{kind} takes {', '.join(expected)}; "
            f"it was also given {', '.join(sorted(extra))}"
        )

    values: list[str] = []
    for field in expected:
        raw = parts.get(field)
        if raw is None or (isinstance(raw, str) and not raw.strip()):
            raise AddressRefused(f"{owner}:{kind} needs {field!r} and nobody sent it")
        # An integer call index is the emitter's own number; str() of it is not
        # Vista inventing anything. Anything else is a caller bug, not a
        # missing field, so it is refused with its type named.
        if isinstance(raw, bool) or not isinstance(raw, (str, int)):
            raise AddressRefused(
                f"{owner}:{kind} field {field!r} must be text or a number, "
                f"not {type(raw).__name__}"
            )
        value = str(raw).strip()
        if _FORBIDDEN.search(value):
            raise AddressRefused(
                f"{owner}:{kind} field {field!r} may not contain ':' or '/': {value!r}"
            )
        values.append(value)

    return Address(owner, kind, tuple(values))


def parse(text: str) -> Address:
    """Read an address back from its string, with no knowledge of what it names.

    Used for routing a request and for tests. It validates the *shape* and the
    part count, and nothing about the meaning of the parts -- there is nothing
    to know: every part came from somewhere else.
    """
    if not isinstance(text, str) or ":" not in text or "/" not in text:
        raise AddressRefused(f"not an address: {text!r}")
    owner, rest = text.split(":", 1)
    kind, _, joined = rest.partition("/")
    if kind not in KINDS:
        raise AddressRefused(f"not an address: {text!r} names no kind Vista knows")
    expected_owner, expected = KINDS[kind]
    if owner != expected_owner:
        raise AddressRefused(
            f"{text!r} says owner {owner!r} but {kind} belongs to {expected_owner!r}"
        )
    values = tuple(joined.split("/"))
    if len(values) != len(expected) or not all(v.strip() for v in values):
        raise AddressRefused(
            f"{text!r} has {len(values)} part(s); {owner}:{kind} takes "
            f"{len(expected)} ({', '.join(expected)})"
        )
    return Address(owner, kind, values)


def is_address(text: object) -> bool:
    """Whether ``text`` reads as an address, without raising.

    The record uses it to refuse a relation whose ends are not addresses, which
    is the check that keeps a label from being stored where a link belongs.
    """
    try:
        parse(text)  # type: ignore[arg-type]
    except (AddressRefused, AttributeError):
        return False
    return True

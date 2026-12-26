"""The Qanat adapter: values that know which filing they came from.

Qanat does its work in its own process and writes what it found down. Vista
reaches it through **Qanat's own reading surface** -- `qanat.reading`, the
functions its MCP tools wrap -- and never through its store files, so Vista does
not break when the storage changes.

Vista computes nothing here either: every value is a row Qanat wrote, and every
character of text comes back from `read_section`.
"""
from __future__ import annotations

from typing import Any, Iterator

from vista.step import Step


class metric:  # noqa: N801 - an adapter is named for what it watches
    """One metric table, in the order the filings were published.

    Each step carries a ``ref`` naming the filing the value came from, which is
    what lets a point be asked where it came from.
    """

    view = "line_band"

    def __init__(self, project_path: str, metric: str = "filing_tone", subject: str | None = None):
        from qanat.project import load
        from qanat.store import Store

        self.project, self.root = load(project_path)
        self.store = Store(self.project.store_url(self.root))
        self.metric = metric
        self.subject = subject
        self.stage = f"qanat · {metric}"

    def _rows(self):
        where, params = "", []
        if self.subject:
            where, params = "subject = ?", [self.subject]
        frame = self.store.rows(
            f"metrics.{self.metric}",
            where=where, params=params, order_by="date, subject",
        )
        if frame.empty:
            raise ValueError(
                f"metrics.{self.metric} holds no rows"
                + (f" for subject {self.subject}" if self.subject else "")
            )
        return frame

    def steps(self) -> Iterator[Step]:
        for n, row in enumerate(self._rows().itertuples(index=False)):
            document = str(getattr(row, "document", "") or "")
            yield Step(
                stage=self.stage,
                step=n,
                t=str(row.date)[:10],
                values={"observation": float(row.value)},
                state={},
                view=self.view,
                ref=f"qanat:{document}" if document else None,
            )

    def describe(self, ref: str) -> dict[str, Any]:
        """A filing's sections, their lengths and how each boundary was found.

        **Lengths and never bodies.** The second layer of the drill-down exists
        so a reader can see what a click will cost before paying it.
        """
        from qanat.reading import list_sections

        document = self._document(ref)
        found = list_sections(self.store, self.project, document)
        return {
            "document": document,
            "sections": [
                {
                    "section": s["section"],
                    "chars": s["chars"],
                    "pages": s["pages"],
                    "rule": s["rule"],
                }
                for s in found["sections"]
            ],
        }

    def _document(self, ref: str) -> str:
        if not ref.startswith("qanat:"):
            raise ValueError(f"not a Qanat reference: {ref!r}")
        return ref[len("qanat:"):]

    def resolve(self, ref: str, section: str | None = None) -> dict[str, Any]:
        """Hand a point's ref back and get the filing text it came from.

        The engine never parses a ref; this is the only place that knows the
        shape of one, and it belongs to the adapter that produced it.
        """
        from qanat.reading import list_sections, read_section

        document = self._document(ref)
        found = list_sections(self.store, self.project, document)
        sections = found.get("sections") or []
        if not sections:
            return {"document": document, "sections": [], "section": None, "text": ""}
        # **No default section when one was not asked for.** A per-filing value
        # points at no section in particular, and silently opening the first one
        # made every point in the book look as though it meant Item 1.
        if section is None:
            raise ValueError(
                f"{document} has {len(sections)} sections and this value points at no one of them; "
                "ask for a section by name"
            )
        page = read_section(self.store, self.project, document, section)
        return {
            "document": document,
            "sections": [s["section"] for s in sections],
            "section": page["section"],
            "rule": page.get("rule"),
            # Where this page sits inside the section, and inside the filing it
            # came from. Qanat records both; the panel shows the filing's own.
            "chars": page["chars"],
            "document_chars": page["document_chars"],
            "page": page.get("page"),
            "of_pages": page.get("pages"),
            "text": page["text"],
        }


class progress:  # noqa: N801 - an adapter is named for what it watches
    """Work items moving through Qanat's stages, while Qanat is doing the work.

    Qanat ingests in its own process and writes down how far each filing got.
    This polls **its own reading surface** and emits a step whenever something
    moved -- so a watcher sees the corpus fill rather than a spinner.

    A filing that stops in place is not the same as one that finished, and the
    view must be able to tell them apart, so every step carries the filing's
    four counts rather than a percentage.
    """

    view = "progress"

    #: held -> sections found -> facts derived -> metrics built.
    STAGES = ("held", "sections", "facts", "metrics")

    def __init__(self, project_path: str, filer: str | None = None, poll: float = 1.0,
                 rounds: int = 600):
        from qanat.project import load
        from qanat.store import Store

        self.project, self.root = load(project_path)
        self.store = Store(self.project.store_url(self.root))
        self.filer = filer
        self.poll = float(poll)
        self.rounds = int(rounds)
        self.stage = f"qanat · ingesting{f' · {filer}' if filer else ''}"

    def _snapshot(self) -> dict[str, dict[str, float]]:
        """Every held filing and how far it got, through Qanat's own tools.

        **The store is reopened every round.** A connection opened while the
        project was empty went on reporting an empty project after the ingest
        had landed four filings -- a watcher that cannot see the work it was
        pointed at is worse than no watcher.
        """
        from qanat.catalog import progress as filing_progress
        from qanat.reading import list_companies
        from qanat.store import Store

        self.store = Store(self.project.store_url(self.root))

        if self.filer:
            filers = [self.filer]
        else:
            # An empty project has no companies table yet. Nothing to watch is a
            # state to sit in, not an error -- the first filing to land answers.
            try:
                filers = [c["ticker"] or c["cik"]
                          for c in list_companies(self.store, self.project)["companies"]]
            except Exception:
                filers = []
        out: dict[str, dict[str, float]] = {}
        for who in filers:
            try:
                found = filing_progress(self.store, self.project, who)
            except Exception:
                continue
            for filing in found["filings"]:
                out[filing["document"]] = {
                    "held": 1.0 if filing.get("raw") else 0.0,
                    "sections": float(filing.get("sections") or 0),
                    "facts": float(filing.get("facts") or 0),
                    "metrics": float(len(filing.get("metrics") or [])),
                }
        return out

    def steps(self):
        import time

        seen: dict[str, dict[str, float]] = {}
        n = 0
        for _ in range(self.rounds):
            now = self._snapshot()
            for document, counts in now.items():
                if seen.get(document) == counts:
                    continue
                seen[document] = counts
                yield Step(
                    stage=self.stage,
                    step=n,
                    t=time.strftime("%H:%M:%S"),
                    values={"items": float(len(now))},
                    state=counts,
                    view=self.view,
                    ref=f"qanat:{document}",
                    item=document,
                )
                n += 1
            time.sleep(self.poll)

    def describe(self, ref: str) -> dict:
        return metric.describe(self, ref)  # same corpus, same two layers

    def resolve(self, ref: str, section: str | None = None) -> dict:
        return metric.resolve(self, ref, section)

    def _document(self, ref: str) -> str:
        return metric._document(self, ref)

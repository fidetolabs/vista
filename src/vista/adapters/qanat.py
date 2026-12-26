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

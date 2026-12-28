"""The workspace: several widgets on one screen, one stream each.

**One widget is one source plus one view, and it owns its own clock.** The
single-view page could assume one ``/events`` because there was one of
everything; a workspace cannot. A Qanat ingest polls a store on a one-second
round and a Lemma filter releases an observation every 200ms: they do not share
a clock, and -- the part that decides this design -- one must not be able to
stall the other. A shared clock pulls one step at a time from one iterator, so
the slowest source in the room sets the pace for every widget in it.

So a widget is the unit of isolation, not just of layout:

* its own :class:`~vista.clock.Clock`, so its tick, its speed, its pause and its
  restart are its own;
* its own producer task, so a source that blocks for a second blocks nobody
  else;
* its own stream, so a browser that loses one connection loses one panel.

**A widget that finishes does not disappear.** Running, finished and failed are
three states of the same widget, and the result is what that widget becomes.
The clock keeps the session's ring after the run ends, so a reload gets the
finished widget's whole result back out of it rather than an empty box.

Nothing here computes anything, and nothing here starts a process. A widget
names a source; the source reads a tool that somebody else ran.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable

from vista.clock import Clock
from vista.session import Session

#: What a panel is, right now, in one word the page can print and a test can
#: assert. **The core widgets are always on the screen**: the layout declares
#: them and the page paints all of them immediately, so a panel is never
#: created when work starts and never removed when work stops. That makes the
#: honest question "what is this panel showing", not "is this panel here":
#:
#: * ``idle``     -- declared, connected, and nothing has ever been fed to it.
#: * ``live``     -- steps are arriving now.
#: * ``holding``  -- it has past values and nothing new; it says so and keeps
#:                   showing them rather than blanking or claiming to be live.
#: * ``finished`` -- the run ended; the result is what this widget now is.
#: * ``failed``   -- the source broke, and only this panel is marked.
PRESENCE = ("idle", "live", "holding", "finished", "failed")

#: The process step a source belongs to when the layout does not say. A reader
#: who opens Vista with nothing running must still learn what the pipeline IS --
#: every stage named, in order, with what feeds what -- so a panel always
#: belongs to a stage, whether or not anything has ever been fed to it.
STAGE_OF_SOURCE = {
    "qanat-progress": "ingestion",
    "qanat-pipeline": "ingestion",
    "qanat": "facts and metrics",
    "lemma": "analysis",
    "jsonl": "a program of his own",
}

#: The three kinds of component a screen holds. A widget declares which it is,
#: and the page places it accordingly -- status at the top of a column, data in
#: the body, a chart where a finished result belongs. Vista draws status and
#: data itself (motion or state); a chart is drawn by Vela and embedded.
KINDS = ("status", "data", "chart")

#: Keys a layout may not set, because they belong to the server and not to one
#: widget. Named, so refusing one can say why.
SERVER_ONLY = ("command", "port", "host", "allow_host")


class LayoutRejected(ValueError):
    """A layout that cannot be built, refused in words that name the mistake.

    A workspace is retyped rarely and read often, so a typo in it surfaces
    hours later as a panel that shows nothing. It is refused at load instead,
    by name: which widget, which key, and what the known ones are.
    """


@dataclass(frozen=True)
class WidgetSpec:
    """One widget, as it was written down: a source, a view and nothing drawn.

    ``options`` are the source's own flags, exactly as the command line spells
    them -- a layout file is the same vocabulary saved, not a second one.
    """

    id: str
    source: str
    title: str = ""
    kind: str = "data"
    #: Which step of the process this panel is. Named even when idle: the
    #: screen has to teach the pipeline, not just display it when it moves.
    stage: str = ""
    #: The panels this one feeds, by id. What feeds what is the other half of
    #: what a reader learns from a screen at rest.
    feeds: tuple[str, ...] = ()
    tick: float | None = None
    options: dict[str, Any] = field(default_factory=dict)

    def process_stage(self) -> str:
        return self.stage or STAGE_OF_SOURCE.get(self.source, self.source or "view")

    def watching(self) -> str:
        """What this widget is watching, in words, before anything has run.

        A widget must be able to say what it points at while it is still
        connecting -- a panel that only names itself once data arrives cannot
        say anything at all when data never does.
        """
        target = (
            self.options.get("project")
            or self.options.get("stream")
            or self.options.get("data")
            or ""
        )
        method = self.options.get("method") if self.source == "lemma" else None
        label = " ".join(part for part in (self.source, method) if part)
        return f"{label} · {target}" if target else label


def read_layout(path: str | Path) -> tuple[str, list[WidgetSpec]]:
    """A saved layout: the screen he keeps, rather than flags he retypes.

    YAML or JSON -- the same mapping either way, because a layout worth keeping
    should not also be a format decision.
    """
    text = Path(path).read_text(encoding="utf-8")
    try:
        if str(path).endswith(".json"):
            document = json.loads(text)
        else:
            import yaml

            document = yaml.safe_load(text)
    except Exception as exc:
        raise LayoutRejected(f"{path} is not readable as a layout: {exc}") from None
    if not isinstance(document, dict):
        raise LayoutRejected(
            f"{path} must hold a mapping with a 'widgets' list, "
            f"got {type(document).__name__}"
        )
    title = str(document.get("title") or Path(path).stem)
    widgets = document.get("widgets")
    if not isinstance(widgets, list) or not widgets:
        raise LayoutRejected(f"{path} names no widgets; a workspace needs at least one")
    return title, [specify(entry, at=f"{Path(path).name} widget {n + 1}")
                   for n, entry in enumerate(widgets)]


def specify(entry: Any, *, at: str) -> WidgetSpec:
    """One layout entry into one spec, refusing what cannot be built.

    The known source names and the known options are read off the command line
    parser rather than listed again here: a flag that works when typed works
    when saved, and neither list can drift from the other.
    """
    if not isinstance(entry, dict):
        raise LayoutRejected(f"{at}: a widget must be a mapping, got {type(entry).__name__}")
    entry = dict(entry)
    source = entry.pop("source", None)
    if not source:
        raise LayoutRejected(f"{at}: no source given; a widget is a source plus a view")
    known_sources = source_names()
    if source not in known_sources:
        raise LayoutRejected(
            f"{at}: unknown source {source!r}; this build knows {', '.join(known_sources)}"
        )
    widget_id = str(entry.pop("id", "") or source)
    title = str(entry.pop("title", "") or "")
    kind = str(entry.pop("kind", "") or "data")
    if kind not in KINDS:
        raise LayoutRejected(
            f"{at}: unknown kind {kind!r}; a component is one of {', '.join(KINDS)}"
        )
    stage = str(entry.pop("stage", "") or "")
    feeds = entry.pop("feeds", ()) or ()
    if isinstance(feeds, str):
        feeds = [part.strip() for part in feeds.split(",") if part.strip()]
    if not isinstance(feeds, (list, tuple)) or any(not isinstance(f, str) for f in feeds):
        raise LayoutRejected(
            f"{at}: feeds must be widget ids -- which panels this one feeds, got {feeds!r}"
        )
    tick = entry.pop("tick", None)
    if tick is not None:
        try:
            tick = float(tick)
        except (TypeError, ValueError):
            raise LayoutRejected(f"{at}: tick must be a number, got {tick!r}") from None
    allowed = option_names()
    unknown = sorted(set(entry) - allowed)
    if unknown:
        raise LayoutRejected(
            f"{at}: unknown option(s) {', '.join(unknown)}; "
            f"a widget's options are the source's own flags ({', '.join(sorted(allowed))})"
        )
    return WidgetSpec(
        id=widget_id, source=source, title=title, kind=kind, stage=stage,
        feeds=tuple(feeds), tick=tick, options=entry,
    )


def specify_flag(text: str, *, at: str) -> WidgetSpec:
    """``--watch source=lemma,data=data/nile.csv`` -- the one-off case.

    Repeated ``--watch`` flags are how a screen is tried out; a layout file is
    how one worth keeping comes back tomorrow.
    """
    entry: dict[str, Any] = {}
    for part in text.split(","):
        part = part.strip()
        if not part:
            continue
        if "=" not in part:
            raise LayoutRejected(
                f"{at}: {part!r} is not key=value; a watch reads like "
                "source=lemma,data=data/nile.csv"
            )
        key, value = part.split("=", 1)
        entry[key.strip().replace("-", "_")] = _scalar(value.strip())
    return specify(entry, at=at)


def _scalar(text: str) -> Any:
    """What a flag's value means. A number stays a number; a word stays a word."""
    for cast in (int, float):
        try:
            return cast(text)
        except ValueError:
            continue
    if text.lower() in ("true", "false"):
        return text.lower() == "true"
    return text


def _defaults():
    from vista.cli import build_parser

    return build_parser().parse_args(["serve"])


def source_names() -> tuple[str, ...]:
    """The sources this build can watch, as the command line declares them."""
    from vista.cli import SOURCES

    return SOURCES


def option_names() -> set[str]:
    """Every per-source flag, which is every option a widget may carry."""
    return set(vars(_defaults())) - set(SERVER_ONLY) - {"source", "tick"}


def qanat_status(project: str, *, metric: str = "filing_tone", filer: str | None = None):
    """The default screen: where Qanat's data stands, in three panels.

    **Qanat holds the data; Lemma and Vela process and draw it.** So a Vista
    opened with no layout shows Qanat's own status -- the project's graph, the
    filings moving through their stages, and the metric that comes out the far
    end -- rather than a demo series. It is the same vocabulary as a saved
    layout: this function writes the file he would have written.
    """
    options = {"project": project}
    return [
        WidgetSpec(
            id="pipeline", title="the project's own graph", kind="status",
            source="qanat-pipeline", stage="ingestion", feeds=("filings",),
            options=dict(options),
        ),
        WidgetSpec(
            id="filings", title="filings moving through their stages", kind="data",
            source="qanat-progress", stage="ingestion", feeds=("metric",),
            options={**options, **({"filer": filer} if filer else {})},
        ),
        WidgetSpec(
            id="metric", title=f"{metric}, as Qanat recorded it", kind="data",
            source="qanat", stage="facts and metrics",
            options={**options, "metric": metric, **({"subject": filer} if filer else {})},
        ),
    ]


def build_adapter(spec: WidgetSpec):
    """The spec's source object, built by the command line's own builder.

    Vista learns no tool here either: the same function that turns flags into
    an adapter turns a saved widget into one.
    """
    from vista.cli import build_source

    args = _defaults()
    args.source = spec.source
    for key, value in spec.options.items():
        setattr(args, key, value)
    try:
        return build_source(args)
    except SystemExit as exc:          # the builder's own refusal, re-aimed
        raise LayoutRejected(f"widget {spec.id!r}: {exc}") from None


class Widget:
    """One source, one view, one clock, one stream.

    The clock is per widget and not per server. That is the whole point: this
    widget's pause is its own, and this widget's slow round is its own too.

    A widget is built from a session factory rather than from an adapter, so
    the single-view page is one unnamed widget and a workspace is several named
    ones, over the same routes. A status panel or an embedded Vela chart is a
    widget with another view: another entry in this table, not another server.
    """

    def __init__(
        self,
        spec: WidgetSpec,
        make_session: Callable[[], Session],
        *,
        tick: float = 0.2,
        rebuild: Callable[[dict], Session] | None = None,
        resolve: Callable[..., dict] | None = None,
        describe: Callable[..., dict] | None = None,
        shape: Callable[[], dict] | None = None,
        log: Callable[[int], dict] | None = None,
    ) -> None:
        self.spec = spec
        self.id = spec.id
        self.source: Any = None
        self.title = spec.title or spec.id
        self.watching = spec.watching()
        self.stage = spec.process_stage()
        self.clock = Clock(
            make_session,
            tick=spec.tick if spec.tick is not None else tick,
            rebuild=rebuild,
        )
        # The doors a source may open, asked for by name rather than assumed.
        self.resolve = resolve
        self.describe = describe
        self.shape = shape
        self.log = log

    @classmethod
    def of(
        cls,
        spec: WidgetSpec,
        source: Any,
        *,
        tick: float = 0.2,
        rebuild: Callable[[dict], Session] | None = None,
    ) -> Widget:
        """A widget around one adapter, taking whichever doors it opens."""
        widget = cls(
            spec,
            lambda: Session(source, capacity=20_000),
            tick=tick,
            rebuild=rebuild,
            resolve=getattr(source, "resolve", None),
            describe=getattr(source, "describe", None),
            shape=getattr(source, "shape", None),
            log=getattr(source, "log", None),
        )
        widget.source = source
        widget.title = spec.title or getattr(source, "stage", spec.id)
        return widget

    @classmethod
    def around(cls, make_session: Callable[[], Session], **hooks) -> Widget:
        """The single-view page: one widget that nobody has to name."""
        return cls(WidgetSpec(id="view", source="", title=""), make_session, **hooks)

    def state(self) -> dict:
        return self.clock.state()

    def presence(self, state: dict | None = None) -> str:
        """Which of :data:`PRESENCE` this panel is in, decided server-side.

        The page must not have to infer "never fed" from "no data yet": those
        are the same picture and opposite facts, and a fixed frame of panels
        means every panel has to answer the question at every moment, including
        before anything has run at all.
        """
        state = state or self.clock.state()
        if state["failed"]:
            return "failed"
        if state["finished"]:
            return "finished"
        if not state["step"]:
            return "idle"
        # The source's own word beats the clock's: a stalled stream is open,
        # and what the panel is showing is the past, labelled as the past.
        return "holding" if state["source_status"] == "stalled" else "live"

    def describe_self(self) -> dict:
        """What the page needs to build this panel, before any step arrives.

        It says what it is watching and whether it is still running, because
        four panels that all say "live" with one of them silently dead is the
        failure this screen must not have.
        """
        state = self.clock.state()
        return {
            "id": self.id,
            "title": self.title,
            "kind": self.spec.kind,
            "source": self.spec.source,
            "watching": self.watching,
            "view": state["view"],
            # The process step this panel is, which it has whether or not it
            # has ever been fed, and the adapter's own words for itself, which
            # it only has once it exists.
            "stage": self.stage,
            "feeds": list(self.spec.feeds),
            "source_stage": state["stage"],
            "presence": self.presence(state),
            "running": not state["finished"],
            "finished": state["finished"],
            "failed": state["failed"],
            "step": state["step"],
            "source_status": state["source_status"],
            "doors": sorted(
                name for name in ("resolve", "describe", "shape", "log")
                if getattr(self, name) is not None
            ),
        }


class UnknownWidget(KeyError):
    """A widget asked for by a name this screen does not have."""


class Workspace:
    """The screen: widgets in the order they were written down.

    The page decides grid or tabs from its own width -- that is a reading of
    the screen, not a setting somebody has to keep.
    """

    def __init__(self, title: str, widgets: Iterable[Widget]) -> None:
        self.title = title
        self.widgets: dict[str, Widget] = {}
        for widget in widgets:
            if widget.id in self.widgets:
                raise LayoutRejected(
                    f"two widgets are both called {widget.id!r}; "
                    "a widget's id is how the page asks for its stream"
                )
            self.widgets[widget.id] = widget
        for widget in self.widgets.values():
            for fed in widget.spec.feeds:
                if fed not in self.widgets:
                    known = ", ".join(self.widgets)
                    raise LayoutRejected(
                        f"widget {widget.id!r} feeds {fed!r}, which is not on this "
                        f"screen; its panels are {known}"
                    )

    @classmethod
    def build(
        cls, title: str, specs: Iterable[WidgetSpec], *, tick: float = 0.2,
    ) -> Workspace:
        """Build every widget's source up front, so a bad one is refused now.

        A source that cannot open is a layout mistake, and a layout mistake
        belongs on the command line at start-up rather than in a panel that
        shows nothing an hour later.
        """
        from vista.cli import make_rebuild

        widgets = []
        for spec in specs:
            source = build_adapter(spec)
            widgets.append(Widget.of(spec, source, tick=tick, rebuild=make_rebuild(source)))
        return cls(title, widgets)

    def widget(self, widget_id: str) -> Widget:
        try:
            return self.widgets[widget_id]
        except KeyError:
            known = ", ".join(self.widgets) or "no widgets"
            raise UnknownWidget(
                f"no widget named {widget_id!r}; this screen has {known}"
            ) from None

    def process(self) -> list[dict]:
        """The whole pipeline, in order, as stages and what each feeds.

        **The screen teaches the process even at rest.** Somebody who opens
        Vista while no agent is running should still learn what the pipeline is
        and where work will appear, so the stages are read off the layout --
        which is written down -- rather than off traffic, which may never come.
        """
        stages: list[dict] = []
        for widget in self.widgets.values():
            found = next((s for s in stages if s["stage"] == widget.stage), None)
            if found is None:
                found = {"stage": widget.stage, "widgets": [], "feeds": []}
                stages.append(found)
            found["widgets"].append(widget.id)
            for fed in widget.spec.feeds:
                downstream = self.widgets[fed].stage
                if downstream not in found["feeds"]:
                    found["feeds"].append(downstream)
        return stages

    def describe(self) -> dict:
        """The screen as one document: every panel, always, and the process.

        It carries no values. Every number a panel shows arrives on that
        panel's own stream, including the past ones a reload replays.
        """
        return {
            "title": self.title,
            "process": self.process(),
            "widgets": [w.describe_self() for w in self.widgets.values()],
        }

    async def stop(self) -> None:
        for widget in self.widgets.values():
            await widget.clock.stop()

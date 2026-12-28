# Vista

**Vista is the visual layer for AI agents — it shows which tools they call, how far each has got,
and what came out.**

When an agent does research it collects data, runs methods over it and draws charts, with a
different tool for each. Past a certain complexity none of that can be followed through a chat
window. Vista puts it on one screen, live in a browser: a filter's estimate and the band of
uncertainty around it, a series being cut into segments as the boundaries are decided, fitted axes
turning as points arrive, filings moving through the stages of an ingestion.

**Vista computes nothing.** Every number it draws comes from the tool's own shipped code, so what
you are watching is the real thing and not Vista's idea of it.

## What a screen holds

- **status** — the agent, its work, and the tools it is calling: running, how far, finished, failed.
- **data** — what the work produced, while it is being produced.
- **charts** — a finished result, drawn by [Vela](https://github.com/fidetolabs/vela) and shown here.

## The rule for every view

**A view shows motion or state, or it belongs in [Vela](https://github.com/fidetolabs/vela).**

A value arriving, a model updating, a job progressing, a parameter moving — those are Vista. A
finished series drawn once is a chart; Vela draws charts and owns how they look, and Vista shows
Vela's chart rather than drawing its own.

### Which of the two draws what

The line is not a style preference, and it is the ground a future view is refused on:

| | Vista | Vela |
|---|---|---|
| **draws** | motion and state: a value arriving, a band widening, segments being cut, axes turning, filings moving through stages | the finished result: the chart, its geometry, its colours, its animation, its design |
| **when** | while the work is happening | after the motion has stopped |
| **holds** | what it was told, as told — statuses, times, refs | the chart's own state, which never leaves it |
| **on this screen** | the stage rail, the call list, the work surface, the log | one chart, in a frame, live from Vela's own server |

So a proposal for a new Vista view answers one question: *is this motion or state?* If it is a
finished picture of numbers that have stopped moving, the answer is **Vela draws it here** — Vista
asks Vela through its MCP tools and frames what comes back.

**A chart on a Vista screen is Vela's page, embedded.** The agent calls Vela's `create_chart`;
Vela hands back `embed_url`, its own handle for that one chart —
`vela://127.0.0.1:8799/v/<token>/c/<chart>`. The harness emits that as the call's `ref`, Vista
stores it untouched, and the screen frames `http://…` the handle names. Vista reads no number out
of it, re-plots nothing, and adds no chart library:

- **one chart, not a dashboard** — the surface shows what *one* call produced; a dashboard holds
  every call's charts.
- **the address comes from the call's own `ref`** — the emitter already writes `ref` for *what this
  call produced*, and a chart is one of the things a call can produce.
- **after a restart, the address comes back and Vela is never asked to re-serve** — `ref` is already
  kept in the record, so the chart is still on the screen (A16). If the Vela that drew it has gone,
  the screen says *Vela is not serving this chart* in words. **It never shows a dead frame, and it
  never starts Vela.**

## It knows no tool

A source plugs in by emitting one small message per step:

```json
{
  "stage": "kalman_filter",
  "step": 12,
  "t": "1883",
  "values": {"observation": 1040.0},
  "state": {"filtered_mean": 1097.9, "variance": 4002.6, "gain": 0.21},
  "view": "line_band",
  "ref": null
}
```

`ref` is opaque. Vista never reads it; it hands it back to the adapter that produced it, which is
how a point can be asked where it came from.

Adapters translate for:

- **[Lemma](https://github.com/fidetolabs/lemma)** — imported and called directly. Lemma's functions
  already return a value for every point, so the adapter calls the shipped function on the data up
  to step *n* and emits the newest element. No change to Lemma.
- **[Qanat](https://github.com/fidetolabs/qanat)** — polled through its own tools while it ingests.
- **Any program that can print JSON lines** — one object per step, in the shape above.

## Watch one

```sh
uv run vista serve --data data/nile.csv --value value --label time
```

Open `http://127.0.0.1:8770`.

To watch it from another device on your own private network, bind that one interface:

```sh
uv run vista serve --data data/nile.csv --value value --label time --host 100.x.y.z
```

`--host` defaults to loopback and `0.0.0.0` is refused: remote viewing is opt-in, and the `Host`
guard accepts only the address it was told to serve. On macOS, a non-Apple interpreter bound to a
non-loopback address is blocked by the Application Firewall — Vista probes its own served address
and prints the two `sudo` lines that fix it rather than leaving you to find out from the other
machine. The page draws the observations as they arrive, the filter's estimate
following them, and the band of how sure it is — one message per observation, pushed over a
connection that stays open.

## The controls

Play, pause, **step one observation**, and speed sit above the plot, with every parameter the
source exposes shown as a dial you can type into. Stepping is the one that teaches: one
observation at a time is how you see what the method did with it.

The clock is the server's, not the page's — two browsers pointed at one Vista see the same step
number, and a control posted in one shows up in both. Moving a dial re-runs from the first
observation and **says on the page that it did**; a redraw that silently mixed two parameter
values would be the worst defect this product could ship.

## Watch the whole run

**One screen, and its subject is the run.** Not a grid of panels: the stages the agent's own
emitter declares, the calls inside the stage you pin, what the one call you select produced, and a
log that is one line per tool result in the emitter's own words.

```sh
uv run vista run --agent /tmp/vista-run.jsonl --port 8770
```

The agent reports itself in JSON lines — a declaration per MCP server, then one line per tool call
as it moves:

```json
{"server": "qanat", "phase": "ingestion", "tools": ["find_filings", "ingest_filings"]}
{"server": "qanat", "tool": "find_filings", "call": 0, "at": "14:01:52", "status": "running", "progress": 0.0}
{"server": "qanat", "tool": "find_filings", "call": 0, "at": "14:01:58", "status": "finished", "ref": "qanat:selection/4f1a"}
```

`phase` is the emitter's own word for where a server sits in the chain — ingestion, analysis,
charts — and it is what the stage rail is built from. Vista times nothing and invents no status:
every timestamp, percentage and failure reason on the screen came off one of those lines, and a
duration is the difference between two of the emitter's own timestamps, labelled as such.

### The other side of the pipe: how a harness emits

**The emitter lives in the harness, by design.** Vista does not reach into an agent and no MCP tool
starts Vista — so the lines above are printed by whatever is doing the work. `vista.emit` is the
smallest honest thing that prints them: pure standard library, no dependency on the web app,
importable without starting anything.

```python
from vista.emit import Emitter

emit = Emitter("/tmp/vista-run.jsonl")          # a path, a FIFO, "-", an open stream, or None
emit.declare("lemma", tools=["kalman_filter"], phase="analysis")

with emit.call("lemma", "kalman_filter") as call:
    result = kalman_filter(values, process_variance=1469.1, measurement_variance=15099.0)
    call.produced("lemma:kalman/100")           # opaque; Vista hands it back unread
```

`running` goes out on the way in, `finished` on the way out, and `failed` with **the exception's own
text** if the call raised — which is then re-raised untouched, because a watcher must not change
what the harness does. `call.progress(0.55)` reports a number the caller measured; a number nobody
reported is absent rather than a helpful zero. `emit.start(...)` / `.finish()` / `.fail(reason)` is
the same thing without the `with`, for a harness whose calls do not nest.

Every field written is the caller's own: the server it called, the tool it called, the order it
called them in, its own clock, its own progress, its own error text. **The emitter derives nothing
and invents nothing**, and an agent's narration is never a tool result — only the call is.

Three promises it keeps, because an instrument that costs you your run is worse than no instrument:

- **A missing reader never breaks the caller's work.** A sink whose directory does not exist, a FIFO
  nobody is reading, a Vista that was never started: the line is dropped and counted (`emit.stats()`
  says how many and why), nothing is created and nothing is raised.
- **It never blocks.** A FIFO is opened non-blocking, so a pipe with no reader costs a dropped line
  and not a stalled research run.
- **One line, one flush.** A line still in a buffer is a call the screen does not have.

Switching the instrument off is `Emitter(None)`, and it is the only line of a harness that changes.

**The two servers declare themselves from themselves.** `vista.servers` reads each server's own MCP
tool registry at call time rather than carrying a list of names that would be right the day it was
typed:

```python
from vista.servers import declare_lemma, declare_vela

declare_lemma(emit)    # lemma.server.mcp's own tools, phase "analysis"
declare_vela(emit)     # vela.server.create_mcp(...)'s own tools, phase "charts"
```

Reading a registry starts no server and binds no port. If a server is not importable here the
declaration carries an **empty** tool list — *this server is here and I could not enumerate it* is
true; a remembered list of names is not. (Vela is an opt-in extra: `uv sync --extra vela`.)

### A worked example: Lemma and Vela, for real

`examples/emit-lemma-vela.py` is a harness, not a demo. It calls Lemma's own MCP tools over the real
Nile series in `data/nile.csv`, hands the filtered means to Vela's own chart tools, and asks Lemma
for a fit it will refuse — so the failure on the screen is Lemma's own sentence.

```sh
uv run vista run --agent /tmp/vista-run.jsonl --port 8797    # one terminal
uv run python examples/emit-lemma-vela.py /tmp/vista-run.jsonl
uv run python examples/emit-lemma-vela.py                    # the same work, emitting nothing
```

Add `--vela-port 8799 --hold 600` and the harness launches **a real Vela** as its own stdio MCP
server, so the chart it draws has a live address and the screen frames it:

```sh
uv run python examples/emit-lemma-vela.py /tmp/vista-run.jsonl --vela-port 8799 --hold 600
```

Launching Vela is the *harness's* doing, not Vista's. Vista frames what a running Vela serves and
says so plainly when nothing is listening — it starts no process, ever.

### The four regions, all four legible with nothing running

| | |
|---|---|
| **the stage rail** | every stage, in order, with its tool-call count and its worst status. Click one to pin it |
| **the call list** | every call in the pinned stage: server, tool, order, the emitter's own times, status. **A declared tool nobody has called is listed as idle, never hidden** |
| **the work surface** | what the ONE selected call produced — one thing at a time, because one thing is being looked at. Under it, **the finished chart, drawn by Vela and framed here** |
| **the log** | one line per tool result, in the emitter's words. Not narration |

### Nothing leaves the screen until you clear it

Vista keeps a record of what it was told, outside the checkout, and **paints the screen from it
before any agent connects**. Open Vista on a machine where a run finished yesterday and the whole
run is there: every server, every tool, every call, the failure and its reason.

```sh
uv run vista run --store ~/.local/share/vista/vista.sqlite3   # the default
uv run vista run --agent - --no-store                         # keep no record
```

A new run **appends**. The only thing that empties anything is the `reset…` button on the screen,
and it is mapped to the store's own four named resets — all, status, results, layout — so no run,
no restart and no reconnect can reach them.

### The agent composes the screen, and Vista still starts nothing

A running Vista has **one write door**, `POST /compose`. An agent that decides mid-question that
you should also see something — *"I should show the progress not only for ingestion but also the
model processing, and show the result when each one is done"* — adds it to the screen you are
already watching. It arrives without a reload.

```sh
# you start Vista. nothing else ever does.
uv run vista run --agent /tmp/vista-run.jsonl --port 8805
```

```sh
curl -sS localhost:8805/compose -H 'content-type: application/json' -d '{
  "title": "the filings, ingested and read",
  "watch": [
    {"id": "progress", "source": "qanat-progress", "stage": "ingestion",
     "tool": "qanat/ingest_filings", "project": "~/projects/filings"},
    {"id": "result", "source": "qanat", "stage": "facts and metrics",
     "tool": "qanat/read_metric_timeline", "project": "~/projects/filings",
     "metric": "filing_tone"}
  ]
}'
```

`GET /compose` reads back the screen in force. `examples/compose_screen.py` is the same thing from
the agent's side.

Four things the door is answerable for:

- **It starts nothing, and nothing starts it.** Vista is a command-line process you started. The
  door is addressed, never spawned; an agent that finds nothing listening is told nothing is
  listening, given the command *you* would run, and starts nothing itself. No MCP tool starts,
  stops or supervises Vista.
- **A posted screen names sources and carries no values.** A stream says which source to watch and
  which tool a surface draws for. A stream carrying `values`, `series`, `points`, `rows`, `result`
  or a chart's data is refused — a layout that could hold numbers is a way to draw something no
  tool computed.
- **An unknown name is refused in a sentence, never invented.** `{"source": "qanat-magic"}` comes
  back as *unknown source 'qanat-magic'; this build knows lemma, jsonl, agent, qanat,
  qanat-progress, qanat-pipeline, qanat-run* — not as an empty panel, and not as a guess.
- **What was posted survives a restart**, because it is kept in the same record as everything else;
  only `reset layout` (or `reset all`) clears it. A post adds to the screen by default; `"replace":
  true` drops the streams it does not name, and a stream that is **mid-run and unchanged keeps its
  clock** rather than being restarted under you.

### Other streams on the same screen

A stream that watches a tool's actual output becomes the work surface for that tool's calls. The
per-stream plumbing is what it always was: **one source, one clock, one connection each**, so a
Qanat ingest cannot stall a Lemma filter and a source that dies marks only itself.

```sh
uv run vista run examples/research.yaml --agent /tmp/vista-run.jsonl
```

A layout is the command line's own vocabulary, saved — every option under a stream is the flag that
source already takes, and `tool:` says which tool's calls it draws:

```yaml
title: research
widgets:
  - id: nile
    title: the Nile, filtered
    stage: analysis
    source: lemma
    method: kalman_filter
    data: data/nile.csv
    label: time
    tool: lemma/kalman_filter
```

For a screen you are only trying out, repeat `--watch` instead:

```sh
uv run vista run --agent /tmp/vista-run.jsonl \
  --watch "source=lemma,id=nile,method=kalman_filter,data=data/nile.csv,label=time,tool=lemma/kalman_filter"
```

With no layout and no `--watch`, `--project` opens Qanat's own status as the surfaces: the
project's own graph, its filings moving through their stages, and the metric that comes out the
far end.

```sh
uv run vista run --project ~/projects/filings
```

Each stream says which of five states it is in, and the screen says which rather than letting the
page guess from an absence:

| | |
|---|---|
| **idle** | nothing has ever been fed to it |
| **live** | steps are arriving now |
| **holding** | it has past values and nothing new, and it says that is the past |
| **finished** | the run ended, and the result is what it now is |
| **failed** | that source broke — and only that stream is marked |


## Watch a series being cut into segments

```sh
uv run vista serve --data data/nile.csv --value value --label time \
  --method detect_mean_shifts --penalty 20000
```

Amber lines are the boundaries the optimal partition has decided **so far**, and the blue line is
the level each observation believes it is on. When a later observation makes the partition move a
boundary it already had, the page says so in words — that reversal is the most instructive thing a
change detector does, and a count of boundaries cannot show it. `penalty` and `min segment length`
are dials, so you can watch the same series cut coarsely and finely.

## Watch a cloud, and the axes it fits

```sh
uv run vista serve --data data/iris.csv --label species --method pca_project --components 3
uv run vista serve --data data/iris.csv --label species --method theil_sen_fit \
  --x petal_length --y petal_width
```

The same view behind two different methods: principal axes carrying their share of the variance, or
a Theil–Sen line settling as the cloud fills in. Drag to turn it, and the `3D`/`2D` button flattens
it. A fit the method refuses — two identical x values, say — leaves the point drawn and no line,
rather than inventing one.

## Watch the machine itself

```sh
uv run vista serve --source qanat-pipeline --project /path/to/a/qanat/project
```

The project's own definitions as nodes, its own `reads`/`writes` as edges, laid out by stage — raw,
normalized, features, metrics — with the row counts its tables actually hold and the orchestrator
log as Qanat wrote it. A definition that failed reads as failed, not as idle.

**The watcher stays out of the way.** Qanat's run log is a DuckDB file that takes one holder, so a
watcher that attaches it never lets go and the next real pass is refused — that killed two live
ingests here. The graph is therefore driven by row counts off the tables, which take as many
readers as ask; the log is read only when nothing has moved for a few rounds, and then by a child
process that exits.

## Watch Qanat's filings, and open one

```sh
uv sync --extra qanat
uv run vista serve --source qanat --project /path/to/a/qanat/project --metric filing_tone
```

Each point is one filing. Click it and the panel opens the stored section text with the character
range it came from, the page, and which rule found the boundary — all of it from Qanat's own reading
functions, the ones its MCP tools wrap. Vista never touches Qanat's store files.

## Watch a program Vista has never heard of

Anything that can print a line of JSON can be watched. One object per step, on standard output:

```sh
some-program | uv run vista serve --source jsonl -
```

`-` is standard input; a path reads a file of the same lines instead. Nothing in Vista learns the
program's name — `--source jsonl` is the whole integration.

### The message

One object per line. `stage`, `step` and the numbers are the program's own; Vista adds nothing.

```json
{
  "stage": "ping",
  "step": 12,
  "t": "seq 12",
  "values": {"observation": 10.4},
  "state": {"ttl": 49},
  "view": "line_band",
  "marks": [],
  "item": null,
  "ref": null
}
```

| field | required | what it is |
| --- | --- | --- |
| `stage` | yes | what the program is doing, in its own words. It becomes the heading. |
| `step` | yes | a whole number that **increases**. A step number that repeats or goes backwards is refused with its line number, and the run carries on. |
| `t` | no | the label under the point — a date, a clock time, a sequence number. Defaults to `step`. |
| `values` | no | the numbers that arrived. A number or `null`; `null` draws a gap rather than a guess. |
| `state` | no | what the program knew after that step — an estimate, a count, a gain. Numbers or `null`. |
| `view` | no | one of `line_band`, `segments`, `cloud`, `progress`, `pipeline`. Defaults to `line_band`. |
| `marks` | no | positions the program has **decided**, as indexes into the run (the `segments` view draws them). |
| `item` | no | which work item the step is about, when one program reports on many (the `progress` view groups by it). |
| `ref` | no | opaque. Vista never reads it. |

Unknown fields are refused rather than ignored: a misspelled `vlaues` that drew nothing would be
the kind of silence this product exists not to have.

### What the stream says about itself

A watcher cannot see the other end of a pipe, so `http://127.0.0.1:8770/log` reports two things the
plot cannot:

- **A malformed line, with its line number** — `line 2: not JSON: Expecting value`. The run
  continues; one bad line out of ten thousand must not end a watch, and must not vanish either.
- **Ended, or stalled.** Both look the same on a page — no new point — and they mean opposite
  things. A stream that goes quiet for `--stall-after` seconds (5 by default) reads as `stalled`
  and stays open; only the far end closing reads as `ended`.

### A worked example: ping

`ping` ships with the operating system, knows nothing about Vista, and prints one reply per second —
a real measurement arriving, which is exactly what the view rule asks for. The translation is three
rules of awk on the *other* side of the pipe:

```sh
ping 1.1.1.1 | awk -f examples/ping-to-steps.awk | uv run vista serve --source jsonl -
```

`examples/ping-to-steps.awk` is not part of Vista — it is the ten lines any program writes, in any
language, to speak the step contract. A request that timed out emits a step with a `null`
observation, because a packet that was sent and never answered is a fact and not a gap.

## Status

Early. The step contract, the session, the Lemma adapters, the live page, the Qanat adapters, the
generic JSON-lines adapter, the agent adapter, the run screen, the record that survives a restart,
the emitter a harness prints its own calls with, the controls and all five views are in. An embedded
Vela chart on the work surface is next.

## Install

```sh
git clone https://github.com/fidetolabs/vista.git
cd vista
uv sync --extra dev
uv run pytest
```

## Data

`data/nile.csv` is the annual flow of the Nile at Aswan, 1871–1970 — 100 real recorded measurements,
public domain, and the textbook series for both a scalar Kalman filter and a mean-shift detector.

`data/iris.csv` is Anderson's iris measurements (1935), 150 real flowers with four measured columns —
public domain, and the textbook table for PCA and a fitted line. A cloud needs columns, not one
series, which is why it has its own file.

## License

MIT.

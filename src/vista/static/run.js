// The run screen: one instrument, four readings of one run.
//
// **The subject is the run, not a grid of panels.** The rail is the stages the
// emitter declared, the list is the calls in the pinned stage, the surface is
// what the ONE selected call produced, and the log is one line per tool result
// in the emitter's own words. All four are painted from `/run`, which is
// answerable with nothing running -- that is why a cold open with no agent
// still names every server, every tool and the last thing each was doing.
//
// Vista computes nothing here either. Every status, time, percentage and
// reason below is printed as it arrived; the only text this file contributes
// is the labels on them, and it says whose clock a time came from.
const el = (id) => document.getElementById(id);

const STATUS = ["idle", "running", "finished", "failed"];

const state = {
  doc: null,
  stage: null,        // the pinned stage; null means "follow the newest call"
  pinned: false,      // ...until a person pins one, and then it stays pinned
  call: null,         // the selected call's id
  frame: null,        // the embedded Vela chart on screen, if there is one
  picked: false,
  streams: new Map(), // id -> { steps, items, machine, shape, view, info }
  dirty: null,
};

// --------------------------------------------------------------- the document

async function refresh() {
  const doc = await fetch("/run").then((r) => r.json()).catch(() => null);
  if (!doc || doc.error) {
    el("art").innerHTML = `<p class="empty">${doc ? doc.error : "this screen could not be read"}</p>`;
    return;
  }
  state.doc = doc;
  // A stream the AGENT COMPOSED after this page opened gets its own connection
  // here, and one it retired loses its own: the screen changes under the
  // watcher without a reload, which is the whole of the write door. Streams
  // already open are left exactly as they are.
  follow(doc);
  document.title = `Vista · ${doc.title}`;
  el("title").textContent = doc.title;
  paint();
}

/** Ask again, soon, but not once per step on a busy run. */
function soon() {
  if (state.dirty) return;
  state.dirty = setTimeout(() => { state.dirty = null; refresh(); }, 350);
}

// ------------------------------------------------------------------ painting

function paint() {
  const doc = state.doc;
  if (!doc) return;
  paintTop(doc);
  paintRail(doc);
  const stage = currentStage(doc);
  paintCalls(doc, stage);
  paintSurface(doc);
  paintLog(doc);
}

function currentStage(doc) {
  if (state.pinned && doc.stages.some((s) => s.stage === state.stage)) return state.stage;
  // Nobody has pinned one: follow the stage holding the call that moved LAST,
  // which is not the highest call number -- a second run of call 0 arrives
  // after call 6. An unattended screen looks at the work that is moving.
  const newest = newestCall(doc.calls);
  const fallback = newest ? newest.phase : (doc.stages[0] || {}).stage;
  state.stage = fallback || null;
  return state.stage;
}

/** The call that moved last: arrival order, then call order to break a tie. */
function newestCall(calls) {
  const called = calls.filter((c) => c.order !== null);
  if (!called.length) return null;
  return called.reduce((best, c) =>
    ((c.seen || 0) > (best.seen || 0)
      || ((c.seen || 0) === (best.seen || 0) && c.order > best.order) ? c : best));
}

function paintTop(doc) {
  const stream = doc.stream;
  const led = el("s-led");
  const word = stream.connected
    ? (stream.failed ? "stream failed" : `${stream.name || "stream"} · ${stream.status || stream.presence}`)
    : "no agent connected";
  led.className = "led" + (!stream.connected ? ""
    : stream.failed ? " bad"
      : stream.status === "stalled" ? " warn"
        : stream.status === "ended" ? "" : " on");
  el("s-stream").textContent = word;
  el("s-stream").title = stream.why || "";
  el("s-stages").textContent = doc.stages.length;
  el("s-calls").textContent = doc.counts.calls;
  el("s-running").textContent = doc.counts.running;
  el("s-failed").textContent = doc.counts.failed;
  el("s-idle").textContent = doc.counts.never_called;
  el("s-charts").textContent = doc.counts.charts;
  el("s-charts").title = "charts Vela drew for this run, which Vista frames and never redraws";
  el("s-store").textContent = doc.store
    ? `${doc.store.reports} reports · ${doc.store.runs} runs`
    : "none kept";
  el("s-store").title = doc.store ? doc.store.path : "started with --no-store";
  el("rail-meta").textContent = doc.stages.length
    ? `${doc.counts.servers} servers · ${doc.counts.tools} tools · ${doc.counts.never_called} never called`
    : "no server has been declared to this Vista yet";
}

/** 1 · the rail: every stage, in order, with its count and its worst status. */
function paintRail(doc) {
  const rail = el("rail");
  rail.innerHTML = "";
  if (!doc.stages.length) {
    const box = document.createElement("div");
    box.className = "task s-idle";
    box.innerHTML = "<div class='tn'>the process</div>"
      + "<div class='tt'>no stage yet — a stage appears here for each <code>phase</code> "
      + "an MCP server declares</div>"
      + "<div class='tm'>ingestion → analysis → charts, in the emitter's own words</div>";
    rail.appendChild(box);
    return;
  }
  const pinned = currentStage(doc);
  for (const stage of doc.stages) {
    const node = document.createElement("button");
    node.type = "button";
    node.className = `task s-${stage.status}` + (stage.stage === pinned ? " sel" : "");
    node.innerHTML =
      `<div class="tn">${stage.servers.join(" · ")}</div>`
      + `<div class="tt">${stage.stage}</div>`
      + `<div class="tm">${stage.calls} call${stage.calls === 1 ? "" : "s"}`
      + ` · ${stage.tools} tool${stage.tools === 1 ? "" : "s"}`
      + (stage.idle_tools ? ` · ${stage.idle_tools} never called` : "")
      + "</div>"
      + `<div class="st">${stage.status}</div>`;
    node.title = STATUS.map((s) => `${stage.counts[s] || 0} ${s}`).join(" · ");
    node.addEventListener("click", () => {
      state.stage = stage.stage;
      state.pinned = true;      // pinned means pinned: the screen stops moving
      state.picked = false;
      paint();
    });
    rail.appendChild(node);
  }
}

const SHOWN = (v, digits = 2) =>
  (typeof v === "number" ? Number(v.toFixed(digits)).toString() : null);

function elapsedWords(call) {
  if (typeof call.elapsed !== "number") return null;
  const s = call.elapsed;
  return s >= 10 ? `${Math.round(s)}s` : `${Number(s.toFixed(1))}s`;
}

/** 2 · the call list for the pinned stage, idle tools included. */
function paintCalls(doc, stage) {
  const box = el("calls");
  box.innerHTML = "";
  const mine = doc.calls.filter((c) => c.phase === stage);
  el("cl-name").textContent = stage || "—";
  el("cl-meta").textContent = mine.length
    ? `${mine.filter((c) => c.order !== null).length} called · `
      + `${mine.filter((c) => c.order === null).length} never called`
    : "nothing declared in this stage";
  if (!mine.length) {
    box.innerHTML = "<p class='empty' style='padding:12px'>no tool is known in this stage yet.</p>";
    return;
  }
  if (!state.picked || !mine.some((c) => c.id === state.call)) {
    state.call = (newestCall(mine) || mine[0]).id;
  }
  for (const call of mine) {
    const row = document.createElement("button");
    row.type = "button";
    row.className = `call s-${call.status}` + (call.id === state.call ? " sel" : "");
    const times = call.started_at && call.last_at && call.started_at !== call.last_at
      ? `${call.started_at} → ${call.last_at}`
      : (call.last_at || call.started_at || "no time reported");
    const took = elapsedWords(call);
    row.innerHTML =
      `<div class="c1"><i class="dot"></i>`
      + `<span class="srv">${call.server}</span>`
      + `<span class="nm">${call.tool}</span>`
      + (call.order === null ? "" : `<span class="ord">call ${call.order}</span>`)
      + `<span class="sx">${call.status}</span></div>`
      + `<div class="c2"><span>${times}</span>`
      + (took ? `<span>${took}</span>` : "")
      + (typeof call.progress === "number" ? `<span>${SHOWN(call.progress)}</span>` : "")
      + `</div>`
      + (call.error ? `<div class="out">${call.error}</div>`
        : call.order === null ? `<div class="out">declared, never called</div>`
          : call.ref ? `<div class="out">${call.ref}</div>` : "");
    row.addEventListener("click", () => {
      state.call = call.id;
      state.picked = true;
      paint();
    });
    box.appendChild(row);
  }
}

// ------------------------------------------------------------ 3 · the surface

function selectedCall(doc) {
  return doc.calls.find((c) => c.id === state.call) || null;
}

function row(key, value, extra = "") {
  const known = value !== null && value !== undefined && value !== "";
  return `<div class="kv"><span class="k">${key}</span>`
    + `<span class="v${known ? "" : " none"}">${known ? value : "— not reported"}`
    + `${known && extra ? ` <span class="k" style="flex:none">${extra}</span>` : ""}</span></div>`;
}

function paintSurface(doc) {
  const art = el("art");
  const call = selectedCall(doc);
  if (!call) {
    el("art-name").textContent = "the work surface";
    el("art-meta").textContent = "nothing selected";
    art.innerHTML = idleSurface(doc);
    paintChart(doc, null);
    return;
  }
  el("art-name").textContent = `${call.server} · ${call.tool}`;
  el("art-meta").textContent = call.order === null
    ? "declared, never called"
    : `call ${call.order}${call.run ? ` · run ${String(call.run).slice(0, 8)}` : ""}`;

  const surface = (doc.surfaces || []).find((s) => s.tool === call.key);
  const took = elapsedWords(call);
  let html =
    `<p class="ahead"><span class="tag s-${call.status}">${call.status}</span>`
    + `<b>${call.tool}</b> on <b>${call.server}</b>, `
    + (call.order === null
      ? "declared by that server and never called. It is listed because a tool "
        + "nobody has called yet is a known tool, not an absence."
      : `the call the emitter numbered ${call.order} in this run`
        + (call.reports
          ? `, reported ${call.reports} time${call.reports === 1 ? "" : "s"}.`
          : ", as the stream last reported it."))
    + "</p>";

  if (call.error) {
    html += `<div class="flag"><b>the reason the emitter gave</b>${call.error}</div>`;
  }

  html += "<div class='asec'>what the emitter reported</div>"
    + row("status", call.status)
    + row("call order", call.order === null ? null : call.order)
    + row("first reported at", call.started_at, "the emitter's clock")
    + row("last reported at", call.last_at, "the emitter's clock")
    + row("between those two", took, "from the emitter's own timestamps")
    + row("progress", SHOWN(call.progress))
    + row("what it produced (ref)", call.ref)
    + row("reports kept", call.reports || null)
    + row("last heard from", call.received_at, "Vista's receipt clock");

  // The drawing. It is one of the renderers this page already has: a surface
  // stream draws its own view, and otherwise the call's own reported progress
  // is drawn against the emitter's own clock -- motion, from its numbers.
  if (surface) {
    html += `<div class='asec'>${surface.title || surface.id} — ${surface.view}</div>`
      + `<div class="plot"><canvas id="surface-canvas" width="900" height="260"></canvas></div>`
      + `<p class="empty">drawn from the <code>${surface.id}</code> stream, `
      + `watching ${surface.watching} · ${surface.presence}</p>`;
  } else if ((call.told || []).some((t) => typeof t.progress === "number")) {
    html += "<div class='asec'>how far each report said it had got</div>"
      + `<div class="plot"><canvas id="surface-canvas" width="900" height="200"></canvas></div>`
      + "<p class='empty'>one point per report the emitter sent for this call — its own "
      + "<code>progress</code>, as a percentage, against its own timestamps. "
      + "Vista timed none of it.</p>";
  } else if (call.order !== null) {
    html += "<div class='asec'>how far each report said it had got</div>"
      + "<p class='empty'>the emitter reported no progress for this call"
      + (doc.store ? "." : ", and this Vista keeps no record of its earlier reports (--no-store).")
      + "</p>";
  }

  // The room an embedded Vela chart needs is BELOW this surface, in its own
  // box, so a live view and a finished chart are on the screen at the same
  // time and the chart is not torn down every time this text is repainted.
  art.innerHTML = html;
  drawSurface(call, surface);
  paintChart(doc, call);
}

function idleSurface(doc) {
  return "<div class='empty'><b>Nothing is selected, and nothing is running.</b> "
    + "This screen is one run — an agent's, or a Qanat project's own — read four ways:"
    + "<ul>"
    + "<li><b>the rail</b> — every stage the emitter declares, in order, with its "
    + "tool-call count and its worst status.</li>"
    + "<li><b>the list</b> — every call in the pinned stage: server, tool, order, "
    + "the emitter's own times, status. A declared tool nobody called is listed as idle.</li>"
    + "<li><b>this surface</b> — what the one selected call produced.</li>"
    + "<li><b>the log</b> — one line per tool result, in the emitter's own words.</li>"
    + "</ul></div>"
    + (doc.store
      ? `<p class='empty'>The record is at <code>${doc.store.path}</code>: `
        + `${doc.store.reports} reports over ${doc.store.runs} runs. Nothing leaves this `
        + "screen until it is reset.</p>"
      : "<p class='empty'>This Vista keeps no record (<code>--no-store</code>), so the "
        + "screen starts empty on every restart.</p>")
    + (doc.stream.why ? `<p class='empty'>${doc.stream.why}.</p>` : "");
}

// ------------------------------------------------- 3b · the finished chart
//
// **Vista does not draw this and never re-plots it.** A call's `ref` is the
// emitter's own word for what the call produced; when Vela minted it, the
// server said so by handing back `vela://host/v/<token>/c/<chart>`, and all
// this does is put that address in a frame. Not one number from the chart is
// read here. If Vela is not running, the box says so in words -- a dead frame
// pretending to be a chart is the one thing it must never show.

const PLACEHOLDER = "<b>Vela draws it, Vista embeds it</b>"
  + "no call on this screen has produced a chart yet. When one does, the chart "
  + "Vela drew for it is shown here, live, at whatever size this box is — "
  + "Vista adds no chart of its own.";

/** Which chart belongs on screen: the selected call's, else the newest one. */
function chartFor(doc, call) {
  if (call && call.chart) return { ...call.chart, call: call.id, server: call.server,
    tool: call.tool, order: call.order, at: call.last_at, selected: true };
  return doc.chart ? { ...doc.chart, selected: false } : null;
}

function chartHead(chosen) {
  const who = `${chosen.server} · ${chosen.tool}`
    + (chosen.order === null || chosen.order === undefined ? "" : ` · call ${chosen.order}`);
  return `<div class="charthead"><h3>the finished chart — drawn by `
    + `<b>${chosen.drawn_by}</b></h3>`
    + `<span class="r">${chosen.selected ? "produced by the selected call" : "the last chart this run produced"}`
    + ` · ${who}</span></div>`;
}

function paintChart(doc, call) {
  const box = el("chart");
  const chosen = chartFor(doc, call);
  if (!chosen) {
    state.frame = null;
    box.innerHTML = `<div class="slot">${PLACEHOLDER}</div>`;
    return;
  }
  if (state.frame && state.frame.handle === chosen.handle) {
    // Same chart: leave the frame alone. Re-inserting an iframe reloads it,
    // and a chart that reconnects every few seconds is not a live chart.
    const head = box.querySelector(".charthead");
    if (head) head.outerHTML = chartHead(chosen);
    askVela(chosen, box);
    return;
  }
  state.frame = { handle: chosen.handle, mounted: false, asked: 0 };
  box.innerHTML = chartHead(chosen)
    + `<div class="chartbody" id="chartbody"><p class="empty">asking Vela whether it is `
    + `still serving this chart…</p></div>`
    + `<div class="chartfoot"><code>${chosen.handle}</code><span id="chart-note"></span></div>`;
  askVela(chosen, box);
}

/** Ask Vela, before framing anything, and keep asking while it is framed. */
function askVela(chosen, box) {
  const frame = state.frame;
  if (!frame || performance.now() - frame.asked < 2000) return;
  frame.asked = performance.now();
  fetch(chosen.probe, { cache: "no-store" })
    .then((r) => (r.ok ? r.json() : Promise.reject(new Error(`vela answered ${r.status}`))))
    .then((alive) => {
      if (state.frame !== frame) return;
      mountChart(chosen, box, alive);
    })
    .catch((why) => {
      if (state.frame !== frame) return;
      frame.mounted = false;
      const body = document.getElementById("chartbody");
      // A refused connection and a 404 are different facts and are said as
      // two different sentences: one means Vela is gone, the other means this
      // Vela never drew this chart.
      if (body) body.innerHTML = veladown(chosen, String(why.message || "").startsWith("vela answered")
        ? `Vela ${why.message.slice("vela answered ".length) === "404"
          ? "answered 404: the Vela listening there is not the one that drew this chart"
          : `answered ${why.message.slice("vela answered ".length)}`}`
        : "nothing answered: no Vela is listening there");
      const note = document.getElementById("chart-note");
      if (note) note.textContent = "not reachable";
    });
}

function mountChart(chosen, box, alive) {
  const note = document.getElementById("chart-note");
  if (note) {
    note.textContent = `vela revision ${alive.revision}`;
  }
  if (state.frame.mounted) return;
  const body = document.getElementById("chartbody");
  if (!body) return;
  body.innerHTML = "";
  const frame = document.createElement("iframe");
  // The size is Vista's, which is the one thing about this chart Vela does not
  // decide: the embed page fills the box it is given.
  frame.src = chosen.url;
  frame.title = `a chart drawn by ${chosen.drawn_by}`;
  frame.loading = "eager";
  frame.referrerPolicy = "no-referrer";
  body.appendChild(frame);
  state.frame.mounted = true;
}

/** Said plainly, because Vista does not start Vela and must not pretend. */
function veladown(chosen, reason) {
  return `<div class="flag"><b>Vela is not serving this chart</b>`
    + `Vista asked <code>${chosen.probe}</code> — ${reason}. `
    + `The chart was drawn by Vela and lives in the Vela process that drew it, so `
    + `there is nothing for Vista to show while that process is gone — and Vista does `
    + `not start it: no MCP tool starts or supervises a process. Start Vela again at `
    + `<code>${chosen.origin}</code> and have the agent draw the chart again; this `
    + `screen keeps the address either way.</div>`;
}

/** The one place a canvas is drawn, and it calls views.js rather than drawing. */
function drawSurface(call, surface) {
  const canvas = document.getElementById("surface-canvas");
  if (!canvas) return;
  const frame = {
    ctx: canvas.getContext("2d"),
    w: canvas.width,
    h: canvas.height,
    steps: [],
    items: new Map(),
    machine: new Map(),
    shape: null,
    threeD: false,
    spin: { yaw: -0.6, pitch: 0.5 },
    selection: null,
  };
  let view = "line_band";
  if (surface) {
    const held = state.streams.get(surface.id);
    view = (held && held.view) || surface.view || "line_band";
    if (held) {
      frame.steps = held.steps;
      frame.items = held.items;
      frame.machine = held.machine;
      frame.shape = held.shape;
    }
  } else {
    // The call's own reports as a series: the emitter's progress against the
    // emitter's time. No number here was made by Vista.
    frame.steps = (call.told || [])
      .filter((t) => typeof t.progress === "number")
      .map((t, i) => ({
        step: i,
        t: t.at || "",
        // The emitter's own 0-to-1 figure, read as a percentage so the axis
        // has something to say. The number is its, the unit is its too.
        values: { observation: t.progress * 100 },
        state: {},
        ref: t.ref || null,
        item: null,
        marks: [],
      }));
  }
  window.VistaViews.render(view, frame);
}

// ---------------------------------------------------------------- 4 · the log

function paintLog(doc) {
  const box = el("log");
  box.innerHTML = "";
  if (!doc.log.length) {
    box.innerHTML = "<div class='ev'><span class='x'>no tool result has been reported to "
      + "this Vista yet. Every line here is one, in the emitter's own words.</span></div>";
  }
  for (const line of doc.log) {
    const ev = document.createElement("div");
    ev.className = `ev s-${line.status}`;
    const said = line.error || line.ref
      || (typeof line.progress === "number" ? `progress ${SHOWN(line.progress)}` : "");
    ev.innerHTML =
      `<span class="t${line.clock === "vista" ? " vista" : ""}">${line.at || "—"}</span>`
      + `<span class="n">${line.server}/${line.tool}`
      + `${line.order === null ? "" : ` · ${line.order}`}</span>`
      + `<span class="s">${line.status}</span>`
      + `<span class="x">${said}</span>`;
    ev.title = line.clock === "vista"
      ? "the emitter gave no time for this report; this is Vista's receipt clock"
      : "the emitter's own time";
    ev.addEventListener("click", () => {
      const found = doc.calls.find(
        (c) => c.key === `${line.server}/${line.tool}` && c.order === line.order,
      );
      if (!found) return;
      state.stage = found.phase; state.pinned = true;
      state.call = found.id; state.picked = true;
      paint();
    });
    box.appendChild(ev);
  }
  box.scrollTop = box.scrollHeight;
  const notes = doc.notes || [];
  const last = notes[notes.length - 1];
  el("notes").innerHTML = last
    ? `the stream itself: <b>${last.status}</b> ${last.at} — ${last.text}`
    : "the stream itself: nothing to report";
}

// --------------------------------------------------------------- the streams
// One EventSource per stream, which is the plumbing kept from before: a source
// that blocks for a second blocks nobody else, and a stream that dies kills one
// connection rather than the screen's.

function connect(info) {
  const held = {
    steps: [], items: new Map(), machine: new Map(), shape: null,
    view: info.view, info,
  };
  state.streams.set(info.id, held);
  const stream = new EventSource(`/w/${encodeURIComponent(info.id)}/events`);
  held.stream = stream;

  stream.addEventListener("open", (e) => {
    const opened = JSON.parse(e.data);
    held.generation = opened.generation;
    held.view = opened.view || held.view;
    held.steps.length = 0;
    held.items.clear();
    held.machine.clear();
    if (held.view === "pipeline" && !held.shape) loadShape(info.id, held);
    soon();
  });

  stream.addEventListener("step", (e) => {
    const step = JSON.parse(e.data);
    held.steps.push(step);
    if (step.item) {
      held.items.set(step.item, step.state);
      held.machine.set(step.item, {
        rows: step.values.rows || 0,
        status: step.state.status,
        seconds: step.state.seconds,
        pulse: performance.now(),
      });
    }
    soon();
  });

  stream.addEventListener("reset", () => {
    held.steps.length = 0; held.items.clear(); held.machine.clear(); soon();
  });
  stream.addEventListener("done", () => { stream.close(); soon(); });
  stream.addEventListener("failed", () => { stream.close(); soon(); });
  stream.onerror = () => soon();
}

/** Open a stream for every surface on the document, and close the rest. */
function follow(doc) {
  const named = new Set((doc.surfaces || []).map((s) => s.id));
  for (const [id, held] of state.streams) {
    if (named.has(id)) continue;
    if (held.stream) held.stream.close();
    state.streams.delete(id);
  }
  for (const info of doc.surfaces || []) {
    if (!state.streams.has(info.id)) connect(info);
  }
}

async function loadShape(id, held) {
  const answer = await fetch(`/w/${encodeURIComponent(id)}/shape`)
    .then((r) => r.json()).catch(() => null);
  if (!answer || answer.error) return;
  held.shape = answer;
  paint();
}

// ----------------------------------------------------------------- the reset

const SCOPES = {
  all: "every server, tool, call, result and saved layout this Vista was told",
  status: "every status, server and tool. Results and the layout stay",
  results: "every stream's last result. The layout stays",
  layout: "the saved screen only",
};

function buildSheet(doc) {
  const box = el("scopes");
  box.innerHTML = "";
  for (const scope of doc.resets || []) {
    const button = document.createElement("button");
    button.type = "button";
    button.innerHTML = `reset ${scope}<i>${SCOPES[scope] || ""}</i>`;
    button.addEventListener("click", async () => {
      el("sheet-note").textContent = `clearing ${scope}…`;
      const answer = await fetch("/reset", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ scope }),
      }).then((r) => r.json()).catch(() => ({ error: "the reset did not reach the server" }));
      if (answer.error) { el("sheet-note").textContent = answer.error; return; }
      el("sheet").hidden = true;
      el("sheet-note").textContent = "";
      state.pinned = false; state.picked = false;
      refresh();
    });
    box.appendChild(button);
  }
}

el("b-reset").addEventListener("click", () => {
  if (!state.doc) return;
  buildSheet(state.doc);
  el("sheet-note").textContent = state.doc.store ? "" : "this Vista keeps no record to clear";
  el("sheet").hidden = false;
});
el("b-cancel").addEventListener("click", () => { el("sheet").hidden = true; });

// ------------------------------------------------------------------ start up

async function start() {
  await refresh();          // ...which connects every surface it is given
  // A stalled stream is still an open stream, and the page has to be able to
  // say so: the server decides that word, this only asks for it.
  setInterval(refresh, 5000);
  window.addEventListener("resize", () => paint());
}

start();

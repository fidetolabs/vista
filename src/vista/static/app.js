// Vista draws what it was sent. It computes nothing: every number on this page
// came from the tool's own shipped code, over the stream, one step at a time.
const steps = [];
let view = "line_band";
const canvas = document.getElementById("plot");
const ctx = canvas.getContext("2d");
const el = (id) => document.getElementById(id);
const PAD = VistaViews.PAD;
let placed = [];
let selection = null;   // {from, to} in step indexes, while dragging or after

function setStatus(text, cls) {
  const node = el("status");
  node.textContent = text;
  node.className = cls;
}

const items = new Map();          // item -> its latest counts, for the progress view

let spin = { yaw: -0.6, pitch: 0.5 };     // a readable default camera
let threeD = true;

// ------------------------------------------------------------- the pipeline
// The machine itself: Qanat's own definitions as nodes, its own reads/writes as
// edges, and its own execution log as the numbers. Vista lays them out and
// draws them; it decides nothing about what the graph IS.

let shape = null;                       // fetched once from /shape
let lastStepAt = 0;                     // when a row last landed, in page time
const machine = new Map();              // definition id -> what it last did
let flowing = false;                    // is an animation frame already queued

async function loadShape() {
  const answer = await fetch("/shape").then((r) => r.json()).catch(() => null);
  if (!answer || answer.error) return;
  shape = answer;
  draw();
}

async function loadLog() {
  const answer = await fetch("/log?limit=40").then((r) => r.json()).catch(() => null);
  const box = el("log");
  if (!answer || answer.error || !box) return;
  box.innerHTML = "";
  if (answer.held) {
    const row = document.createElement("div");
    row.className = "ev ev-info";
    row.innerHTML = `<span class="t">—</span><span class="n">run log</span>` +
      `<span class="x">${answer.note}</span>`;
    box.appendChild(row);
  }
  for (const line of answer.lines) {
    const row = document.createElement("div");
    row.className = `ev ev-${line.status === "ok" ? "ok" : line.status === "failed" ? "err" : "info"}`;
    const when = document.createElement("span"); when.className = "t"; when.textContent = line.at;
    const who = document.createElement("span"); who.className = "n"; who.textContent = line.definition;
    const what = document.createElement("span"); what.className = "x";
    what.textContent = line.error
      ? `${line.status} — ${String(line.error).slice(0, 120)}`
      : `${line.status} · ${line.rows.toLocaleString()} rows → ${line.targets || "—"}`;
    row.append(when, who, what);
    box.appendChild(row);
  }
}

// One page, one widget. The renderers live in views.js and are handed a frame:
// the same code draws this canvas and every panel of a workspace, so a view is
// written once and placed anywhere.
function draw() {
  const result = VistaViews.render(view, {
    ctx,
    w: canvas.width,
    h: canvas.height,
    steps,
    items,
    machine,
    shape,
    threeD,
    spin,
    selection,
  });
  placed = result.placed || [];
  if (result.animating && !flowing) {
    flowing = true;
    requestAnimationFrame(() => { flowing = false; draw(); });
  }
}

function buildReadout(which) {
  const spec = VistaViews.READOUTS[which];
  const box = el("readout");
  if (!spec) { box.hidden = true; return; }
  box.hidden = false;
  box.innerHTML = "";
  spec.forEach(([label], i) => {
    const row = document.createElement("div");
    const name = document.createElement("span");
    name.className = "label"; name.textContent = label;
    const value = document.createElement("span");
    value.className = "value"; value.id = `r-${i}`; value.textContent = "—";
    row.append(name, value);
    box.appendChild(row);
  });
}

function readout(s) {
  const spec = VistaViews.READOUTS[view];
  if (!spec) return;
  spec.forEach(([, get], i) => {
    const slot = el(`r-${i}`);
    if (slot) slot.textContent = get(s);
  });
}

// ------------------------------------------------------- the clock and the page
// The clock is the SERVER's. Every control here posts an intent and then waits:
// the step number on this page is the one the stream sent, which is why two
// browsers watching one Vista agree.
let source = null;
let generation = 0;
let finished = false;

function clearRun() {
  steps.length = 0;
  items.clear();
  selection = null;
  placed = [];
  panel.hidden = true;
  draw();
}

function showParameters(state) {
  const box = el("c-params");
  const names = Object.keys(state.parameters || {});
  if (!names.length) { box.textContent = ""; return; }
  if (box.dataset.built === names.join(",")) {         // keep the typed-in values
    for (const name of names) {
      const input = el(`p-${name}`);
      if (input && document.activeElement !== input) input.value = state.parameters[name];
    }
    return;
  }
  box.dataset.built = names.join(",");
  box.innerHTML = "";
  for (const name of names) {
    const label = document.createElement("label");
    label.className = "dial";
    label.textContent = name.replace(/_/g, " ");
    const input = document.createElement("input");
    input.id = `p-${name}`;
    input.type = "number";
    input.step = "any";
    input.value = state.parameters[name];
    input.disabled = !state.adjustable;
    input.title = state.adjustable
      ? "changing this re-runs from the first observation"
      : "this source's parameters cannot be moved while it runs";
    input.addEventListener("change", () => post("parameter", { name, value: Number(input.value) }));
    label.appendChild(input);
    box.appendChild(label);
  }
}

// The stream owns the step counter, a control's reply does not. A reply says
// how many steps had been RELEASED when it was answered, so letting it write
// the counter rewinds the display by one whenever a step overtakes the reply --
// which is exactly what "step one" looked like doing nothing.
function applyState(state, { counter = false } = {}) {
  el("c-play").textContent = state.playing ? "pause" : "play";
  el("c-play").dataset.next = state.playing ? "pause" : "play";
  el("c-speed").value = String(state.speed);
  if (counter) el("c-step-no").textContent = state.step;
  el("c-note").textContent = state.note || "";
  showParameters(state);
}

async function post(action, extra = {}) {
  const answer = await fetch("/control", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ action, ...extra }),
  }).then((r) => r.json());
  if (answer.error) { el("c-note").textContent = answer.error; return; }
  if (finished && answer.generation !== generation) connect();   // a restart after the end
  applyState(answer);
}

function connect() {
  if (source) source.close();
  clearRun();
  finished = false;
  source = new EventSource("/events");

  source.addEventListener("open", (e) => {
    const opened = JSON.parse(e.data);
    generation = opened.generation;
    el("stage").textContent = opened.stage;
    view = opened.view;
    buildReadout(view);
    el("c-3d").hidden = view !== "cloud";
    if (view === "progress") {
      el("hint").textContent = "each row is one filing; the numbers are what Qanat has written down";
    } else if (view === "segments") {
      el("hint").textContent = "the amber lines are where the partition says the level changed";
    } else if (view === "cloud") {
      el("hint").textContent = "drag to turn the cloud; the axes are the method's own";
    } else if (view === "pipeline") {
      el("hint").textContent = "each box is one of the project's definitions; the numbers are its own";
      el("orchestrator").hidden = false;
      loadShape();
      loadLog();
      // **Only when nothing is landing.** Reading Qanat's run log takes its one
      // writer slot, and a pass refused that slot dies -- so the log waits for
      // the quiet, and the graph itself never needs it.
      if (!window.__logTimer) {
        window.__logTimer = setInterval(() => {
          if (performance.now() - lastStepAt > 4000) loadLog();
        }, 2500);
      }
    }
    applyState(opened, { counter: true });
    setStatus("live", "live");
  });

  source.addEventListener("reset", (e) => {
    // A parameter moved. Say so, and start the drawing again from step 0 --
    // a redraw that silently mixed two parameter values would be a lie.
    const info = JSON.parse(e.data);
    generation = info.generation;
    clearRun();
    applyState(info, { counter: true });
    setStatus(info.playing ? "re-running" : "re-running when you play", "live");
  });

  source.addEventListener("step", (e) => {
    const step = JSON.parse(e.data);
    if (step.generation !== generation) return;      // a step from the old run
    steps.push(step);
    if (view === "pipeline") lastStepAt = performance.now();
    if (view === "pipeline" && step.item) {
      // What this definition last did, and when it did it -- the `when` is what
      // makes an edge show motion rather than just a new number.
      machine.set(step.item, {
        rows: step.values.rows || 0,
        status: step.state.status,
        seconds: step.state.seconds,
        pulse: performance.now(),
      });
    }
    if (step.item) items.set(step.item, step.state);
    el("c-step-no").textContent = step.step + 1;
    draw();
    if (view !== "progress") readout(step);
  });

  source.addEventListener("done", (e) => {
    finished = true;
    setStatus(`finished · ${JSON.parse(e.data).steps} observations`, "done");
    source.close();
  });

  source.addEventListener("failed", (e) => {
    // The source broke rather than ended. Say which, and in its own words.
    finished = true;
    setStatus(`failed · ${JSON.parse(e.data).error}`, "lost");
    source.close();
  });

  source.onerror = () => setStatus("connection lost", "lost");
}

el("c-play").addEventListener("click", () => post(el("c-play").dataset.next || "pause"));
el("c-step").addEventListener("click", () => post("step"));
el("c-speed").addEventListener("change", () => post("speed", { value: Number(el("c-speed").value) }));
el("c-3d").addEventListener("click", () => {
  threeD = !threeD;
  el("c-3d").textContent = threeD ? "3D" : "2D";
  draw();
});


// ------------------------------------------------- the drill-down, two layers
// Text is never a view. It opens from a point, two layers deep -- the filings
// you selected, then what is inside one of them -- and only ever one body of
// text is open at a time, because two long sections on one screen is unreadable.
const panel = el("source");
const list = el("src-list");

function at(ex, ey) {
  let best = null, bestD = Infinity;
  for (const p of placed) {
    const d = (p.x - ex) ** 2 + (p.y - ey) ** 2;
    if (d < bestD) { bestD = d; best = p; }
  }
  return best;
}

function nearest(ex, ey) {
  const best = at(ex, ey);
  if (!best) return null;
  return (best.x - ex) ** 2 + (best.y - ey) ** 2 <= 900 ? best : null;
}

function atX(ex) {
  let best = null, bestD = Infinity;
  for (const p of placed) {
    const d = Math.abs(p.x - ex);
    if (d < bestD) { bestD = d; best = p; }
  }
  return best;
}

function canvasPoint(event) {
  const box = canvas.getBoundingClientRect();
  const scale = canvas.width / box.width;
  return [(event.clientX - box.left) * scale, (event.clientY - box.top) * scale];
}

function clearText() {
  el("src-where").textContent = "pick a section to read it";
  el("src-text").textContent = "";
}

async function openSection(ref, section, button) {
  for (const b of list.querySelectorAll("button.open")) b.classList.remove("open");
  if (button) button.classList.add("open");
  el("src-where").textContent = "opening…";
  el("src-text").textContent = "";
  const answer = await fetch(
    `/source?ref=${encodeURIComponent(ref)}&section=${encodeURIComponent(section)}`,
  ).then((r) => r.json());
  if (answer.error) {
    el("src-where").textContent = answer.error;
    return;
  }
  el("src-where").textContent =
    `${answer.document} · ${answer.section} · characters ` +
    `${answer.document_chars[0]}–${answer.document_chars[1]} of the filing` +
    ` · page ${answer.page} of ${answer.of_pages}` +
    ` · boundary found by the ${answer.rule} rule`;
  el("src-text").textContent = answer.text;
}

async function expandFiling(step, row) {
  const open = row.nextElementSibling && row.nextElementSibling.classList.contains("sub");
  for (const sub of list.querySelectorAll("li.sub")) sub.remove();
  if (open) return;                       // a second click folds it again

  const answer = await fetch(`/inside?ref=${encodeURIComponent(step.ref)}`).then((r) => r.json());
  if (answer.error) {
    el("src-where").textContent = answer.error;
    return;
  }
  const after = [];
  for (const section of answer.sections) {
    const li = document.createElement("li");
    li.className = "sub";
    const button = document.createElement("button");
    button.innerHTML =
      `${section.section}<span class="meta">  ${section.chars.toLocaleString()} chars` +
      ` · ${section.pages} page${section.pages === 1 ? "" : "s"} · ${section.rule}</span>`;
    button.addEventListener("click", () => openSection(step.ref, section.section, button));
    li.appendChild(button);
    after.push(li);
  }
  after.reverse().forEach((li) => row.after(li));
}

function showFilings(chosen) {
  list.innerHTML = "";
  clearText();
  el("src-title").textContent =
    chosen.length === 1
      ? `1 filing · ${chosen[0].t}`
      : `${chosen.length} filings · ${chosen[0].t} → ${chosen[chosen.length - 1].t}`;
  for (const step of chosen) {
    const li = document.createElement("li");
    const button = document.createElement("button");
    button.innerHTML =
      `${step.t}<span class="meta">  ${step.values.observation.toFixed(2)}` +
      `  ·  ${step.ref.replace("qanat:", "")}</span>`;
    button.addEventListener("click", () => expandFiling(step, li));
    li.appendChild(button);
    list.appendChild(li);
  }
  panel.hidden = false;
}

// --- the drag itself: a selection in the line view, a rotation in the cloud
let dragging = null;
let turning = null;

canvas.addEventListener("mousedown", (event) => {
  if (view === "cloud") { turning = canvasPoint(event); return; }
  if (view !== "line_band") return;
  const [ex] = canvasPoint(event);
  const start = atX(ex);
  if (!start) return;
  dragging = steps.indexOf(start.step);
  selection = { from: dragging, to: dragging };
  draw();
});

canvas.addEventListener("mousemove", (event) => {
  if (turning) {
    const [ex, ey] = canvasPoint(event);
    spin.yaw += (ex - turning[0]) * 0.006;
    spin.pitch += (ey - turning[1]) * 0.006;
    turning = [ex, ey];
    draw();
    return;
  }
  if (dragging === null) return;
  const [ex] = canvasPoint(event);
  const here = atX(ex);
  if (!here) return;
  selection = { from: dragging, to: steps.indexOf(here.step) };
  draw();
});

window.addEventListener("mouseup", (event) => {
  if (turning) { turning = null; return; }
  if (dragging === null) return;
  const [ex, ey] = canvasPoint(event);
  const end = atX(ex);
  const from = Math.min(dragging, steps.indexOf(end ? end.step : steps[dragging]));
  const to = Math.max(dragging, steps.indexOf(end ? end.step : steps[dragging]));
  dragging = null;

  if (from === to) {                      // a click, not a drag
    selection = null;
    draw();
    const hit = nearest(ex, ey);
    if (hit && hit.step.ref) showFilings([hit.step]);
    return;
  }
  draw();
  const chosen = steps.slice(from, to + 1).filter((s) => s.ref);
  if (chosen.length) showFilings(chosen);
});

el("src-close").addEventListener("click", () => {
  panel.hidden = true;
  selection = null;
  draw();
});

// Last, because connect() clears the drill-down panel declared above it.
connect();

// Vista draws what it was sent. It computes nothing: every number on this page
// came from the tool's own shipped code, over the stream, one step at a time.
const steps = [];
let view = "line_band";
const canvas = document.getElementById("plot");
const ctx = canvas.getContext("2d");
const el = (id) => document.getElementById(id);
const PAD = { left: 64, right: 16, top: 16, bottom: 28 };
let placed = [];
let selection = null;   // {from, to} in step indexes, while dragging or after

function setStatus(text, cls) {
  const node = el("status");
  node.textContent = text;
  node.className = cls;
}

function extent() {
  let lo = Infinity, hi = -Infinity;
  for (const s of steps) {
    for (const v of [s.values.observation, s.state.band_low, s.state.band_high, s.state.filtered_mean]) {
      if (typeof v === "number") { if (v < lo) lo = v; if (v > hi) hi = v; }
    }
  }
  if (!isFinite(lo)) { lo = 0; hi = 1; }
  const pad = (hi - lo) * 0.08 || 1;
  return [lo - pad, hi + pad];
}

const STAGES = ["held", "sections", "facts", "metrics"];
const items = new Map();          // item -> its latest counts, for the progress view

function drawProgress() {
  const w = canvas.width, h = canvas.height;
  ctx.clearRect(0, 0, w, h);
  const rows = [...items.entries()];
  if (!rows.length) return;

  const top = 34, rowH = Math.min(30, (h - top - 10) / rows.length);
  ctx.font = "12px ui-monospace, monospace";
  ctx.fillStyle = "#8b949e";
  ctx.fillText("filing", 14, 20);
  STAGES.forEach((name, i) => ctx.fillText(name, 300 + i * 150, 20));

  rows.forEach(([item, counts], n) => {
    const y = top + n * rowH + rowH / 2 + 4;
    ctx.fillStyle = "#c9d1d9";
    ctx.fillText(item, 14, y);
    STAGES.forEach((name, i) => {
      const value = counts[name] || 0;
      const x0 = 300 + i * 150;
      // a stage that has nothing says so, rather than showing an empty bar
      ctx.fillStyle = value ? "#f0b72f" : "#30363d";
      ctx.fillRect(x0, y - 9, Math.min(110, value ? 14 + Math.log10(value + 1) * 42 : 6), 11);
      ctx.fillStyle = value ? "#0d1117" : "#6e7681";
      ctx.fillText(value ? String(Math.round(value)) : "—", x0 + 4, y);
    });
  });
}

function draw() {
  if (view === "progress") return drawProgress();
  const w = canvas.width, h = canvas.height;
  ctx.clearRect(0, 0, w, h);
  if (!steps.length) return;

  const [lo, hi] = extent();
  const n = Math.max(steps.length - 1, 1);
  const x = (i) => PAD.left + (i / n) * (w - PAD.left - PAD.right);
  const y = (v) => h - PAD.bottom - ((v - lo) / (hi - lo)) * (h - PAD.top - PAD.bottom);

  // axis
  ctx.strokeStyle = "#21262d"; ctx.lineWidth = 1;
  ctx.beginPath(); ctx.moveTo(PAD.left, PAD.top); ctx.lineTo(PAD.left, h - PAD.bottom);
  ctx.lineTo(w - PAD.right, h - PAD.bottom); ctx.stroke();
  ctx.fillStyle = "#8b949e"; ctx.font = "11px ui-monospace, monospace";
  for (const v of [lo, (lo + hi) / 2, hi]) {
    ctx.fillText(v.toFixed(0), 8, y(v) + 4);
  }
  if (steps.length > 1) {
    ctx.fillText(steps[0].t, PAD.left, h - 9);
    const last = steps[steps.length - 1].t;
    ctx.fillText(last, w - PAD.right - ctx.measureText(last).width, h - 9);
  }

  // the drag, drawn under everything so the data stays readable
  if (selection) {
    const a0 = x(Math.min(selection.from, selection.to));
    const a1 = x(Math.max(selection.from, selection.to));
    ctx.fillStyle = "rgba(240,183,47,0.12)";
    ctx.fillRect(a0, PAD.top, Math.max(a1 - a0, 2), h - PAD.top - PAD.bottom);
    ctx.strokeStyle = "rgba(240,183,47,0.5)";
    ctx.strokeRect(a0, PAD.top, Math.max(a1 - a0, 2), h - PAD.top - PAD.bottom);
  }

  // the band: how sure the filter is. A source with no model state has none.
  if (steps[0].state.band_low !== undefined) {
    ctx.beginPath();
    steps.forEach((s, i) => (i ? ctx.lineTo(x(i), y(s.state.band_high)) : ctx.moveTo(x(i), y(s.state.band_high))));
    for (let i = steps.length - 1; i >= 0; i -= 1) ctx.lineTo(x(i), y(steps[i].state.band_low));
    ctx.closePath();
    ctx.fillStyle = "rgba(88,166,255,0.20)"; ctx.fill();
  }

  // the estimate, when the tool has one
  if (typeof steps[0].state.filtered_mean === "number") {
    ctx.beginPath();
    steps.forEach((s, i) => (i ? ctx.lineTo(x(i), y(s.state.filtered_mean)) : ctx.moveTo(x(i), y(s.state.filtered_mean))));
    ctx.strokeStyle = "#58a6ff"; ctx.lineWidth = 2; ctx.stroke();
  } else {
    // nothing but the values: join them, so the shape is still readable
    ctx.beginPath();
    steps.forEach((s, i) => (i ? ctx.lineTo(x(i), y(s.values.observation)) : ctx.moveTo(x(i), y(s.values.observation))));
    ctx.strokeStyle = "rgba(88,166,255,0.5)"; ctx.lineWidth = 1.5; ctx.stroke();
  }

  // the observations. A point carrying a ref is drawn larger: it can be asked
  // where it came from, and a point that cannot must not look as if it can.
  steps.forEach((s, i) => {
    const v = s.values.observation;
    if (typeof v !== "number") return;
    ctx.fillStyle = s.ref ? "#f0b72f" : "#e6edf3";
    ctx.beginPath(); ctx.arc(x(i), y(v), s.ref ? 4 : 2.4, 0, Math.PI * 2); ctx.fill();
  });
  placed = steps.map((s, i) => ({ step: s, x: x(i), y: y(s.values.observation) }));

  // the newest step, marked
  const last = steps[steps.length - 1];
  ctx.strokeStyle = "rgba(230,237,243,0.35)";
  ctx.beginPath(); ctx.moveTo(x(steps.length - 1), PAD.top); ctx.lineTo(x(steps.length - 1), h - PAD.bottom); ctx.stroke();
}

function readout(s) {
  const fix = (v, d = 1) => (typeof v === "number" ? v.toFixed(d) : "—");
  el("r-step").textContent = `${s.step + 1}`;
  el("r-t").textContent = s.t;
  el("r-obs").textContent = fix(s.values.observation);
  el("r-est").textContent = fix(s.state.filtered_mean);
  el("r-band").textContent =
    s.state.band_low === undefined ? "—" : `${fix(s.state.band_low)} … ${fix(s.state.band_high)}`;
  el("r-gain").textContent = fix(s.state.gain, 3);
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
    if (view === "progress") {
      el("readout").hidden = true;
      el("hint").textContent = "each row is one filing; the numbers are what Qanat has written down";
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

  source.onerror = () => setStatus("connection lost", "lost");
}

el("c-play").addEventListener("click", () => post(el("c-play").dataset.next || "pause"));
el("c-step").addEventListener("click", () => post("step"));
el("c-speed").addEventListener("change", () => post("speed", { value: Number(el("c-speed").value) }));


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

// --- the drag itself
let dragging = null;

canvas.addEventListener("mousedown", (event) => {
  const [ex] = canvasPoint(event);
  const start = atX(ex);
  if (!start) return;
  dragging = steps.indexOf(start.step);
  selection = { from: dragging, to: dragging };
  draw();
});

canvas.addEventListener("mousemove", (event) => {
  if (dragging === null) return;
  const [ex] = canvasPoint(event);
  const here = atX(ex);
  if (!here) return;
  selection = { from: dragging, to: steps.indexOf(here.step) };
  draw();
});

window.addEventListener("mouseup", (event) => {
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

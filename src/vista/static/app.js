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

// ------------------------------------------------------------ segments, cloud
// Two more renderers behind the same contract. Neither needed an engine change
// except the one the contract was missing: a step can now carry `marks`, the
// positions its method DECIDED, because a boundary set is not a number and a
// count of five cannot show the fourth one moving.

let spin = { yaw: -0.6, pitch: 0.5 };     // a readable default camera
let threeD = true;

function finite(v) { return typeof v === "number" && isFinite(v); }

function spanOf(pick) {
  let lo = Infinity, hi = -Infinity;
  for (const s of steps) {
    const v = pick(s);
    if (finite(v)) { if (v < lo) lo = v; if (v > hi) hi = v; }
  }
  if (!isFinite(lo)) return [0, 1];
  const pad = (hi - lo) * 0.08 || 1;
  return [lo - pad, hi + pad];
}

function drawSegments() {
  const w = canvas.width, h = canvas.height;
  ctx.clearRect(0, 0, w, h);
  if (!steps.length) return;
  const [lo, hi] = spanOf((s) => s.values.observation);
  const n = Math.max(steps.length - 1, 1);
  const x = (i) => PAD.left + (i / n) * (w - PAD.left - PAD.right);
  const y = (v) => h - PAD.bottom - ((v - lo) / (hi - lo)) * (h - PAD.top - PAD.bottom);

  ctx.strokeStyle = "#21262d"; ctx.lineWidth = 1;
  ctx.beginPath(); ctx.moveTo(PAD.left, PAD.top); ctx.lineTo(PAD.left, h - PAD.bottom);
  ctx.lineTo(w - PAD.right, h - PAD.bottom); ctx.stroke();
  ctx.fillStyle = "#8b949e"; ctx.font = "11px ui-monospace, monospace";
  for (const v of [lo, (lo + hi) / 2, hi]) ctx.fillText(v.toFixed(0), 8, y(v) + 4);

  const last = steps[steps.length - 1];
  const marks = last.marks || [];
  // Where the partition says the level changes, as it stands THIS step.
  for (const at of marks) {
    const i = Math.min(Math.max(at, 0), steps.length - 1);
    ctx.strokeStyle = last.state.revised ? "#f0b72f" : "rgba(240,183,47,0.45)";
    ctx.lineWidth = last.state.revised ? 2 : 1;
    ctx.beginPath(); ctx.moveTo(x(i), PAD.top); ctx.lineTo(x(i), h - PAD.bottom); ctx.stroke();
  }

  ctx.fillStyle = "#e6edf3";
  steps.forEach((s, i) => {
    if (!finite(s.values.observation)) return;
    ctx.beginPath(); ctx.arc(x(i), y(s.values.observation), 2.4, 0, Math.PI * 2); ctx.fill();
  });

  // the level each step believes it is on: a staircase, not a line
  ctx.strokeStyle = "#58a6ff"; ctx.lineWidth = 2; ctx.beginPath();
  let started = false;
  steps.forEach((s, i) => {
    const m = s.state.segment_mean;
    if (!finite(m)) return;
    if (!started) { ctx.moveTo(x(i), y(m)); started = true; return; }
    ctx.lineTo(x(i), y(m));
  });
  ctx.stroke();

  if (last.state.revised) {
    ctx.fillStyle = "#f0b72f"; ctx.font = "12px ui-monospace, monospace";
    ctx.fillText("a boundary was re-decided by this observation", PAD.left + 8, PAD.top + 16);
  }
}

function project(p) {
  // One rotation, yaw then pitch. 2D mode simply ignores the third coordinate.
  if (!threeD) return [p[0], p[1]];
  const cy = Math.cos(spin.yaw), sy = Math.sin(spin.yaw);
  const cp = Math.cos(spin.pitch), sp = Math.sin(spin.pitch);
  const x = p[0] * cy + p[2] * sy;
  const z = -p[0] * sy + p[2] * cy;
  const y = p[1] * cp - z * sp;
  return [x, y];
}

function drawCloud() {
  const w = canvas.width, h = canvas.height;
  ctx.clearRect(0, 0, w, h);
  if (!steps.length) return;
  const last = steps[steps.length - 1];
  const has3 = threeD && steps.some((s) => finite(s.values.c3));
  const spans = [spanOf((s) => s.values.c1), spanOf((s) => s.values.c2), spanOf((s) => s.values.c3)];
  const mid = spans.map(([a, b]) => (a + b) / 2);
  const reach = Math.max(...spans.map(([a, b]) => (b - a) / 2 || 1));
  const scale = Math.min(w - PAD.left - PAD.right, h - PAD.top - PAD.bottom) / (2.4 * reach);
  const cx = PAD.left + (w - PAD.left - PAD.right) / 2;
  const cy = PAD.top + (h - PAD.top - PAD.bottom) / 2;
  const place = (a, b, c) => {
    const [px, py] = project([a - mid[0], b - mid[1], has3 ? c - mid[2] : 0]);
    return [cx + px * scale, cy - py * scale];
  };

  // the axes of the space the points are drawn in
  const unit = reach * 1.05;
  const axes = [[unit, 0, 0], [0, unit, 0]].concat(has3 ? [[0, 0, unit]] : []);
  const origin = place(mid[0], mid[1], mid[2]);
  axes.forEach((axis, i) => {
    const end = place(mid[0] + axis[0], mid[1] + axis[1], mid[2] + axis[2]);
    ctx.strokeStyle = "rgba(139,148,158,0.55)"; ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(origin[0], origin[1]); ctx.lineTo(end[0], end[1]); ctx.stroke();
    const share = last.state[`explained_${i + 1}`];
    ctx.fillStyle = "#8b949e"; ctx.font = "11px ui-monospace, monospace";
    ctx.fillText(
      finite(share) ? `axis ${i + 1} · ${(share * 100).toFixed(1)}% of the variance` : `axis ${i + 1}`,
      end[0] + 4, end[1],
    );
  });

  // the fitted line, when the method is one that fits a line
  if (finite(last.state.slope) && finite(last.state.intercept)) {
    const [x0, x1] = spans[0];
    const a = place(x0, last.state.slope * x0 + last.state.intercept, 0);
    const b = place(x1, last.state.slope * x1 + last.state.intercept, 0);
    ctx.strokeStyle = "#58a6ff"; ctx.lineWidth = 2;
    ctx.beginPath(); ctx.moveTo(a[0], a[1]); ctx.lineTo(b[0], b[1]); ctx.stroke();
  }

  steps.forEach((s, i) => {
    if (!finite(s.values.c1) || !finite(s.values.c2)) return;
    const [px, py] = place(s.values.c1, s.values.c2, s.values.c3 || mid[2]);
    const newest = i === steps.length - 1;
    ctx.fillStyle = newest ? "#f0b72f" : "rgba(230,237,243,0.75)";
    ctx.beginPath(); ctx.arc(px, py, newest ? 4.5 : 2.6, 0, Math.PI * 2); ctx.fill();
  });

  ctx.fillStyle = "#6e7681"; ctx.font = "11px ui-monospace, monospace";
  ctx.fillText(has3 ? "3D · drag to turn it" : "2D", PAD.left, h - 9);
}

// ------------------------------------------------------------- the pipeline
// The machine itself: Qanat's own definitions as nodes, its own reads/writes as
// edges, and its own execution log as the numbers. Vista lays them out and
// draws them; it decides nothing about what the graph IS.

let shape = null;                       // fetched once from /shape
let lastStepAt = 0;                     // when a row last landed, in page time
const machine = new Map();              // definition id -> what it last did
let flowing = false;                    // is an animation frame already queued

const STATUS_COLOUR = { 1: "#3fb950", 0: "#8b949e", "-1": "#f85149", 2: "#58a6ff" };
const STATUS_WORD = { 1: "ok", 0: "skipped", "-1": "failed", 2: "running" };

async function loadShape() {
  const answer = await fetch("/shape").then((r) => r.json()).catch(() => null);
  if (!answer || answer.error) return;
  shape = answer;
  draw();
}

function layout() {
  // One column per stage, plus the sources column the ingestions feed out of.
  const columns = ["source", ...shape.stages.map((s) => s.id)];
  const w = canvas.width, h = canvas.height;
  const left = 90, right = w - 150;
  const places = new Map();
  for (const [i, column] of columns.entries()) {
    const members = shape.nodes.filter((n) =>
      column === "source" ? false : n.stage === column);
    const x = left + (i / (columns.length - 1)) * (right - left);
    members.forEach((node, k) => {
      const y = PAD.top + 54 + ((k + 0.5) / members.length) * (h - PAD.top - 120);
      places.set(node.id, { x, y, node, column });
    });
  }
  return { columns, places, left, right };
}

function drawPipeline() {
  const w = canvas.width, h = canvas.height;
  ctx.clearRect(0, 0, w, h);
  if (!shape) {
    ctx.fillStyle = "#8b949e"; ctx.font = "13px ui-monospace, monospace";
    ctx.fillText("reading the project's graph…", PAD.left, 60);
    return;
  }
  const { columns, places } = layout();
  const now = performance.now();
  let animating = false;

  ctx.font = "10px ui-monospace, monospace";
  for (const [i, column] of columns.entries()) {
    if (column === "source") continue;
    const any = [...places.values()].find((p) => p.column === column);
    if (!any) continue;
    ctx.fillStyle = "#6e7681";
    ctx.fillText(column.toUpperCase(), any.x - 34, PAD.top + 26);
  }

  // the edges, and a dot running down one when rows have just landed
  for (const edge of shape.edges) {
    const a = places.get(edge.from), b = places.get(edge.to);
    if (!a || !b) continue;
    ctx.strokeStyle = "#21262d"; ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(a.x + 34, a.y);
    ctx.bezierCurveTo((a.x + b.x) / 2, a.y, (a.x + b.x) / 2, b.y, b.x - 34, b.y);
    ctx.stroke();

    const fired = machine.get(edge.from)?.pulse;
    if (!fired) continue;
    const age = (now - fired) / 1400;
    if (age > 1) continue;
    animating = true;
    const t = age, u = 1 - t;
    const px = u * u * u * (a.x + 34) + 3 * u * u * t * ((a.x + b.x) / 2)
      + 3 * u * t * t * ((a.x + b.x) / 2) + t * t * t * (b.x - 34);
    const py = u * u * u * a.y + 3 * u * u * t * a.y + 3 * u * t * t * b.y + t * t * t * b.y;
    ctx.fillStyle = "#58a6ff";
    ctx.beginPath(); ctx.arc(px, py, 3.2, 0, Math.PI * 2); ctx.fill();
  }

  // the nodes
  for (const { x, y, node } of places.values()) {
    const seen = machine.get(node.id);
    const idle = !seen || (!seen.rows && seen.status === 0);
    const status = seen ? String(seen.status) : null;
    const colour = idle ? "#30363d" : STATUS_COLOUR[status] || "#8b949e";
    const fresh = seen?.pulse && now - seen.pulse < 1400;
    ctx.fillStyle = fresh ? "#161b22" : "#0d1117";
    ctx.strokeStyle = colour; ctx.lineWidth = fresh ? 2 : 1;
    ctx.beginPath(); ctx.roundRect(x - 68, y - 20, 136, 40, 4); ctx.fill(); ctx.stroke();

    ctx.fillStyle = idle ? "#6e7681" : "#e6edf3";
    ctx.font = "11px ui-monospace, monospace";
    ctx.fillText(node.id.slice(0, 18), x - 60, y - 4);
    ctx.fillStyle = "#8b949e"; ctx.font = "10px ui-monospace, monospace";
    ctx.fillText(
      !seen || (!seen.rows && seen.status === 0)
        ? (node.kind === "ingestion" ? `${node.connector} · waiting` : "waiting")
        : `${seen.rows.toLocaleString()} rows · ${STATUS_WORD[status] || "?"}`,
      x - 60, y + 11,
    );
  }

  // the health line: how many definitions are ok, out of how many there are
  const seen = [...machine.values()];
  const ok = seen.filter((m) => m.status === 1 && m.rows).length;
  const failed = seen.filter((m) => m.status === -1).length;
  const rows = seen.reduce((sum, m) => sum + m.rows, 0);
  ctx.font = "12px ui-monospace, monospace";
  ctx.fillStyle = failed ? "#f85149" : "#3fb950";
  ctx.fillText(
    `${ok} of ${shape.nodes.length} definitions ok` + (failed ? ` · ${failed} failed` : ""),
    PAD.left, h - 26,
  );
  ctx.fillStyle = "#8b949e";
  ctx.fillText(`${rows.toLocaleString()} rows written in the last pass`, PAD.left + 280, h - 26);

  if (animating && !flowing) {
    flowing = true;
    requestAnimationFrame(() => { flowing = false; draw(); });
  }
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

function draw() {
  if (view === "pipeline") return drawPipeline();
  if (view === "progress") return drawProgress();
  if (view === "segments") return drawSegments();
  if (view === "cloud") return drawCloud();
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

const fix = (v, d = 1) => (typeof v === "number" ? v.toFixed(d) : "—");

// What the numbers under the plot say, per view. Each view names its own, so a
// cloud is not forced to describe itself in a filter's words.
const READOUTS = {
  line_band: [
    ["observation number", (s) => `${s.step + 1}`],
    ["when", (s) => s.t],
    ["the observation", (s) => fix(s.values.observation)],
    ["the estimate", (s) => fix(s.state.filtered_mean)],
    ["how sure it is (±2σ)", (s) =>
      s.state.band_low === undefined ? "—" : `${fix(s.state.band_low)} … ${fix(s.state.band_high)}`],
    ["how much it trusted this observation", (s) => fix(s.state.gain, 3)],
  ],
  segments: [
    ["observation number", (s) => `${s.step + 1}`],
    ["when", (s) => s.t],
    ["the observation", (s) => fix(s.values.observation)],
    ["the level it is on now", (s) => fix(s.state.segment_mean)],
    ["boundaries decided so far", (s) => fix(s.state.boundaries, 0)],
    ["did this observation move one?", (s) => (s.state.revised ? "yes — re-decided" : "no")],
  ],
  cloud: [
    ["record number", (s) => `${s.step + 1}`],
    ["which record", (s) => s.t],
    ["first coordinate", (s) => fix(s.values.c1, 2)],
    ["second coordinate", (s) => fix(s.values.c2, 2)],
    ["third coordinate", (s) => fix(s.values.c3, 2)],
    ["what the method says now", (s) =>
      typeof s.state.slope === "number"
        ? `slope ${fix(s.state.slope, 3)}, intercept ${fix(s.state.intercept, 2)}`
        : typeof s.state.explained_1 === "number"
          ? `axis 1 holds ${(s.state.explained_1 * 100).toFixed(1)}% of the variance`
          : "—"],
  ],
};

function buildReadout(which) {
  const spec = READOUTS[which];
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
  const spec = READOUTS[view];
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

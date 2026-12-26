// Vista draws what it was sent. It computes nothing: every number on this page
// came from the tool's own shipped code, over the stream, one step at a time.
const steps = [];
const canvas = document.getElementById("plot");
const ctx = canvas.getContext("2d");
const el = (id) => document.getElementById(id);
const PAD = { left: 64, right: 16, top: 16, bottom: 28 };
let placed = [];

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

function draw() {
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

const source = new EventSource("/events");
source.addEventListener("open", (e) => {
  el("stage").textContent = JSON.parse(e.data).stage;
  setStatus("live", "live");
});
source.addEventListener("step", (e) => {
  steps.push(JSON.parse(e.data));
  draw();
  readout(steps[steps.length - 1]);
});
source.addEventListener("done", (e) => {
  setStatus(`finished · ${JSON.parse(e.data).steps} observations`, "done");
  source.close();
});
source.onerror = () => setStatus("connection lost", "lost");


// ---------------------------------------------------------------- the source
// Text is a drill-down, not a view: it opens from a point and closes again.
function nearest(ex, ey) {
  let best = null, bestD = Infinity;
  for (const p of placed) {
    const d = (p.x - ex) ** 2 + (p.y - ey) ** 2;
    if (d < bestD) { bestD = d; best = p; }
  }
  return bestD <= 900 ? best : null;
}

canvas.addEventListener("click", async (event) => {
  const box = canvas.getBoundingClientRect();
  const scale = canvas.width / box.width;
  const hit = nearest((event.clientX - box.left) * scale, (event.clientY - box.top) * scale);
  if (!hit || !hit.step.ref) return;

  el("src-title").textContent = `${hit.step.t} · ${hit.step.values.observation.toFixed(2)} · loading…`;
  el("source").hidden = false;
  const answer = await fetch(`/source?ref=${encodeURIComponent(hit.step.ref)}`).then((r) => r.json());
  if (answer.error) {
    el("src-title").textContent = "cannot open this point";
    el("src-where").textContent = answer.error;
    el("src-text").textContent = "";
    return;
  }
  el("src-title").textContent = `${answer.document} · ${answer.section}`;
  el("src-where").textContent =
    `characters ${answer.document_chars[0]}–${answer.document_chars[1]} of the filing` +
    ` · page ${answer.page} of ${answer.of_pages}` +
    ` · boundary found by the ${answer.rule} rule`;
  el("src-text").textContent = answer.text;
});

el("src-close").addEventListener("click", () => { el("source").hidden = true; });

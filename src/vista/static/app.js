// Vista draws what it was sent. It computes nothing: every number on this page
// came from the tool's own shipped code, over the stream, one step at a time.
const steps = [];
const canvas = document.getElementById("plot");
const ctx = canvas.getContext("2d");
const el = (id) => document.getElementById(id);
const PAD = { left: 64, right: 16, top: 16, bottom: 28 };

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

  // the band: how sure the filter is
  if (steps[0].state.band_low !== undefined) {
    ctx.beginPath();
    steps.forEach((s, i) => (i ? ctx.lineTo(x(i), y(s.state.band_high)) : ctx.moveTo(x(i), y(s.state.band_high))));
    for (let i = steps.length - 1; i >= 0; i -= 1) ctx.lineTo(x(i), y(steps[i].state.band_low));
    ctx.closePath();
    ctx.fillStyle = "rgba(88,166,255,0.20)"; ctx.fill();
  }

  // the estimate
  ctx.beginPath();
  steps.forEach((s, i) => (i ? ctx.lineTo(x(i), y(s.state.filtered_mean)) : ctx.moveTo(x(i), y(s.state.filtered_mean))));
  ctx.strokeStyle = "#58a6ff"; ctx.lineWidth = 2; ctx.stroke();

  // the observations
  ctx.fillStyle = "#e6edf3";
  steps.forEach((s, i) => {
    const v = s.values.observation;
    if (typeof v !== "number") return;
    ctx.beginPath(); ctx.arc(x(i), y(v), 2.4, 0, Math.PI * 2); ctx.fill();
  });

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

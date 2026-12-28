// The renderers, and nothing else. Vista draws what it was sent: every number
// on this page came from the tool's own shipped code, over a stream, one step
// at a time.
//
// **A view is a function of one frame.** It reads the frame it was handed and
// reaches for no global, which is what lets the same renderer draw the whole
// single-view page and one panel of a workspace with several of them. A status
// panel, or a finished chart drawn by Vela and embedded, is another entry in
// this table -- not another page.
//
//   frame = { ctx, w, h, steps, items, shape, machine, threeD, spin, selection }
//   return { placed, animating }
//
// `placed` is where each step landed, so a click can be turned back into the
// step under it; `animating` asks the caller for another frame.
(function () {
  const PAD = { left: 64, right: 16, top: 16, bottom: 28 };
  const STAGES = ["held", "sections", "facts", "metrics"];
  const STATUS_COLOUR = { 1: "#3fb950", 0: "#8b949e", "-1": "#f85149", 2: "#58a6ff" };
  const STATUS_WORD = { 1: "ok", 0: "skipped", "-1": "failed", 2: "running" };

  const finite = (v) => typeof v === "number" && isFinite(v);

  function spanOf(steps, pick) {
    let lo = Infinity, hi = -Infinity;
    for (const s of steps) {
      const v = pick(s);
      if (finite(v)) { if (v < lo) lo = v; if (v > hi) hi = v; }
    }
    if (!isFinite(lo)) return [0, 1];
    const pad = (hi - lo) * 0.08 || 1;
    return [lo - pad, hi + pad];
  }

  function extent(steps) {
    let lo = Infinity, hi = -Infinity;
    for (const s of steps) {
      for (const v of [s.values.observation, s.state.band_low, s.state.band_high, s.state.filtered_mean]) {
        if (finite(v)) { if (v < lo) lo = v; if (v > hi) hi = v; }
      }
    }
    if (!isFinite(lo)) { lo = 0; hi = 1; }
    const pad = (hi - lo) * 0.08 || 1;
    return [lo - pad, hi + pad];
  }

  // ------------------------------------------------------------- line + band
  function lineBand(f) {
    const { ctx, w, h, steps } = f;
    ctx.clearRect(0, 0, w, h);
    if (!steps.length) return { placed: [] };

    const [lo, hi] = extent(steps);
    const n = Math.max(steps.length - 1, 1);
    const x = (i) => PAD.left + (i / n) * (w - PAD.left - PAD.right);
    const y = (v) => h - PAD.bottom - ((v - lo) / (hi - lo)) * (h - PAD.top - PAD.bottom);

    ctx.strokeStyle = "#21262d"; ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(PAD.left, PAD.top); ctx.lineTo(PAD.left, h - PAD.bottom);
    ctx.lineTo(w - PAD.right, h - PAD.bottom); ctx.stroke();
    ctx.fillStyle = "#8b949e"; ctx.font = "11px ui-monospace, monospace";
    for (const v of [lo, (lo + hi) / 2, hi]) ctx.fillText(v.toFixed(0), 8, y(v) + 4);
    if (steps.length > 1) {
      ctx.fillText(steps[0].t, PAD.left, h - 9);
      const last = steps[steps.length - 1].t;
      ctx.fillText(last, w - PAD.right - ctx.measureText(last).width, h - 9);
    }

    // the drag, drawn under everything so the data stays readable
    if (f.selection) {
      const a0 = x(Math.min(f.selection.from, f.selection.to));
      const a1 = x(Math.max(f.selection.from, f.selection.to));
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
    if (finite(steps[0].state.filtered_mean)) {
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
      if (!finite(v)) return;
      ctx.fillStyle = s.ref ? "#f0b72f" : "#e6edf3";
      ctx.beginPath(); ctx.arc(x(i), y(v), s.ref ? 4 : 2.4, 0, Math.PI * 2); ctx.fill();
    });

    // the newest step, marked
    ctx.strokeStyle = "rgba(230,237,243,0.35)";
    ctx.beginPath(); ctx.moveTo(x(steps.length - 1), PAD.top);
    ctx.lineTo(x(steps.length - 1), h - PAD.bottom); ctx.stroke();

    return { placed: steps.map((s, i) => ({ step: s, x: x(i), y: y(s.values.observation) })) };
  }

  // --------------------------------------------------------------- progress
  function progress(f) {
    const { ctx, w, h, items } = f;
    ctx.clearRect(0, 0, w, h);
    const rows = [...items.entries()];
    if (!rows.length) return { placed: [] };

    const top = 34, rowH = Math.min(30, (h - top - 10) / rows.length);
    const col = Math.min(150, (w - 310) / STAGES.length);
    ctx.font = "12px ui-monospace, monospace";
    ctx.fillStyle = "#8b949e";
    ctx.fillText("filing", 14, 20);
    STAGES.forEach((name, i) => ctx.fillText(name, 300 + i * col, 20));

    rows.forEach(([item, counts], n) => {
      const y = top + n * rowH + rowH / 2 + 4;
      ctx.fillStyle = "#c9d1d9";
      ctx.fillText(item, 14, y);
      STAGES.forEach((name, i) => {
        const value = counts[name] || 0;
        const x0 = 300 + i * col;
        // a stage that has nothing says so, rather than showing an empty bar
        ctx.fillStyle = value ? "#f0b72f" : "#30363d";
        ctx.fillRect(x0, y - 9, Math.min(col - 40, value ? 14 + Math.log10(value + 1) * 42 : 6), 11);
        ctx.fillStyle = value ? "#0d1117" : "#6e7681";
        ctx.fillText(value ? String(Math.round(value)) : "—", x0 + 4, y);
      });
    });
    return { placed: [] };
  }

  // --------------------------------------------------------------- segments
  // A step can carry `marks`, the positions its method DECIDED, because a
  // boundary set is not a number and a count of five cannot show the fourth
  // one moving.
  function segments(f) {
    const { ctx, w, h, steps } = f;
    ctx.clearRect(0, 0, w, h);
    if (!steps.length) return { placed: [] };
    const [lo, hi] = spanOf(steps, (s) => s.values.observation);
    const n = Math.max(steps.length - 1, 1);
    const x = (i) => PAD.left + (i / n) * (w - PAD.left - PAD.right);
    const y = (v) => h - PAD.bottom - ((v - lo) / (hi - lo)) * (h - PAD.top - PAD.bottom);

    ctx.strokeStyle = "#21262d"; ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(PAD.left, PAD.top); ctx.lineTo(PAD.left, h - PAD.bottom);
    ctx.lineTo(w - PAD.right, h - PAD.bottom); ctx.stroke();
    ctx.fillStyle = "#8b949e"; ctx.font = "11px ui-monospace, monospace";
    for (const v of [lo, (lo + hi) / 2, hi]) ctx.fillText(v.toFixed(0), 8, y(v) + 4);

    const last = steps[steps.length - 1];
    for (const at of last.marks || []) {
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
    return { placed: steps.map((s, i) => ({ step: s, x: x(i), y: y(s.values.observation) })) };
  }

  // ------------------------------------------------------------------ cloud
  function project(p, f) {
    // One rotation, yaw then pitch. 2D mode simply ignores the third coordinate.
    if (!f.threeD) return [p[0], p[1]];
    const cy = Math.cos(f.spin.yaw), sy = Math.sin(f.spin.yaw);
    const cp = Math.cos(f.spin.pitch), sp = Math.sin(f.spin.pitch);
    const x = p[0] * cy + p[2] * sy;
    const z = -p[0] * sy + p[2] * cy;
    const y = p[1] * cp - z * sp;
    return [x, y];
  }

  function cloud(f) {
    const { ctx, w, h, steps } = f;
    ctx.clearRect(0, 0, w, h);
    if (!steps.length) return { placed: [] };
    const last = steps[steps.length - 1];
    const has3 = f.threeD && steps.some((s) => finite(s.values.c3));
    const spans = [
      spanOf(steps, (s) => s.values.c1),
      spanOf(steps, (s) => s.values.c2),
      spanOf(steps, (s) => s.values.c3),
    ];
    const mid = spans.map(([a, b]) => (a + b) / 2);
    const reach = Math.max(...spans.map(([a, b]) => (b - a) / 2 || 1));
    const scale = Math.min(w - PAD.left - PAD.right, h - PAD.top - PAD.bottom) / (2.4 * reach);
    const cx = PAD.left + (w - PAD.left - PAD.right) / 2;
    const cy = PAD.top + (h - PAD.top - PAD.bottom) / 2;
    const place = (a, b, c) => {
      const [px, py] = project([a - mid[0], b - mid[1], has3 ? c - mid[2] : 0], f);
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
    return { placed: [] };
  }

  // --------------------------------------------------------------- pipeline
  // The machine itself: Qanat's own definitions as nodes, its own reads/writes
  // as edges, and its own execution log as the numbers. Vista lays them out and
  // draws them; it decides nothing about what the graph IS.
  function layout(f) {
    const { shape, w, h } = f;
    const columns = ["source", ...shape.stages.map((s) => s.id)];
    const left = 90, right = w - 150;
    const places = new Map();
    for (const [i, column] of columns.entries()) {
      const members = shape.nodes.filter((n) => (column === "source" ? false : n.stage === column));
      const x = left + (i / (columns.length - 1)) * (right - left);
      members.forEach((node, k) => {
        const y = PAD.top + 54 + ((k + 0.5) / members.length) * (h - PAD.top - 120);
        places.set(node.id, { x, y, node, column });
      });
    }
    return { columns, places };
  }

  function pipeline(f) {
    const { ctx, w, h, machine } = f;
    ctx.clearRect(0, 0, w, h);
    if (!f.shape) {
      ctx.fillStyle = "#8b949e"; ctx.font = "13px ui-monospace, monospace";
      ctx.fillText("reading the project's graph…", PAD.left, 60);
      return { placed: [] };
    }
    const { columns, places } = layout(f);
    const now = performance.now();
    let animating = false;

    ctx.font = "10px ui-monospace, monospace";
    for (const column of columns) {
      if (column === "source") continue;
      const any = [...places.values()].find((p) => p.column === column);
      if (!any) continue;
      ctx.fillStyle = "#6e7681";
      ctx.fillText(column.toUpperCase(), any.x - 34, PAD.top + 26);
    }

    // the edges, and a dot running down one when rows have just landed
    for (const edge of f.shape.edges) {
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
        idle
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
      `${ok} of ${f.shape.nodes.length} definitions ok` + (failed ? ` · ${failed} failed` : ""),
      PAD.left, h - 26,
    );
    ctx.fillStyle = "#8b949e";
    ctx.fillText(`${rows.toLocaleString()} rows written in the last pass`, PAD.left + 280, h - 26);
    return { placed: [], animating };
  }

  const fix = (v, d = 1) => (typeof v === "number" ? v.toFixed(d) : "—");

  // What the numbers under a plot say, per view. Each view names its own, so a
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
    progress: [
      ["which filing moved", (s) => s.item || "—"],
      ["held", (s) => fix(s.state.held, 0)],
      ["sections found", (s) => fix(s.state.sections, 0)],
      ["facts derived", (s) => fix(s.state.facts, 0)],
      ["metrics built", (s) => fix(s.state.metrics, 0)],
    ],
    pipeline: [
      ["definition", (s) => s.item || "—"],
      ["rows it wrote", (s) => fix(s.values.rows, 0)],
      ["how it went", (s) => STATUS_WORD[String(s.state.status)] || "—"],
      ["seconds it took", (s) => fix(s.state.seconds, 2)],
    ],
  };

  // **What each view is for, in one line.** An idle panel still has to say what
  // it would show, so a reader who opens Vista with nothing running learns the
  // process rather than staring at an empty box.
  const ABOUT = {
    line_band: "an estimate and how sure it is, one observation at a time",
    segments: "where the level changes, re-decided as observations arrive",
    cloud: "records placed in the method's own axes",
    progress: "work items moving through their stages, as the tool records them",
    pipeline: "the project's own definitions, and the rows each one writes",
  };

  const TABLE = { line_band: lineBand, segments, cloud, progress, pipeline };

  window.VistaViews = {
    PAD,
    READOUTS,
    ABOUT,
    known: (name) => Object.prototype.hasOwnProperty.call(TABLE, name),
    render(name, frame) {
      const fn = TABLE[name] || lineBand;
      return fn(frame) || { placed: [] };
    },
  };
}());

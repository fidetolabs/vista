// One widget: one source, one view, one stream, one lifecycle.
//
// **A core widget is always on the screen.** It is created once, from the
// layout, at first paint -- before anything is running and whether or not
// anything ever will be. It is never created when work starts and never
// removed when work stops, so what changes is what the panel SAYS it is
// showing, in one of five states it can always answer with:
//
//   idle      nothing has ever been fed to this panel; it still names the
//             stage, the source and the tool that would fill it
//   live      steps are arriving now
//   holding   it has past values and nothing new, and it says that is the past
//   finished  the run ended, and the result is what this panel now is
//   failed    this source broke -- and ONLY this panel is marked
//
// The panel owns its own EventSource. That is the isolation: a Qanat ingest
// polling its store for a second is a second this panel waits and no other one
// does, and a stream that dies kills one panel's connection, not the screen's.
class VistaWidget {
  constructor(card, info) {
    this.info = info;
    this.id = info.id;
    this.view = info.view;
    this.steps = [];
    this.items = new Map();
    this.machine = new Map();
    this.shape = null;
    this.generation = 0;
    this.presence = info.presence || "idle";
    this.threeD = true;
    this.spin = { yaw: -0.6, pitch: 0.5 };
    this.stream = null;
    this.flowing = false;
    this.lastAt = null;            // when a step last landed, in wall time
    this.build(card);
  }

  // ------------------------------------------------------------- the frame
  build(card) {
    const info = this.info;
    card.className = `widget kind-${info.kind}`;
    card.id = `widget-${info.id}`;
    card.innerHTML = "";

    const head = document.createElement("header");
    head.className = "w-head";
    const stage = document.createElement("span");
    stage.className = "w-stage";
    stage.textContent = info.stage;
    const title = document.createElement("span");
    title.className = "w-title";
    title.textContent = info.title;
    const badge = document.createElement("span");
    badge.className = "w-badge";
    head.append(stage, title, badge);

    const watching = document.createElement("p");
    watching.className = "w-watching";
    // Every panel states what it is watching, always. Four panels that all say
    // "live" with one of them silently dead is the failure this must not have.
    watching.textContent = `watching ${info.watching}`;

    const body = document.createElement("div");
    body.className = "w-body";
    const canvas = document.createElement("canvas");
    canvas.width = 900;
    canvas.height = 320;
    const empty = document.createElement("div");
    empty.className = "w-empty";
    body.append(canvas, empty);

    const readout = document.createElement("div");
    readout.className = "w-readout";

    const foot = document.createElement("footer");
    foot.className = "w-foot";
    const at = document.createElement("span");
    at.className = "w-at";
    const pause = document.createElement("button");
    pause.type = "button";
    pause.textContent = "pause";
    // A control is posted to THIS widget's clock. Pausing one panel leaves
    // every other panel running, which is the whole point of a clock each.
    pause.addEventListener("click", () => this.post(pause.dataset.next || "pause"));
    const note = document.createElement("span");
    note.className = "w-note";
    foot.append(at, pause, note);

    card.append(head, watching, body, readout, foot);
    Object.assign(this, {
      card, canvas, ctx: canvas.getContext("2d"), badge, empty, readout,
      at, pause, note, titleNode: title,
    });
    this.buildReadout();
    this.say(this.presence);
    this.draw();
  }

  buildReadout() {
    const spec = window.VistaViews.READOUTS[this.view] || [];
    this.readout.innerHTML = "";
    this.slots = spec.map(([label]) => {
      const row = document.createElement("div");
      const name = document.createElement("span");
      name.className = "label"; name.textContent = label;
      const value = document.createElement("span");
      value.className = "value"; value.textContent = "—";
      row.append(name, value);
      this.readout.appendChild(row);
      return value;
    });
  }

  // ------------------------------------------------------------ what it says
  say(presence, detail = "") {
    this.presence = presence;
    this.card.dataset.presence = presence;
    const word = {
      idle: "idle", live: "live", holding: "holding past values",
      finished: "finished", failed: "failed",
    }[presence] || presence;
    this.badge.textContent = detail ? `${word} · ${detail}` : word;
    this.badge.className = `w-badge p-${presence}`;
    // The empty state is never blank: it says what this panel is for and what
    // would fill it, so the screen teaches the process with nothing running.
    const about = window.VistaViews.ABOUT[this.view] || "what this source sends";
    if (presence === "idle") {
      this.empty.hidden = false;
      this.empty.innerHTML =
        `<b>nothing has been fed to this panel yet.</b>` +
        `<span>it will show ${about}</span>` +
        `<span>fed by <code>${this.info.watching}</code></span>` +
        (this.info.feeds.length
          ? `<span>and feeds ${this.info.feeds.join(", ")}</span>`
          : "");
    } else {
      this.empty.hidden = true;
    }
    this.at.textContent = this.steps.length
      ? `observation ${this.steps.length}` + (presence === "holding" ? " · the last one" : "")
      : "no observations yet";
  }

  async post(action, extra = {}) {
    const answer = await fetch(`/w/${encodeURIComponent(this.id)}/control`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ action, ...extra }),
    }).then((r) => r.json()).catch(() => ({ error: "the control did not reach the server" }));
    if (answer.error) { this.note.textContent = answer.error; return; }
    // A finished panel's stream was closed when it finished, so a control that
    // starts a new run has to be rejoined -- otherwise the panel keeps showing
    // the old result while the clock is already on the next generation.
    if (answer.generation !== this.generation) { this.connect(); return; }
    this.applyState(answer);
  }

  applyState(state) {
    this.pause.textContent = state.playing ? "pause" : "play";
    this.pause.dataset.next = state.playing ? "pause" : "play";
    if (state.note) this.note.textContent = state.note;
  }

  // ------------------------------------------------------------ its own stream
  connect() {
    if (this.stream) this.stream.close();
    // The snapshot a stream opens with is the WHOLE run so far, so anything
    // already held has to go first. Appending a replay to what was drawn
    // before would put two runs in one picture, which is the worst thing a
    // panel can do quietly.
    this.steps.length = 0;
    this.items.clear();
    this.machine.clear();
    this.stream = new EventSource(`/w/${encodeURIComponent(this.id)}/events`);

    this.stream.addEventListener("open", (e) => {
      const opened = JSON.parse(e.data);
      this.generation = opened.generation;
      if (opened.view !== this.view) {       // the source named its own view
        this.view = opened.view;
        this.buildReadout();
      }
      if (opened.stage) this.titleNode.title = opened.stage;
      this.applyState(opened);
      if (this.view === "pipeline" && !this.shape) this.loadShape();
      // The snapshot that follows replays every step this widget already has,
      // so a reload of a finished panel gets its RESULT back, not a blank box.
      this.say(this.steps.length ? this.presence : "idle");
    });

    this.stream.addEventListener("reset", (e) => {
      const info = JSON.parse(e.data);
      this.generation = info.generation;
      this.steps.length = 0;
      this.items.clear();
      this.machine.clear();
      this.applyState(info);
      this.say("idle");
      this.draw();
    });

    this.stream.addEventListener("step", (e) => {
      const step = JSON.parse(e.data);
      if (step.generation !== this.generation) return;    // a step from the old run
      this.steps.push(step);
      this.lastAt = Date.now();
      if (step.item) {
        this.items.set(step.item, step.state);
        this.machine.set(step.item, {
          rows: step.values.rows || 0,
          status: step.state.status,
          seconds: step.state.seconds,
          pulse: performance.now(),
        });
      }
      this.say("live");
      this.readoutOf(step);
      this.draw();
    });

    this.stream.addEventListener("done", (e) => {
      // **A finished widget does not disappear.** It keeps what it drew; the
      // result is what this panel has become.
      const ending = JSON.parse(e.data);
      this.say("finished", `${ending.steps} observations`
        + (ending.source_status ? ` · the source ${ending.source_status}` : ""));
      this.stream.close();
    });

    this.stream.addEventListener("failed", (e) => {
      const info = JSON.parse(e.data);
      this.say("failed", info.error);
      this.note.textContent = info.error;
      this.stream.close();
    });

    this.stream.onerror = () => {
      if (this.presence === "finished" || this.presence === "failed") return;
      this.say(this.steps.length ? "holding" : "idle", "the connection to this source was lost");
    };
    return this;
  }

  /** A stream that is open and silent is holding the past, not showing the now. */
  tick(quietAfter = 6000) {
    if (this.presence !== "live") return;
    if (this.lastAt && Date.now() - this.lastAt > quietAfter) {
      this.say("holding", `nothing new for ${Math.round((Date.now() - this.lastAt) / 1000)}s`);
    }
  }

  async loadShape() {
    const answer = await fetch(`/w/${encodeURIComponent(this.id)}/shape`)
      .then((r) => r.json()).catch(() => null);
    if (!answer || answer.error) return;
    this.shape = answer;
    this.draw();
  }

  readoutOf(step) {
    const spec = window.VistaViews.READOUTS[this.view] || [];
    spec.forEach(([, get], i) => {
      if (this.slots[i]) this.slots[i].textContent = get(step);
    });
  }

  draw() {
    const result = window.VistaViews.render(this.view, {
      ctx: this.ctx,
      w: this.canvas.width,
      h: this.canvas.height,
      steps: this.steps,
      items: this.items,
      machine: this.machine,
      shape: this.shape,
      threeD: this.threeD,
      spin: this.spin,
      selection: null,
    });
    if (result.animating && !this.flowing) {
      this.flowing = true;
      requestAnimationFrame(() => { this.flowing = false; this.draw(); });
    }
  }
}

window.VistaWidget = VistaWidget;

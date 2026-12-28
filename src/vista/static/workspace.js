// The screen: a fixed frame of panels, built once from the layout.
//
// **Every core widget is painted before anything runs.** The page asks
// `/workspace` what panels exist, builds all of them, and then opens one stream
// per panel. Nothing here creates a panel when work starts or removes one when
// work stops: a panel that has never been fed says so, in its own stage, with
// the source that would fill it named.
//
// Grid or tabs is decided HERE, by the page, from the width it actually has --
// not by a setting somebody has to keep. On a laptop the panels sit in a grid;
// on a narrow screen they become tabs, because three half-width canvases on a
// phone are three things you cannot read.
const el = (id) => document.getElementById(id);
const widgets = new Map();
let order = [];
let mode = null;
let active = null;

async function load() {
  const screen = await fetch("/workspace").then((r) => r.json()).catch(() => null);
  if (!screen || screen.error) {
    el("process").textContent = screen ? screen.error : "this screen could not be read";
    return;
  }
  document.title = `Vista · ${screen.title}`;
  el("title").textContent = screen.title;
  drawProcess(screen);

  const board = el("board");
  board.innerHTML = "";
  order = screen.widgets.map((info) => info.id);
  for (const info of screen.widgets) {
    const card = document.createElement("section");
    board.appendChild(card);
    widgets.set(info.id, new window.VistaWidget(card, info));
  }
  buildTabs(screen);
  decide();
  // The frame exists first and the streams arrive into it, which is why an
  // empty panel is a state of this screen rather than a missing panel.
  for (const widget of widgets.values()) widget.connect();
  setInterval(() => { for (const widget of widgets.values()) widget.tick(); }, 2000);
}

/** The whole process, named and in order, whether or not anything is running. */
function drawProcess(screen) {
  const box = el("process");
  box.innerHTML = "";
  screen.process.forEach((stage, i) => {
    if (i) {
      const arrow = document.createElement("span");
      arrow.className = "arrow";
      arrow.textContent = "→";
      box.appendChild(arrow);
    }
    const node = document.createElement("button");
    node.type = "button";
    node.className = "stage";
    node.innerHTML =
      `<b>${stage.stage}</b>` +
      `<span>${stage.widgets.map((id) => {
        const info = screen.widgets.find((w) => w.id === id);
        return `${info.source}`;
      }).join(" · ")}</span>`;
    node.title = `panels: ${stage.widgets.join(", ")}`
      + (stage.feeds.length ? ` → feeds ${stage.feeds.join(", ")}` : "");
    node.addEventListener("click", () => show(stage.widgets[0]));
    box.appendChild(node);
  });
}

function buildTabs(screen) {
  const bar = el("tabs");
  bar.innerHTML = "";
  for (const info of screen.widgets) {
    const tab = document.createElement("button");
    tab.type = "button";
    tab.dataset.widget = info.id;
    tab.innerHTML = `${info.title}<i class="dot"></i>`;
    tab.addEventListener("click", () => show(info.id));
    bar.appendChild(tab);
  }
}

function show(id) {
  active = id;
  if (mode !== "tabs") {
    const card = el(`widget-${id}`);
    if (card) card.scrollIntoView({ behavior: "smooth", block: "center" });
    return;
  }
  paint();
}

function paint() {
  for (const [id, widget] of widgets) {
    const shown = mode !== "tabs" || id === active;
    widget.card.hidden = !shown;
    if (shown) widget.draw();
  }
  for (const tab of el("tabs").children) {
    const id = tab.dataset.widget;
    tab.className = id === active ? "on" : "";
    const dot = tab.querySelector(".dot");
    if (dot) dot.className = `dot p-${widgets.get(id)?.presence || "idle"}`;
  }
}

/** Grid, or tabs. The page reads its own width and decides. */
function decide() {
  const next = window.innerWidth < 900 || order.length > 4 && window.innerWidth < 1200
    ? "tabs" : "grid";
  if (next === mode) { paint(); return; }
  mode = next;
  document.body.dataset.mode = mode;
  if (mode === "tabs" && !active) active = order[0];
  el("mode").textContent = mode === "tabs"
    ? "narrow screen · one panel at a time"
    : `${order.length} panels · grid`;
  paint();
}

window.addEventListener("resize", decide);
// The badges change as streams move; the tab dots follow them.
setInterval(paint, 1000);
load();

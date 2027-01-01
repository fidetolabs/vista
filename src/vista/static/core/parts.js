/* The parts: every component the screen is drawn from, and nothing above them.
 *
 * **This file exists so that a widget and a page cannot disagree.** The four
 * hand-built pages and the widgets an agent composes are two arrangements of
 * the same evidence, and the moment each one owns its own row renderer they
 * begin to drift: one calls a failed step red and the other calls it grey, and
 * a reader who saw both has been told two things about one fact. So the parts
 * were lifted out of `core.js` rather than copied beside it -- `core.js` keeps
 * the pages and the shell, `widgets.js` keeps the catalog's renderers, and both
 * import their vocabulary from here.
 *
 * Three rules this file inherits from the wrapper and is now the keeper of:
 *
 * 1. IT KNOWS NO TOOL. Search for `qanat`, `lemma` or `vela` and there is
 *    nothing to find. A part renders what an address says it is and follows
 *    the relations it was handed.
 * 2. IT TAKES NO ADDRESS APART. Not even to shorten one for a label: the
 *    owner's own title is the short name.
 * 3. IT COMPUTES NOTHING AND FETCHES NOTHING. Every part here is a pure
 *    function from data somebody else read to a DOM node. That is what makes
 *    them safe for a widget, whose whole guarantee is that the values on it
 *    were bound by Vista rather than produced by a model.
 */

// ------------------------------------------------------------- components

export const el = (tag, attrs = {}, ...kids) => {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === null || v === undefined) continue;
    if (k === 'class') node.className = v;
    else if (k === 'text') node.textContent = v;
    else if (k.startsWith('on')) node.addEventListener(k.slice(2), v);
    else node.setAttribute(k, v);
  }
  for (const kid of kids.flat()) {
    if (kid === null || kid === undefined || kid === false) continue;
    node.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
  }
  return node;
};

/** Where a clicked address goes. The standalone pages answer it one way and
 *  the chat app another, and THAT is the whole of the difference between them.
 *
 *  **The main panel is for root screens; anything you click INSIDE a widget
 *  opens beside it.** A reader digging through a lineage or a call list is
 *  following a thread of thought, and replacing the screen they are reading
 *  with the thing they just glanced at loses the place they were reading from.
 *  The pages app has no beside, so it keeps the old answer; the chat app
 *  installs its own here, once, and every address rendered anywhere obeys it
 *  without a single widget knowing which app it is drawn in.
 */
let opensAt = (address) => `#/thing/${address}`;

/** Install where a clicked address opens. Called by the shell, never by a
 *  widget: a component that chose its own destination would be a component
 *  that knows what app it is in. */
export const addressesOpenAt = (where) => {
  opensAt = typeof where === 'function' ? where : ((a) => `#/thing/${a}`);
};

/** The href for an address, wherever it is drawn. **Every link to an address
 *  in this product is built here**, including the ones inside an SVG: a node
 *  in a lineage graph that writes its own `#/thing/` is a second opinion about
 *  where clicking goes, and the reader meets it as the panel throwing them out
 *  of the screen they were reading. */
export const hrefFor = (address) => opensAt(address);

/** THE link. Every address rendered anywhere goes through this one function,
 *  which is what makes "click through to the exact page" true everywhere at
 *  once rather than page by page. */
export const addressLink = (address, label) =>
  el('a', { class: 'addr', href: opensAt(address), title: address },
    label || address);

/** THE status word. One place decides how a source's word looks.
 *  Nothing said is NOTHING DRAWN: a node from the lineage carries no status by
 *  design, and painting it "unknown" would read as a claim about the thing. */
export const pill = (status) => (status
  ? el('span', { class: `pill ${status.replace(/[^a-z]/gi, '')}` }, status)
  : null);

/** The same four words as a MARK rather than a word.
 *
 *  His call: a status page scanned down a column of rows is read by shape, and
 *  nine rows of block capitals is nine things to read. The ring draws the
 *  emitter's own `progress` when the emitter stated one -- a quarter turn for
 *  0.25 -- and nothing but the status colour when it did not. **An absent
 *  progress is not zero and is not a full ring**: the arc is simply missing,
 *  and `running` with no progress stated spins instead, which says *in flight,
 *  nobody said how far* without claiming a number.
 *
 *  The word survives as the title attribute, because the word is the emitter's
 *  and a shape is Vista's reading of it.
 */
export function statusMark(status, progress) {
  if (!status) return null;
  const clean = String(status).replace(/[^a-z]/gi, '');
  const stated = typeof progress === 'number' && progress >= 0 && progress <= 1;
  const r = 6.5;
  const circumference = 2 * Math.PI * r;
  const ns = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(ns, 'svg');
  svg.setAttribute('class', `mark ${clean}${stated ? ' stated' : ''}`);
  svg.setAttribute('viewBox', '0 0 18 18');
  svg.setAttribute('width', '15'); svg.setAttribute('height', '15');
  const track = document.createElementNS(ns, 'circle');
  track.setAttribute('class', 'mark-track');
  track.setAttribute('cx', '9'); track.setAttribute('cy', '9'); track.setAttribute('r', String(r));
  svg.append(track);
  if (stated) {
    const arc = document.createElementNS(ns, 'circle');
    arc.setAttribute('class', 'mark-arc');
    arc.setAttribute('cx', '9'); arc.setAttribute('cy', '9'); arc.setAttribute('r', String(r));
    arc.setAttribute('stroke-dasharray',
      `${(circumference * progress).toFixed(2)} ${circumference.toFixed(2)}`);
    svg.append(arc);
  }
  if (clean === 'finished' || clean === 'ok') {
    const tick = document.createElementNS(ns, 'path');
    tick.setAttribute('class', 'mark-glyph');
    tick.setAttribute('d', 'M5.6 9.2 L8 11.6 L12.6 6.4');
    svg.append(tick);
  } else if (clean === 'failed' || clean === 'orphan') {
    const bar = document.createElementNS(ns, 'path');
    bar.setAttribute('class', 'mark-glyph');
    bar.setAttribute('d', 'M9 5.4 L9 10 M9 12 L9 12.6');
    svg.append(bar);
  }
  const box = el('span', { class: 'markbox', title: String(status) }, svg);
  if (stated) box.append(el('span', { class: 'markpct' }, `${Math.round(progress * 100)}%`));
  return box;
}

export const kindTag = (kind) => el('span', { class: 'kindtag' }, kind || '');

/** THE row. Live, lineage, relations and search all render rows of things.
 *
 *  **A thing is named by its ADDRESS; the title is a description beside it.**
 *  This row briefly led with the owner's title instead, which is the same
 *  mistake the mcp inventory made: `financials` and `research` went from three
 *  panels of addresses to three panels of sentences, and a reader could no
 *  longer see the thing's own name at all. The title is dropped entirely when
 *  it is merely the tail of the address, because a row reading
 *  `qanat:table/check/metrics.pe   metrics.pe` makes a reader compare two
 *  strings to learn nothing. */
export const rowOf = (thing) => {
  const address = thing.address || thing.identity;
  const title = thing.title && !String(address).endsWith(thing.title)
    ? thing.title : null;
  return el('div', { class: 'row' },
    kindTag(thing.kind),
    addressLink(address, null),
    title ? el('span', { class: 'meta' }, title) : null,
    thing.note ? el('span', { class: 'meta' }, thing.note) : null,
    pill(thing.status));
};

export const rowsOf = (things, emptyNote) => (things.length
  ? el('div', { class: 'rows' }, things.map(rowOf))
  : el('div', { class: 'empty' }, emptyNote));

/** What a stated value reads as. **`String(x)` on anything structured prints
 *  `[object Object]`, which is Vista failing to say what a tool said** -- it
 *  showed up under a call's `segments`, a list of objects, as six copies of
 *  that phrase. A structured value is shown as the JSON the emitter sent,
 *  which is its own word for itself; nothing is summarised and nothing is
 *  dropped. */
export const said = (v) => {
  if (v === null || v === undefined) return '—';
  if (typeof v === 'object') {
    try { return JSON.stringify(v); } catch (_) { return String(v); }
  }
  return String(v);
};

/** THE table. Borrowed rows and a tool's parameters are the same shape, and
 *  two table renderers would drift apart on the day one gained sticky headers. */
export const dataTable = (columns, rows) => el('div', { class: 'rowsbox' },
  el('table', { class: 'log' },
    el('thead', {}, el('tr', {}, columns.map((c) => el('th', {}, c)))),
    el('tbody', {}, rows.map((r) => el('tr', {},
      r.map((cell) => el('td', { title: said(cell) }, said(cell))))))));

export const kv = (pairs) => el('dl', { class: 'kv' },
  pairs.flatMap(([k, v]) => [el('dt', {}, k), el('dd', { title: said(v) }, said(v))]));

/** The line under a panel's heading naming the thing the panel is ABOUT.
 *
 *  **A panel's own padding is the panel's, not each widget's.** Three widgets
 *  dropped a bare address in as their first body element, so the subject line
 *  sat flush against the panel's left edge while the heading above it was
 *  inset eleven pixels -- the same address, twice on one screen, at two
 *  different margins. One part, so they cannot drift again.
 */
export const subjectLine = (address) => (address
  ? el('div', { class: 'panel-sub' }, addressLink(address, null))
  : null);

export const panel = (title, note, ...body) => el('section', { class: 'panel' },
  el('header', { class: 'panel-h' }, title, note ? el('b', {}, note) : null),
  ...body);

// ------------------------------------------------------------ the servers
//
// One server, and the tools it declared, drawn in one place so the page and
// the widget cannot disagree about what an inventory looks like.

/** THE tool row. Named by its ADDRESS, per his rule; the sentence its owner
 *  wrote is a description that belongs on the tool's own card, never in the
 *  place where the name goes. Beside the name sit the only two things the
 *  record states about a tool in an inventory -- how many times it was called
 *  and when its emitter last spoke -- and a tool nobody called keeps its row
 *  with the count absent, because **an uncalled tool is an idle row and not an
 *  absence**. */
export const toolRow = (tool) => el('div', { class: 'row tool-row' },
  addressLink(tool.address, null),
  el('span', { class: 'meta' }, tool.calls ? `${tool.calls} calls` : ''),
  el('span', { class: 'meta' }, tool.at || ''),
  statusMark(tool.status, null));

/** ONE SERVER as a panel, with its tools nested UNDER it.
 *
 *  **A server is named by its address and its tools live inside it.** The
 *  hand-built mcp page drew exactly this -- a panel per server headed by the
 *  server's own address, a row per tool beneath it -- and the first
 *  composition of that page lost both halves at once: every server and every
 *  tool became a sibling row of one flat `servers` panel, each labelled with
 *  the sentence its owner wrote instead of with its address. The author read
 *  it back as *the past explanational title, not the address* and *each tool
 *  shows up in the page, not under its server*, and he was right both times:
 *  flattened that way the page can no longer answer which server declared
 *  which tool, which is the one question it exists for.
 *
 *  A server whose emitter stated a name but no address is headed by that
 *  stated word rather than by an address this file assembled -- **a page may
 *  not build an address**, and the emitter's own word is still the emitter's.
 */
export const serverPanel = (server) => {
  const tools = server.tools || [];
  const called = tools.filter((tool) => tool.calls).length;
  return panel(
    server.address ? addressLink(server.address, null) : (server.name || ''),
    `${called} of ${tools.length} tools called`,
    tools.length
      ? el('div', { class: 'rows' }, tools.map(toolRow))
      : el('div', { class: 'empty' }, 'no tool declared'));
};

/** The one event table, used by the mcp page and by any face showing raw
 *  statements. One renderer per purpose: a second log table would drift. */
export const logTable = (events) => el('div', { class: 'rowsbox' },
  el('table', { class: 'log' },
    el('thead', {}, el('tr', {},
      ...['seq', 'source', 'subject', 'kind', 'emitter’s clock', 'fields'].map((h) => el('th', {}, h)))),
    el('tbody', {}, events.slice().reverse().map((e) => el('tr', {},
      el('td', { class: 'seq' }, String(e.seq)),
      el('td', {}, e.source),
      el('td', { class: 'subject' }, addressLink(e.subject)),
      el('td', {}, pill(e.kind)),
      el('td', {}, e.at || '—'),
      el('td', { class: 'fields' }, JSON.stringify(e.fields)))))));

/** What one call said, in one line. The reader of a call reads the emitter's
 *  own words and composes nothing: an input nobody stated is absent, not
 *  empty. The six field names skipped here are the ones that identify the
 *  call rather than describe it, and they are already drawn elsewhere on the
 *  row -- repeating them as "what went in" would read as arguments. */
export function callLine(event) {
  const f = event.fields || {};
  const went_in = Object.entries(f)
    .filter(([k]) => !['run', 'server', 'tool', 'order', 'status', 'title'].includes(k))
    .map(([k, v]) => `${k}=${typeof v === 'string' ? v : JSON.stringify(v)}`);
  return {
    seq: event.seq,
    status: f.status || event.kind,
    progress: typeof f.progress === 'number' ? f.progress : null,
    at: event.at,
    said: went_in.join(' · '),
    ref: f.ref || null,
  };
}

export const liveLine = (line) => el('div', { class: `live-line ${line.status}`,
                                              'data-seq': String(line.seq) },
  el('span', { class: 'live-seq' }, String(line.seq)),
  statusMark(line.status, line.progress),
  el('span', { class: 'live-said' }, line.said || ''),
  line.ref ? addressLink(line.ref) : null);

/** One call as a row in a sequence: the agent's own count, its state, what it
 *  was asked and when the emitter says it happened. The page and the widget
 *  that both show "what did this run do" are showing this row. */
export const callRow = (event) => {
  const f = event.fields || {};
  const line = callLine(event);
  return el('div', { class: 'row callrow' },
    el('span', { class: 'live-seq' }, f.order !== undefined ? `#${f.order}` : ''),
    statusMark(line.status, line.progress),
    addressLink(event.subject, null),
    el('span', { class: 'meta' }, f.at || ''),
    el('span', { class: 'live-said' }, line.said || ''));
};

/** THE content view. The viewer page and the thing page both open things, and
 *  they must not disagree about what a borrowed SVG looks like. */
export function contentOf(address, answer, about = null) {
  if (!answer.ok) {
    // **A table that was declared and never written is not a broken table.**
    // Its owner's error is true -- there genuinely is no such table in the
    // store -- but a reader meeting a catalog error under a metric concludes
    // something is wrong with Vista, when what actually happened is that the
    // job has not run yet. The record already knows: the declaration carried
    // `rows: null`. So the declaration is said first, in the owner's own
    // terms, and the owner's sentence is kept underneath it rather than
    // replaced -- nothing is softened, only ordered.
    const said = (about && about.attributes && about.attributes.values) || {};
    const declared = about && about.known && said.rows === null
      && said.producer;
    return el('div', { class: 'unreachable' },
      declared
        ? `${about.owner} declared this table and has not written it yet`
          + `\nits producer is ${said.producer}, and it has never run here`
          + `\n\n${answer.body.why || answer.body.error || answer.status}`
        : `not reachable\n${answer.body.why || answer.body.error || answer.status}`);
  }
  const got = answer.body;
  let body;
  if (got.media === 'svg') {
    body = el('div', { class: 'svgwrap' });
    body.innerHTML = got.body;            // the owner's own drawing, as drawn
  } else if (got.media === 'rows') {
    // A sample is not the table, and the panel says which it is showing.
    const { columns, rows } = got.body;
    body = el('div', {},
      dataTable(columns, rows),
      el('div', { class: 'hint' },
        `${got.about.rows} rows shown`
        + (got.about.of ? ` of ${got.about.of} the catalog counted` : '')
        + ` — the first ${got.about.limit}, in the order the store returned them`));
  } else if (got.media === 'json') {
    body = el('pre', { class: 'json' }, JSON.stringify(got.body, null, 2));
  } else {
    body = el('div', { class: 'doc' }, got.body ?? '');
  }
  return el('div', {},
    body,
    el('div', { class: 'borrowed' },
      `borrowed from ${got.owner} · ${got.cached ? 'from Vista’s cache' : 'read just now'}`,
      ' · ',
      el('a', { class: 'btn',
                href: `${hrefFor(address)}${hrefFor(address).includes('?') ? '&' : '?'}refresh=1` },
        're-read'),
    ),
  );
}

// ---------------------------------------------------------------- lineage

export function graphSvg(graph, root) {
  // **Depth in waves, not in passes.** Walking the edge list repeatedly gives
  // a node whatever depth the list order hands it, so a thing two hops out
  // lands in the first column and its edge is drawn as a diagonal across
  // everything else. A proper breadth-first walk puts every node exactly as
  // far from the root as it really is.
  const near = new Map();
  for (const e of graph.edges) {
    if (!near.has(e.src)) near.set(e.src, []);
    if (!near.has(e.dst)) near.set(e.dst, []);
    near.get(e.src).push(e.dst);
    near.get(e.dst).push(e.src);
  }
  const depthOf = new Map([[root, 0]]);
  let wave = [root];
  while (wave.length) {
    const next = [];
    for (const here of wave) {
      for (const there of near.get(here) || []) {
        if (depthOf.has(there)) continue;
        depthOf.set(there, depthOf.get(here) + 1);
        next.push(there);
      }
    }
    wave = next;
  }

  const columns = new Map();
  for (const n of graph.nodes) {
    const d = depthOf.get(n.address) ?? 1;
    if (!columns.has(d)) columns.set(d, []);
    columns.get(d).push(n);
  }
  const W = 230; const H = 54; const GX = 170; const GY = 22;
  const at = new Map();
  let tallest = 0;
  for (const nodes of columns.values()) tallest = Math.max(tallest, nodes.length);
  const height = 40 + tallest * (H + GY);
  for (const [d, nodes] of [...columns].sort((a, b) => a[0] - b[0])) {
    // Each column is centred against the tallest, so a lone root sits beside
    // the middle of what it points at rather than at the top of it.
    const top = (height - nodes.length * (H + GY)) / 2;
    nodes.forEach((n, i) => at.set(n.address, { x: 20 + d * (W + GX), y: top + i * (H + GY) }));
  }
  const width = 40 + (Math.max(...columns.keys()) + 1) * (W + GX);

  const svg = el('div', { class: 'graphwrap' });
  const ns = 'http://www.w3.org/2000/svg';
  const draw = document.createElementNS(ns, 'svg');
  draw.setAttribute('width', String(width));
  draw.setAttribute('height', String(height));

  // **A label belongs ON its edge.** Putting every label in one column at a
  // fixed spacing reads as a list beside the picture: the names stop lining up
  // with the curves the moment two nodes are not the same distance apart, and
  // a reader cannot tell which line is which. Each one is placed at the middle
  // of its own curve, nudged until it is not sitting on another.
  const placed = [];
  const free = (x, y, w) => !placed.some((box) =>
    Math.abs(box.y - y) < 13 && x < box.x + box.w + 6 && box.x < x + w + 6);

  for (const e of graph.edges) {
    const a = at.get(e.src); const b = at.get(e.dst);
    if (!a || !b) continue;
    const forward = b.x > a.x;
    const x1 = forward ? a.x + W : a.x; const y1 = a.y + H / 2;
    const x2 = forward ? b.x : b.x + W; const y2 = b.y + H / 2;
    // A gentle bend, not a half-span one: a deep curve keeps a fan of edges
    // bundled together for most of its run, and bundled edges put their labels
    // back in a column however carefully each one is placed.
    const bend = Math.min(60, Math.abs(x2 - x1) / 3);
    const c1 = forward ? x1 + bend : x1 - bend;
    const c2 = forward ? x2 - bend : x2 + bend;
    const path = document.createElementNS(ns, 'path');
    path.setAttribute('class', 'link');
    path.setAttribute('d', `M${x1},${y1} C${c1},${y1} ${c2},${y2} ${x2},${y2}`);
    draw.append(path);

    // **The label is pinned to the node it points at, not to a point on the
    // curve.** Anywhere along the line is a guess: every edge in a fan shares
    // the same two columns, so geometry gives them all the same x and the
    // names end up stacked in a column that belongs to nothing. Against the
    // arriving node there is no guessing left -- the name sits on the row it
    // names, which is also the row a reader's eye is already on.
    // Pinned to the FURTHER node, not to the arrow's head: a hub has every
    // edge touching it, so anchoring on direction stacks half the names on
    // the one node they all have in common and tells a reader nothing. The
    // far end is unique to each edge, which is what makes the name readable.
    const away = (depthOf.get(e.dst) ?? 1) >= (depthOf.get(e.src) ?? 1);
    const fx = away ? x2 : x1; const fy = away ? y2 : y1;
    const inward = away ? forward : !forward;
    const wide = e.edge.length * 6.1 + 10;
    const lx = inward ? fx - 9 - wide : fx + 9;
    let ly = fy;
    for (let n = 0; n < 6 && !free(lx, ly, wide); n += 1) {
      ly = fy + (n % 2 ? 1 : -1) * Math.ceil((n + 1) / 2) * 15;   // two edges, one node
    }
    placed.push({ x: lx, y: ly, w: wide });

    const chip = document.createElementNS(ns, 'rect');
    chip.setAttribute('class', 'linkchip');
    chip.setAttribute('x', String(lx)); chip.setAttribute('y', String(ly - 9));
    chip.setAttribute('width', String(wide)); chip.setAttribute('height', '16');
    const label = document.createElementNS(ns, 'text');
    label.setAttribute('class', 'linklabel');
    label.setAttribute('x', String(lx + wide / 2)); label.setAttribute('y', String(ly + 3));
    label.setAttribute('text-anchor', 'middle');
    label.textContent = e.edge;
    draw.append(chip, label);
  }

  for (const n of graph.nodes) {
    const p = at.get(n.address);
    if (!p) continue;
    const a = document.createElementNS(ns, 'a');
    a.setAttribute('href', hrefFor(n.address));
    a.setAttribute('class', `node ${n.address === root ? 'root' : ''}`);
    const rect = document.createElementNS(ns, 'rect');
    rect.setAttribute('x', String(p.x)); rect.setAttribute('y', String(p.y));
    rect.setAttribute('width', String(W)); rect.setAttribute('height', String(H));
    const kind = document.createElementNS(ns, 'text');
    kind.setAttribute('class', 'kind');
    kind.setAttribute('x', String(p.x + 10)); kind.setAttribute('y', String(p.y + 17));
    kind.textContent = `${n.owner} · ${n.kind}`;
    const name = document.createElementNS(ns, 'text');
    name.setAttribute('class', 'name');
    name.setAttribute('x', String(p.x + 10)); name.setAttribute('y', String(p.y + 36));
    // The page may not take an address apart -- not even to shorten it for a
    // label. The owner's own title is the short name; a thing nobody titled
    // shows its address, trimmed from the FRONT so the identifying tail stays.
    const label = (n.fields && n.fields.title) || n.address;
    name.textContent = label.length > 30 ? `…${label.slice(-29)}` : label;
    a.append(rect, kind, name);
    draw.append(a);
  }
  svg.append(draw);
  return svg;
}

/** The same graph as a walk of hops, for when the drawing stops being legible.
 *
 *  **Refusing to draw is not an answer.** Past about a dozen nodes an isometric
 *  tangle lies about which line goes where -- but "too many to draw" leaves a
 *  reader with nothing, which is worse than an ugly picture. So the walk is the
 *  same graph read as rows, and which hop a thing sits on is layout rather than
 *  a claim: every row is still an edge a source stated, and the walk decides
 *  only where it is drawn.
 */
export function hopWalk(graph, root, hops) {
  const edges = graph.edges || [];
  const hopOf = new Map([[root, 0]]);
  const edgeTo = new Map();
  for (let step = 0; step < hops; step += 1) {
    for (const e of edges) {
      for (const [from, to] of [[e.src, e.dst], [e.dst, e.src]]) {
        if (hopOf.has(from) && !hopOf.has(to)) {
          hopOf.set(to, hopOf.get(from) + 1);
          edgeTo.set(to, from === e.src ? `${e.edge} →` : `← ${e.edge}`);
        }
      }
    }
  }
  const byHop = new Map();
  for (const node of graph.nodes || []) {
    const hop = hopOf.get(node.address);
    if (hop === undefined || hop === 0) continue;
    byHop.set(hop, (byHop.get(hop) || []).concat([node]));
  }
  return el('div', {}, ...[...byHop.keys()].sort((a, b) => a - b).map((hop) =>
    el('div', { class: 'hopgroup' },
      el('div', { class: 'hophead' }, hop === 1 ? 'one hop away' : `${hop} hops away`),
      el('div', { class: 'rows' }, byHop.get(hop).map((n) => el('div', { class: 'row' },
        el('span', { class: 'edge' }, edgeTo.get(n.address) || ''),
        kindTag(n.kind),
        addressLink(n.address, (n.fields && n.fields.title) || null)))))));
}
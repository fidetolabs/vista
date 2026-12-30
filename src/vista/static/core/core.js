/* The wrapper: pages composed from six reads, and nothing else.
 *
 * Three rules this file is answerable for, in the order they are easiest to
 * break:
 *
 * 1. IT KNOWS NO TOOL. Search this file for "qanat", "lemma" or "vela" and
 *    there is nothing to find. A page renders what an address says it is and
 *    follows the relations it was handed; it never decides what connects to
 *    what, and it never builds a URL for a thing out of its own knowledge.
 *
 * 2. ONE RENDERER PER PURPOSE. `addressLink`, `pill`, `rowsOf`, `kv` and
 *    `contentOf` are each defined once and used by every page that needs that
 *    purpose. A second component for a job one of these already does is the
 *    thing the author asked not to build, and it is also how two pages come to
 *    disagree about what "failed" looks like.
 *
 * 3. IT COMPUTES NOTHING AND CACHES NOTHING. Every number shown came out of a
 *    read. If a page seems to need an arithmetic, the question is which fold
 *    should be reporting it.
 *
 * The six reads live in `api` below and there are six functions. A seventh
 * would mean an endpoint was added for a page.
 */

// --------------------------------------------------------------- the reads

const api = {
  resolve: (address) => get(`/api/resolve/${address}`),
  graph: (root, depth = 1) => get(`/api/graph?root=${encodeURIComponent(root)}&depth=${depth}`),
  search: (q, limit = 200) => get(`/api/search?q=${encodeURIComponent(q)}&limit=${limit}`),
  content: (address, refresh) => get(`/api/content/${address}${refresh ? '?refresh=1' : ''}`),
  log: (params) => get(`/api/log?${new URLSearchParams(params)}`),
  live: (after, prefix) => new EventSource(
    `/api/live?after=${after}${prefix ? `&prefix=${encodeURIComponent(prefix)}` : ''}`),
};

async function get(path) {
  const answer = await fetch(path);
  const body = await answer.json().catch(() => ({ error: `${answer.status}` }));
  // A not-reachable artifact answers 502 with the owner's own sentence. That is
  // an answer, not a crash, so it comes back as data and the page shows it.
  return { ok: answer.ok, status: answer.status, body };
}

// ------------------------------------------------------------- components

const el = (tag, attrs = {}, ...kids) => {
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

/** THE link. Every address rendered anywhere goes through this one function,
 *  which is what makes "click through to the exact page" true everywhere at
 *  once rather than page by page. */
const addressLink = (address, label) =>
  el('a', { class: 'addr', href: `#/step/${address}/result`, title: address }, label || address);

/** THE status word. One place decides how a source's word looks.
 *  Nothing said is NOTHING DRAWN: a node from the lineage carries no status by
 *  design, and painting it "unknown" would read as a claim about the thing. */
const pill = (status) => (status
  ? el('span', { class: `pill ${status.replace(/[^a-z]/gi, '')}` }, status)
  : null);

const kindTag = (kind) => el('span', { class: 'kindtag' }, kind || '');

/** THE row. Live, lineage, relations and search all render rows of things. */
const rowOf = (thing) => el('div', { class: 'row' },
  kindTag(thing.kind),
  addressLink(thing.address || thing.identity, thing.title),
  thing.note ? el('span', { class: 'meta' }, thing.note) : null,
  pill(thing.status),
);

const rowsOf = (things, emptyNote) => things.length
  ? el('div', { class: 'rows' }, things.map(rowOf))
  : el('div', { class: 'empty' }, emptyNote);

/** THE table. Borrowed rows and a tool's parameters are the same shape, and
 *  two table renderers would drift apart on the day one gained sticky headers. */
const dataTable = (columns, rows) => el('div', { class: 'rowsbox' },
  el('table', { class: 'log' },
    el('thead', {}, el('tr', {}, columns.map((c) => el('th', {}, c)))),
    el('tbody', {}, rows.map((r) => el('tr', {},
      r.map((cell) => el('td', { title: cell === null ? '' : String(cell) },
        cell === null ? '—' : String(cell))))))));

const kv = (pairs) => el('dl', { class: 'kv' },
  pairs.flatMap(([k, v]) => [el('dt', {}, k), el('dd', {}, v === null || v === undefined ? '—' : String(v))]));

const panel = (title, note, ...body) => el('section', { class: 'panel' },
  el('header', { class: 'panel-h' }, title, note ? el('b', {}, note) : null),
  ...body);

/** THE live frame. When the owner says a thing is being drawn RIGHT NOW at a
 *  URL, Vista shows the owner's own moving picture instead of a copy of it:
 *  the same view whether a reader opens Vista or opens the tool. Vista draws
 *  no chart, and a frame is the strongest form of that rule — the motion is
 *  the owner's, and Vista only holds the edge.
 *
 *  `live` and `live_probe` are generic fields. The page asks the probe first,
 *  because a frame cannot be asked across origins whether it loaded, and a
 *  dead frame is worse than a sentence saying the owner is not running. */
async function liveFrame(owner, url, probe) {
  // null means NOT LIVE, and the caller falls back to the still copy. The two
  // are never shown together: they are the same picture, and a page showing a
  // thing twice is asking the reader which one to believe.
  if (probe) {
    try {
      const answer = await fetch(probe, { mode: 'cors' });
      if (!answer.ok) throw new Error(String(answer.status));
    } catch {
      return null;
    }
  }
  const frame = el('iframe', {
    class: 'liveframe', src: url, loading: 'lazy',
    sandbox: 'allow-scripts allow-same-origin', referrerpolicy: 'no-referrer',
  });
  return el('div', {}, frame,
    el('div', { class: 'borrowed' },
      `live from ${owner} · `,
      el('a', { class: 'btn', href: url, target: '_blank', rel: 'noreferrer' },
        `open it in ${owner}`)));
}

/** THE content view. The viewer page and the thing page both open things, and
 *  they must not disagree about what a borrowed SVG looks like. */
function contentOf(address, answer) {
  if (!answer.ok) {
    return el('div', { class: 'unreachable' },
      `not reachable\n${answer.body.why || answer.body.error || answer.status}`);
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
      el('a', { class: 'btn', href: `#/step/${address}/result?refresh=1` }, 're-read'),
    ),
  );
}

// ------------------------------------------------------------------ pages

const pages = {};
//
// Two levels and one rule, after the author's own diagnosis of the four-tab
// version: "4 tabs already have hierarchi... address page belongs nowhere...
// hard to understand exact hierarchi", and then the deeper one -- a board
// listing every tool and log is an inventory of machinery, and what a reader
// is actually following is an investment research pipeline.
//
//   LEVEL 1  #/pipeline            which things are there, in story order
//   LEVEL 2  #/step/<address>/...  one subject, seen four ways
//
// Every click either NAMES A SUBJECT or TURNS the subject already held. The
// agent's own work is not a department: it is /work on the step where it
// happened.

const FACES = ['result', 'origin', 'onward', 'work'];

/** THE rail. Where the reader is in the story, on every screen.
 *
 *  The order is not written here and not stated by any tool: `stage` comes
 *  back from the backend, derived from the relations the sources already
 *  wrote. The page only draws what it is handed, which is why a fourth source
 *  with a new kind lands on the rail with nothing edited. */
function rail(found, here) {
  const lanes = new Map();
  for (const f of found) {
    if (f.stage === null || f.stage === undefined) continue;   // not a stage
    const at = lanes.get(f.stage) || { kinds: new Map(), n: 0 };
    at.kinds.set(f.kind, (at.kinds.get(f.kind) || 0) + 1);
    at.n += 1;
    lanes.set(f.stage, at);
  }
  const order = [...lanes.keys()].sort((a, b) => a - b);
  return el('div', { class: 'rail' }, order.flatMap((stage, i) => {
    const at = lanes.get(stage);
    const kinds = [...at.kinds.entries()].sort((a, b) => b[1] - a[1]);
    const on = here !== undefined && here === stage;
    const box = el('a', {
      class: `lane ${on ? 'on' : ''}`, href: `#/pipeline?stage=${stage}`,
    },
      el('div', { class: 'lane-k' }, kinds.map(([k]) => k).join(' · ')),
      el('div', { class: 'lane-n' }, String(at.n)));
    return i ? [el('span', { class: 'rail-arrow' }, '→'), box] : [box];
  }));
}

/** PIPELINE -- the whole chain, one lane per stage, in the order the work
 *  runs. The entry page: not "every tool and log", but what has been read,
 *  computed, analysed and drawn. */
pages.pipeline = async (page, args) => {
  const all = (await api.search(args.q || '', 800)).body.found || [];
  // A thing the backend gave no stage stands on no chain: it is machinery, and
  // machinery lives on the activity screen. The page applies the answer; it
  // does not decide which kinds are machinery.
  const found = all.filter((f) => f.stage !== null && f.stage !== undefined);
  const offchain = all.length - found.length;
  const lanes = new Map();
  for (const f of found) {
    if (!lanes.has(f.stage)) lanes.set(f.stage, []);
    lanes.get(f.stage).push(f);
  }
  const order = [...lanes.keys()].sort((a, b) => a - b);
  const only = args.stage !== undefined ? Number(args.stage) : null;

  page.append(rail(found, only ?? undefined));
  page.append(el('p', { class: 'sub' }, args.q
    ? `${found.length} things whose address contains “${args.q}”`
    : 'the chain as it actually ran — click anything to open it'));

  for (const stage of order) {
    if (only !== null && stage !== only) continue;
    const things = lanes.get(stage);
    const kinds = new Map();
    for (const f of things) {
      if (!kinds.has(f.kind)) kinds.set(f.kind, []);
      kinds.get(f.kind).push(f);
    }
    for (const [kind, rows] of kinds) {
      page.append(panel(kind, String(rows.length),
        rowsOf(rows.map((f) => ({
          address: f.address, title: f.title, kind: f.kind,
          note: f.openable ? 'openable' : '',
        })), 'nothing')));
    }
  }
  if (!found.length) {
    page.append(el('div', { class: 'empty' },
      'the record is empty — nothing has been read, run or drawn yet'));
  }
  if (only !== null) {
    page.append(el('div', { class: 'hint' },
      el('a', { class: 'btn', href: '#/pipeline' }, 'show the whole chain')));
  }
  if (offchain) {
    page.append(el('div', { class: 'hint' },
      `${offchain} more things stand on no chain — servers, tools and the like. `,
      el('a', { class: 'btn', href: '#/activity' }, 'agent activity')));
  }
};

/** STEP -- one subject, four faces. The subject never changes while you are
 *  here; only the last segment of the route does. */
pages.step = async (page, args) => {
  const address = args.address;
  const face = FACES.includes(args.face) ? args.face : 'result';
  const answer = (await api.resolve(address)).body;

  const found = (await api.search('', 800)).body.found || [];
  page.append(rail(found, answer.stage));

  // `append` is the DOM's, not el()'s: a null handed to it becomes the text
  // "null" on the page, which is how an absent title printed itself.
  page.append(el('h1', {}, answer.kind || 'unknown'),
    el('div', { class: 'identity' }, answer.title || answer.identity));
  if (answer.title) page.append(el('div', { class: 'sub' }, answer.identity));

  page.append(el('div', { class: 'faces' }, FACES.map((name) => el('a', {
    class: `face ${name === face ? 'on' : ''}`,
    href: `#/step/${address}/${name}`,
  }, FACE_WORDS[name]))));

  if (!answer.known) {
    page.append(el('div', { class: 'unreachable' },
      `Vista has never been told about this.\n${answer.why || ''}`));
    return;
  }
  await FACE_DRAW[face](page, address, answer);
};

const FACE_WORDS = {
  result: 'the thing itself',
  origin: '← where it came from',
  onward: 'what it fed →',
  work: 'the agent’s work here',
};

const FACE_DRAW = {};

/** RESULT -- the answer first. A reader who opened a metric wants the number,
 *  not a property sheet, so content comes before anything Vista knows about
 *  it. */
FACE_DRAW.result = async (page, address, answer) => {
  const said = (answer.attributes && answer.attributes.values) || {};

  const framed = typeof said.live === 'string'
    ? await liveFrame(answer.owner, said.live, said.live_probe) : null;
  if (framed) {
    page.append(panel('live, as its owner is drawing it', `from ${answer.owner}`, framed));
  } else if (answer.artifact && answer.artifact.openable) {
    page.append(panel('content', `owned by ${answer.artifact.owner}`,
      contentOf(address, await api.content(address))));
  } else if (answer.artifact) {
    page.append(panel('content', `owned by ${answer.artifact.owner}`,
      el('div', { class: 'empty' },
        `${answer.artifact.owner} owns this, and Vista has no way to ask it for a `
        + `${answer.artifact.kind}'s contents — so there is nothing to open here.`)));
  }

  if (typeof said.description === 'string') {
    page.append(panel('how it works, in its own words', `said by ${answer.attributes.said_by}`,
      el('div', { class: 'doc' }, said.description)));
  }
  if (Array.isArray(said.parameters) && said.parameters.length) {
    page.append(panel('what it takes', String(said.parameters.length),
      dataTable(['name', 'type', 'required', 'what it is'],
        said.parameters.map((f) => [f.name, f.type,
          f.required ? 'required' : 'optional', f.description ?? null]))));
  }

  const facts = [
    ['status', answer.status], ['owner', answer.owner], ['said by', answer.source],
    ['emitter’s clock', answer.at],
  ];
  if (answer.elapsed !== undefined) facts.push([`elapsed by ${answer.elapsed_by}’s clock`, `${answer.elapsed}s`]);
  if (answer.calls) facts.push(['calls', answer.calls]);
  page.append(panel('what is known', null, el('div', { class: 'panel-b' }, kv(facts))));

  const rest = Object.fromEntries(Object.entries(said).filter(([k]) =>
    !['description', 'parameters', 'live', 'live_probe', 'handle', 'title'].includes(k)));
  if (Object.keys(rest).length) {
    page.append(panel('in its own words', null,
      el('div', { class: 'panel-b' }, el('pre', { class: 'json' }, JSON.stringify(rest, null, 2))),
      el('div', { class: 'said' }, `said by ${answer.attributes.said_by}`)));
  }
};

/** ORIGIN -- backwards. Where did this come from? */
FACE_DRAW.origin = async (page, address, answer) => {
  await walk(page, address, answer, 'in', 'nobody has said where this came from');
};

/** ONWARD -- forwards. What happened next? */
FACE_DRAW.onward = async (page, address, answer) => {
  await walk(page, address, answer, 'out', 'nothing has been built on this yet');
};

/** THE walk, both directions out of one renderer -- they are the same question
 *  asked from opposite ends, and two components would disagree the first time
 *  an edge word changed. */
async function walk(page, address, answer, direction, nothing) {
  const relations = answer.relations.filter((r) => r.direction === direction);
  page.append(panel(direction === 'in' ? 'one step back' : 'one step on',
    String(relations.length),
    relations.length
      ? el('div', { class: 'rows' }, relations.map((r) => el('div', { class: 'row' },
        el('span', { class: 'edge' }, r.edge),
        kindTag(r.kind),
        addressLink(r.address, r.title))))
      : el('div', { class: 'empty' }, nothing),
    el('div', { class: 'hint' },
      'every row is a relation the sources stated — the page decided none of them')));

  // One hop, drawn. A picture of two hops around a filing is every other
  // filing in the project and reads as spaghetti -- the rows above are the
  // answer, and the drawing is only worth showing while it is still legible.
  const graph = (await api.graph(address, 1)).body;
  const nodes = (graph.nodes || []).length;
  if (nodes > 1) {
    page.append(panel('the neighbourhood', `${nodes} things · one hop`,
      nodes <= 14
        ? graphSvg(graph, address)
        : el('div', { class: 'empty' },
          `${nodes} things touch this directly — too many to draw without lying `
          + 'about which line goes where. The rows above say it exactly.'),
      graph.truncated ? el('div', { class: 'hint' }, 'there is more beyond this hop') : null));
  }
}

/** WORK -- the agent's own activity, at the step where it happened. This is
 *  the whole answer to "if user want to see log, user click the log page ->
 *  address page -> log again": the log is already filtered to what is on
 *  screen, and nobody re-chooses the subject. */
FACE_DRAW.work = async (page, address, answer) => {
  const touched = answer.relations.filter((r) => ['read', 'produced', 'ran'].includes(r.edge));
  if (touched.length) {
    page.append(panel('what touched it', String(touched.length),
      el('div', { class: 'rows' }, touched.map((r) => el('div', { class: 'row' },
        el('span', { class: 'edge' }, r.edge),
        el('span', { class: 'dir' }, r.direction === 'out' ? '→' : '←'),
        kindTag(r.kind),
        addressLink(r.address, r.title))))));
  }

  const answerLog = (await api.log({ prefix: address, limit: 200, after: 0 })).body;
  page.append(panel('everything said about it', `${answerLog.events.length} of ${answerLog.count}`,
    answerLog.events.length
      ? logTable(answerLog.events)
      : el('div', { class: 'empty' }, 'nothing has been stated about this address'),
    el('div', { class: 'hint' },
      el('a', { class: 'btn', href: `#/events?prefix=${encodeURIComponent(address)}` },
        'open the whole record, filtered to this'))));
};

/** THE log table, used by the work face and by the unscoped record. */
const logTable = (events) => el('div', { class: 'rowsbox' },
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

/** EVENTS -- the raw record over MANY things. Investigation only, one step off
 *  the default, because a log is where you go when something is wrong and not
 *  where you start. */
pages.events = async (page, args) => {
  page.append(el('h1', {}, 'the record'), el('p', { class: 'sub' },
    'every statement, in the order it was made. For digging — the pipeline is where the work is.'));

  const filters = el('div', { class: 'filters' });
  const body = el('div', {});
  const box = panel('events', null, filters, body);
  page.append(box);

  const state = { prefix: args.prefix || '', source: args.source || '', limit: 300 };
  const load = async () => {
    const answer = (await api.log({ ...state, after: 0 })).body;
    box.querySelector('.panel-h').replaceChildren('events', el('b', {},
      `${answer.events.length} shown of ${answer.count}`));
    body.replaceChildren(answer.events.length
      ? logTable(answer.events)
      : el('div', { class: 'empty' }, 'nothing matches'));
  };
  filters.append(
    el('label', {}, 'address starts with'),
    el('input', { value: state.prefix, placeholder: 'an address, or the start of one',
      spellcheck: 'false', oninput: (ev) => { state.prefix = ev.target.value; load(); } }),
    el('label', {}, 'source'),
    el('input', { value: state.source, placeholder: 'who said it', spellcheck: 'false',
      oninput: (ev) => { state.source = ev.target.value; load(); } }),
    el('button', { class: 'btn', onclick: load }, 'reload'));
  await load();
  return load;
};

/** ACTIVITY -- the machinery, kept whole and demoted. Servers, tools and runs
 *  with their status: still here, no longer the front door. */
pages.activity = async (page) => {
  page.append(el('h1', {}, 'agent activity'), el('p', { class: 'sub' },
    'who is alive and what they did. A tool nobody called is an idle row, not an absence.'));

  const fill = async () => {
    const found = (await api.search('vista:', 600)).body.found || [];
    const resolved = await Promise.all(found.map(async (f) => (await api.resolve(f.address)).body));
    const counts = {};
    const byKind = new Map();
    for (const r of resolved) {
      if (r.status) counts[r.status] = (counts[r.status] || 0) + 1;
      if (!byKind.has(r.kind)) byKind.set(r.kind, []);
      byKind.get(r.kind).push({
        address: r.identity, title: r.title, kind: r.kind, status: r.status,
        note: [r.at, r.elapsed !== undefined ? `${r.elapsed}s by ${r.elapsed_by}` : null,
          r.calls ? `${r.calls} calls` : null].filter(Boolean).join(' · '),
      });
    }
    const strip = el('div', { class: 'strip' }, Object.entries(counts).sort().map(([status, n]) =>
      el('div', { class: `tile ${status}` },
        el('div', { class: 'n' }, String(n)), el('div', { class: 'k' }, status))));
    const groups = [...byKind].map(([kind, things]) =>
      panel(kind, String(things.length), rowsOf(things, 'nothing')));
    page.replaceChildren(
      el('h1', {}, 'agent activity'),
      el('p', { class: 'sub' }, 'who is alive and what they did.'),
      strip, ...groups,
      el('div', { class: 'hint' },
        el('a', { class: 'btn', href: '#/events' }, 'open the raw record')));
  };
  await fill();
  return fill;
};

/** SEARCH -- not a page so much as the find box's answer, drawn by the same
 *  pipeline renderer so a hit is placed on the rail where it belongs. */
pages.search = async (page, args) => {
  await pages.pipeline(page, { q: args.q });
};


function graphSvg(graph, root) {
  const depthOf = new Map([[root, 0]]);
  for (let pass = 0; pass < 6; pass += 1) {
    for (const e of graph.edges) {
      if (depthOf.has(e.src) && !depthOf.has(e.dst)) depthOf.set(e.dst, depthOf.get(e.src) + 1);
      if (depthOf.has(e.dst) && !depthOf.has(e.src)) depthOf.set(e.src, depthOf.get(e.dst) + 1);
    }
  }
  const columns = new Map();
  for (const n of graph.nodes) {
    const d = depthOf.get(n.address) ?? 1;
    if (!columns.has(d)) columns.set(d, []);
    columns.get(d).push(n);
  }
  const W = 230; const H = 54; const GX = 70; const GY = 16;
  const at = new Map();
  let tallest = 0;
  for (const [d, nodes] of [...columns].sort((a, b) => a[0] - b[0])) {
    nodes.forEach((n, i) => at.set(n.address, { x: 20 + d * (W + GX), y: 20 + i * (H + GY) }));
    tallest = Math.max(tallest, nodes.length);
  }
  const width = 40 + (Math.max(...columns.keys()) + 1) * (W + GX);
  const height = 40 + tallest * (H + GY);

  const svg = el('div', { class: 'graphwrap' });
  const ns = 'http://www.w3.org/2000/svg';
  const draw = document.createElementNS(ns, 'svg');
  draw.setAttribute('width', String(width));
  draw.setAttribute('height', String(height));

  for (const e of graph.edges) {
    const a = at.get(e.src); const b = at.get(e.dst);
    if (!a || !b) continue;
    const x1 = a.x + W; const y1 = a.y + H / 2; const x2 = b.x; const y2 = b.y + H / 2;
    const path = document.createElementNS(ns, 'path');
    path.setAttribute('class', 'link');
    path.setAttribute('d', `M${x1},${y1} C${x1 + 34},${y1} ${x2 - 34},${y2} ${x2},${y2}`);
    draw.append(path);
    const label = document.createElementNS(ns, 'text');
    label.setAttribute('class', 'linklabel');
    label.setAttribute('x', String((x1 + x2) / 2 - 18));
    label.setAttribute('y', String((y1 + y2) / 2 - 4));
    label.textContent = e.edge;
    draw.append(label);
  }
  for (const n of graph.nodes) {
    const p = at.get(n.address);
    if (!p) continue;
    const a = document.createElementNS(ns, 'a');
    a.setAttribute('href', `#/step/${n.address}/result`);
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
    const tail = n.address.split('/').slice(1).join('/');
    name.textContent = tail.length > 30 ? `…${tail.slice(-29)}` : tail;
    a.append(rect, kind, name);
    draw.append(a);
  }
  svg.append(draw);
  return svg;
}


// ------------------------------------------------------------------ shell

let refreshCurrentPage = null;

/** The route, and the one thing it must never do: take an address apart.
 *  `#/step/<address>/<face>` -- the address carries slashes, so the FACE is
 *  read off the end and everything between is the address, whole. */
function parse(hash) {
  const [path, query] = hash.replace(/^#\/?/, '').split('?');
  const bits = path.split('/').filter((b) => b !== '');
  const name = bits.shift() || 'pipeline';
  const args = Object.fromEntries(new URLSearchParams(query || ''));
  if (name === 'step' && bits.length) {
    if (FACES.includes(bits[bits.length - 1])) args.face = bits.pop();
    args.address = bits.join('/');
  } else if (bits.length) {
    args.address = bits.join('/');
  }
  return { name, args };
}

/** Old routes keep working, because a link that 404s teaches nobody anything.
 *  Each one maps to the place its subject now lives. */
const MOVED = {
  live: (a) => (a.q ? `#/pipeline?q=${encodeURIComponent(a.q)}` : '#/pipeline'),
  log: (a) => `#/events${a.prefix ? `?prefix=${encodeURIComponent(a.prefix)}` : ''}`,
  lineage: (a) => (a.root ? `#/step/${a.root}/origin` : '#/pipeline'),
  view: (a) => (a.address ? `#/step/${a.address}/result` : '#/pipeline'),
  thing: (a) => `#/step/${a.address}/result`,
};

/** Where you are: the level, the subject, the face. Built from the route
 *  alone, so a page added later gets one without asking. */
function trail(name, args, about) {
  const crumbs = document.getElementById('crumbs');
  const bits = [el('a', { href: '#/pipeline' }, 'pipeline')];
  const say = (node) => { bits.push(el('span', { class: 'sep' }, '/'), node); };
  if (name === 'step') {
    say(el('span', { class: 'here' }, (about && about.title) || args.address || ''));
    if (args.face) say(el('span', {}, args.face));
  } else if (name !== 'pipeline') {
    say(el('span', {}, name));
  }
  crumbs.replaceChildren(
    el('a', { class: 'back', href: '#', onclick: (ev) => { ev.preventDefault(); history.back(); } }, '← back'),
    ...bits);
  document.title = `${(about && about.title) || args.address || name} · vista`;
}

async function render() {
  const { name, args } = parse(location.hash);
  if (MOVED[name]) { location.replace(MOVED[name](args)); return; }

  const page = document.getElementById('page');
  page.replaceChildren();
  trail(name, args, null);
  for (const link of document.querySelectorAll('nav a')) {
    link.classList.toggle('on', link.dataset.page === name);
  }
  const draw = pages[name] || pages.pipeline;
  try {
    refreshCurrentPage = await draw(page, args);
  } catch (err) {
    page.append(el('div', { class: 'unreachable' }, `this page could not be drawn\n${err}`));
    refreshCurrentPage = null;
  }
}

function watch() {
  const led = document.getElementById('led');
  const label = document.getElementById('s-stream');
  const count = document.getElementById('s-events');
  let seen = 0;
  let pending = null;
  const stream = api.live(0);
  stream.addEventListener('open', () => { led.classList.add('on'); label.textContent = 'watching the record'; });
  stream.addEventListener('event', (ev) => {
    seen += 1;
    count.textContent = String(JSON.parse(ev.data).seq ?? seen);
    // The page re-reads itself rather than guessing at the change: the fold
    // lives in the backend, and a page that applied an event would be keeping
    // state the record already keeps.
    if (refreshCurrentPage) {
      clearTimeout(pending);
      pending = setTimeout(() => refreshCurrentPage && refreshCurrentPage(), 400);
    }
  });
  stream.addEventListener('error', () => { led.classList.remove('on'); label.textContent = 'stream lost'; });
}

document.getElementById('find').addEventListener('keydown', (ev) => {
  if (ev.key === 'Enter' && ev.target.value.trim()) {
    location.hash = `#/pipeline?q=${encodeURIComponent(ev.target.value.trim())}`;
  }
});

window.addEventListener('hashchange', render);
if (!location.hash) location.hash = '#/pipeline';
render();
watch();

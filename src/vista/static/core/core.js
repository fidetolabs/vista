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
  el('a', { class: 'addr', href: `#/thing/${address}`, title: address }, label || address);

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
  addressLink(thing.address || thing.identity),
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
      el('a', { class: 'btn', href: `#/view/${address}?refresh=1` }, 're-read'),
    ),
  );
}

// ------------------------------------------------------------------ pages

const pages = {};

/** LIVE -- what is alive, and what has never been called.
 *
 * Built from `search` (which hands back addresses) and `resolve` (which hands
 * back one shape each). That is N+1 reads and it is the honest shape: search
 * returning rows would be a seventh read wearing a sixth read's name. For a
 * local instrument with tens of things it costs nothing worth saving. */
pages.live = async (page) => {
  page.append(el('h1', {}, 'live'), el('p', { class: 'sub' },
    'everything Vista has been told about, grouped by what kind of thing it is. '
    + 'A tool nobody called is an idle row, not an absence.'));

  const strip = el('div', { class: 'strip' });
  const groups = el('div', {});
  page.append(strip, groups);

  const fill = async () => {
    // Empty query means every address. The page asks for no owner by name --
    // the kinds it groups by are the ones the record turned out to hold, so a
    // fourth source appears here with nothing edited.
    const found = (await api.search('', 600)).body.found || [];
    const resolved = await Promise.all(found.map(async (f) => (await api.resolve(f.address)).body));

    const counts = {};
    const byKind = new Map();
    for (const r of resolved) {
      if (r.status) counts[r.status] = (counts[r.status] || 0) + 1;
      if (!byKind.has(r.kind)) byKind.set(r.kind, []);
      byKind.get(r.kind).push({
        address: r.identity, kind: r.kind, status: r.status,
        note: [r.at, r.elapsed !== undefined ? `${r.elapsed}s by ${r.elapsed_by}` : null,
          r.calls ? `${r.calls} calls` : null].filter(Boolean).join(' · '),
      });
    }

    strip.replaceChildren(...Object.entries(counts).sort().map(([status, n]) =>
      el('div', { class: `tile ${status}` }, el('div', { class: 'n' }, String(n)), el('div', { class: 'k' }, status))));
    groups.replaceChildren(...[...byKind].map(([kind, things]) =>
      panel(kind + (things.length === 1 ? '' : 's'), String(things.length), rowsOf(things, 'nothing'))));
    if (!resolved.length) {
      groups.replaceChildren(el('div', { class: 'empty' },
        'the record is empty — nothing has declared itself yet'));
    }
  };
  await fill();
  return fill;     // the shell re-runs this when the stream says something new
};

/** LINEAGE -- what is connected to what. */
pages.lineage = async (page, args) => {
  page.append(el('h1', {}, 'lineage'), el('p', { class: 'sub' },
    'the graph as the sources stated it. Every edge is two addresses; click a node to open it.'));

  const root = args.root;
  if (!root) {
    const found = (await api.search('', 600)).body.found || [];
    page.append(panel('pick a root', String(found.length),
      rowsOf(found.map((f) => ({
        address: f.address, kind: f.kind, note: 'open the graph around this',
      })), 'nothing in the record has a graph yet'),
      el('div', { class: 'hint' }, 'a graph is always drawn around one root, to a depth — the whole graph is never materialised')));
    return;
  }

  const depth = Number(args.depth || 2);
  const answer = (await api.graph(root, depth)).body;
  if (answer.error) { page.append(el('div', { class: 'unreachable' }, answer.error)); return; }

  page.append(panel(`around ${root}`, `${answer.nodes.length} nodes · ${answer.edges.length} edges`,
    el('div', { class: 'filters' },
      el('label', {}, 'depth'),
      ...[1, 2, 3, 4].map((d) => el('a', {
        class: `btn ${d === depth ? 'on' : ''}`,
        href: `#/lineage?root=${encodeURIComponent(root)}&depth=${d}`,
      }, String(d))),
      answer.truncated ? el('span', { class: 'meta' }, 'there is more beyond this depth') : null),
    graphSvg(answer, root)));

  page.append(panel('what the walk found', null, rowsOf(answer.nodes.map((n) => ({
    address: n.address, kind: n.kind, note: n.source ? `said by ${n.source}` : 'named by an edge only',
  })), 'nothing')));
};

/** THE graph drawing. Laid out in columns by hop distance from the root, which
 *  is the only ordering the data supports -- an edge has no position. */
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
    a.setAttribute('href', `#/thing/${n.address}`);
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

/** VIEW -- what a thing's content actually looks like. */
pages.view = async (page, args) => {
  page.append(el('h1', {}, 'view'), el('p', { class: 'sub' },
    'the thing itself, fetched from the tool that owns it. Vista keeps no copy.'));

  if (!args.address) {
    // `openable` is the record's answer, not the page's guess: the wrapper does
    // not know which owners have documents and must never decide.
    const openable = ((await api.search('', 600)).body.found || []).filter((f) => f.openable);
    page.append(panel('what can be opened', String(openable.length),
      rowsOf(openable.map((f) => ({ address: f.address, kind: f.kind, note: `owned by ${f.owner}` })),
        'nothing with content has been mentioned yet'),
      el('div', { class: 'hint' }, 'a server or a tool has no content to open — only the things a run read or produced do')));
    return;
  }

  const about = (await api.resolve(args.address)).body;
  const openable = about.artifact && about.artifact.openable;
  page.append(panel(args.address, about.kind,
    el('div', { class: 'panel-b' }, kv([
      ['owner', about.owner], ['status', about.status],
      ['mentioned by', (about.artifact && about.artifact.mentioned_by.length)
        ? about.artifact.mentioned_by.join(', ') : '—'],
    ])),
    el('div', { class: 'said' }, addressLink(args.address, 'open this thing’s page →'))));
  const said = (about.attributes && about.attributes.values) || {};
  const framed = typeof said.live === 'string'
    ? await liveFrame(about.owner, said.live, said.live_probe) : null;
  if (framed) {
    page.append(panel('live, as its owner is drawing it', `from ${about.owner}`, framed));
    return;
  }
  page.append(panel('content', null, openable
    ? contentOf(args.address, await api.content(args.address, args.refresh))
    : el('div', { class: 'empty' },
      `nothing to open: Vista has no way to ask ${about.owner || 'its owner'} for a `
      + `${about.kind}'s contents.`)));
};

/** LOG -- the raw record, for investigation. Its own page, on purpose: it is
 *  not the live board and must not be mistaken for it. */
pages.log = async (page, args) => {
  page.append(el('h1', {}, 'log'), el('p', { class: 'sub' },
    'the record itself, in the order it was stated. For digging — the live page is where the state is.'));

  const filters = el('div', { class: 'filters' });
  const body = el('tbody');
  const box = panel('events', null, filters,
    el('table', { class: 'log' },
      el('thead', {}, el('tr', {},
        ...['seq', 'source', 'subject', 'kind', 'emitter’s clock', 'fields'].map((h) => el('th', {}, h)))),
      body));
  page.append(box);

  const state = { prefix: args.prefix || '', source: args.source || '', limit: args.limit || 200 };
  const load = async () => {
    const answer = (await api.log({
      prefix: state.prefix, source: state.source, limit: state.limit, after: 0,
    })).body;
    box.querySelector('.panel-h').replaceChildren('events', el('b', {},
      `${answer.events.length} shown of ${answer.count}`));
    body.replaceChildren(...answer.events.slice().reverse().map((e) => el('tr', {},
      el('td', { class: 'seq' }, String(e.seq)),
      el('td', {}, e.source),
      el('td', { class: 'subject' }, addressLink(e.subject)),
      el('td', {}, pill(e.kind)),
      el('td', {}, e.at || '—'),
      el('td', { class: 'fields' }, JSON.stringify(e.fields)),
    )));
  };
  filters.append(
    el('label', {}, 'address starts with'),
    el('input', {
      value: state.prefix, placeholder: 'an address, or the start of one', spellcheck: 'false',
      oninput: (ev) => { state.prefix = ev.target.value; load(); },
    }),
    el('label', {}, 'source'),
    el('input', {
      value: state.source, placeholder: 'who said it', spellcheck: 'false',
      oninput: (ev) => { state.source = ev.target.value; load(); },
    }),
    el('button', { class: 'btn', onclick: load }, 'reload'),
  );
  await load();
  return load;
};

/** THING -- the canonical page for one thing. Every mention anywhere links
 *  here, which is why there is exactly one of it and why it renders the
 *  resolver's shape rather than a shape of its own. */
pages.thing = async (page, args) => {
  const answer = (await api.resolve(args.address)).body;
  trail('thing', args, answer);
  page.append(el('h1', {}, answer.kind || 'unknown'), el('div', { class: 'identity' }, answer.identity));

  if (!answer.known) {
    page.append(el('div', { class: 'unreachable' },
      `Vista has never been told about this.\n${answer.why || ''}`));
    return;
  }

  const left = el('div', {});
  const right = el('div', {});
  page.append(el('div', { class: 'thing' }, left, right));

  const facts = [
    ['status', answer.status], ['owner', answer.owner], ['said by', answer.source],
    ['emitter’s clock', answer.at],
  ];
  if (answer.elapsed !== undefined) facts.push([`elapsed by ${answer.elapsed_by}’s clock`, `${answer.elapsed}s`]);
  if (answer.reports !== undefined) facts.push(['statements', answer.reports]);
  if (answer.calls) facts.push(['calls', answer.calls]);
  right.append(panel('what is known', null, el('div', { class: 'panel-b' }, kv(facts))));

  // What a thing IS, when its owner wrote that down. A tool's description is
  // the algorithm's own explanation of itself -- the author's first question
  // about these pages -- and `description` and `parameters` are generic field
  // names, not a tool Vista has learned about.
  const said = answer.attributes && answer.attributes.values;
  if (said && typeof said.description === 'string') {
    left.append(panel('how it works, in its own words', `said by ${answer.attributes.said_by}`,
      el('div', { class: 'doc' }, said.description)));
  }
  if (said && Array.isArray(said.parameters) && said.parameters.length) {
    left.append(panel('what it takes', String(said.parameters.length),
      dataTable(['name', 'type', 'required', 'what it is'],
        said.parameters.map((f) => [f.name, f.type,
          f.required ? 'required' : 'optional', f.description ?? null]))));
  }
  if (said) {
    // The rest, raw. Rendered above or not, nothing the owner said is hidden.
    const rest = Object.fromEntries(
      Object.entries(said).filter(([k]) => k !== 'description' && k !== 'parameters'));
    if (Object.keys(rest).length) {
      right.append(panel('in its own words', null,
        el('div', { class: 'panel-b' }, el('pre', { class: 'json' }, JSON.stringify(rest, null, 2))),
        el('div', { class: 'said' }, `said by ${answer.attributes.said_by}`)));
    }
  }

  left.append(panel('connected to', String(answer.relations.length),
    answer.relations.length
      ? el('div', { class: 'rows' }, answer.relations.map((r) => el('div', { class: 'row' },
        el('span', { class: 'edge' }, r.edge),
        el('span', { class: 'dir' }, r.direction === 'out' ? '→' : '←'),
        kindTag(r.kind),
        addressLink(r.address))))
      : el('div', { class: 'empty' }, 'nobody has stated a connection to this'),
    el('div', { class: 'hint' },
      'every row above is an address the resolver returned — the page decided none of them')));

  // A run states no relation to its own calls -- the record's vocabulary has
  // five edges and none of them is "ran" -- so a run page read "connected to 0"
  // while sixteen calls carried its name. This is a NAME match and is labelled
  // as one; it is the search read, not a claim that anything is connected.
  const inside = ((await api.search(answer.identity, 200)).body.found || [])
    .filter((f) => f.address !== answer.identity);
  if (inside.length) {
    left.append(panel('addresses that contain this one', String(inside.length),
      rowsOf(inside.map((f) => ({ address: f.address, kind: f.kind })), ''),
      el('div', { class: 'hint' },
        'a name match, not a stated connection — the graph above is what was actually stated')));
  }

  left.append(panel('in the graph', null,
    el('div', { class: 'panel-b' },
      el('a', { class: 'btn', href: `#/lineage?root=${encodeURIComponent(answer.identity)}&depth=2` },
        'open the graph around this'))));

  // Live if the owner is drawing it, the still copy otherwise. One or the
  // other, never both.
  const framed = said && typeof said.live === 'string'
    ? await liveFrame(answer.owner, said.live, said.live_probe) : null;
  if (framed) {
    left.append(panel('live, as its owner is drawing it', `from ${answer.owner}`, framed));
  } else if (answer.artifact && answer.artifact.openable) {
    left.append(panel('content', `owned by ${answer.artifact.owner}`,
      contentOf(answer.identity, await api.content(answer.identity))));
  } else if (answer.artifact) {
    // Having an owner is not being openable. Saying so once is the truth; a
    // "not reachable" panel on every such page is noise that reads as breakage.
    left.append(panel('content', `owned by ${answer.artifact.owner}`,
      el('div', { class: 'empty' },
        `${answer.artifact.owner} owns this, and Vista has no way to ask it for a `
        + `${answer.artifact.kind}'s contents — so there is nothing to open here.`)));
  }

  left.append(panel('every statement about this', null,
    el('div', { class: 'panel-b' },
      el('a', { class: 'btn', href: `#/log?prefix=${encodeURIComponent(answer.identity)}` },
        'open it in the log'))));
};

/** SEARCH -- not a page of its own so much as the find box's answer, rendered
 *  with the same row component as everything else. */
pages.search = async (page, args) => {
  const found = (await api.search(args.q || '')).body.found || [];
  page.append(el('h1', {}, 'search'), el('p', { class: 'sub' }, `addresses containing “${args.q || ''}”`));
  page.append(panel('found', String(found.length),
    rowsOf(found.map((f) => ({ address: f.address, kind: f.kind, note: `owned by ${f.owner}` })),
      'no address contains that')));
};

// ------------------------------------------------------------------ shell

let refreshCurrentPage = null;

function parse(hash) {
  const [path, query] = hash.replace(/^#\/?/, '').split('?');
  const bits = path.split('/');
  const name = bits.shift() || 'live';
  const args = Object.fromEntries(new URLSearchParams(query || ''));
  // An address carries slashes, so whatever follows the page name IS the
  // address, whole. The wrapper never takes one apart.
  if (bits.length) args.address = bits.join('/');
  if (args.address && !args.root) args.root = args.root || null;
  return { name, args };
}

/** Where you are. The four pages are in the nav; a thing's page is not, and a
 *  reader who arrived by clicking a relation had nothing on screen saying what
 *  kind of page they had landed on or how to leave it. The trail is built from
 *  the route alone, so every page gets one without asking. */
function trail(name, args, about) {
  const crumbs = document.getElementById('crumbs');
  const bits = [el('a', { href: '#/live' }, 'live')];
  const say = (text) => { bits.push(el('span', { class: 'sep' }, '/'), text); };

  if (name === 'thing') {
    say(el('a', { href: `#/live` }, about && about.kind ? about.kind : 'thing'));
    say(el('span', { class: 'here' }, args.address || ''));
  } else if (name === 'view') {
    say(el('a', { href: '#/view' }, 'view'));
    if (args.address) say(el('span', { class: 'here' }, args.address));
  } else if (name === 'lineage') {
    say(el('a', { href: '#/lineage' }, 'lineage'));
    if (args.root) say(el('span', { class: 'here' }, args.root));
  } else if (name === 'search') {
    say(el('span', { class: 'here' }, `search “${args.q || ''}”`));
  } else if (name !== 'live') {
    say(el('span', { class: 'here' }, name));
  }

  crumbs.replaceChildren(
    el('a', { class: 'back', href: '#', onclick: (ev) => { ev.preventDefault(); history.back(); } }, '← back'),
    ...bits,
  );
  document.title = `${args.address || args.root || name} · vista`;
}

async function render() {
  const { name, args } = parse(location.hash);
  const page = document.getElementById('page');
  page.replaceChildren();
  trail(name, args, null);
  for (const link of document.querySelectorAll('nav a')) {
    link.classList.toggle('on', link.dataset.page === name);
  }
  const draw = pages[name] || pages.live;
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
    // A live page re-reads itself rather than guessing at the change: the fold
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
    location.hash = `#/search?q=${encodeURIComponent(ev.target.value.trim())}`;
  }
});

window.addEventListener('hashchange', render);
if (!location.hash) location.hash = '#/live';
render();
watch();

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
  // `kind` is asked for rather than filtered here: a page that pulls nine
  // hundred addresses to keep four of them works on one project and falls over
  // on a real book -- and the limit truncates the very kind it wanted.
  search: (q, limit = 200, kind = null) => get(
    `/api/search?q=${encodeURIComponent(q)}&limit=${limit}`
    + (kind ? `&kind=${encodeURIComponent(kind)}` : ''),
  ),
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
function statusMark(status, progress) {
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
async function liveFrame(owner, url, probe, size) {
  // A chart and a PAGE are not the same shape. A chart is drawn to a stated
  // aspect and letterboxes in anything taller; a page with controls down one
  // side needs room or it scrolls inside a box, which is the worst of both.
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
    class: `liveframe ${size === 'tall' ? 'tall' : ''}`, src: url, loading: 'lazy',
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
      el('a', { class: 'btn', href: `#/thing/${address}?refresh=1` }, 're-read'),
    ),
  );
}

// ------------------------------------------------------------------ pages
//
// Four pages, one per tool, each shaped by that tool's own job -- after two
// structures the author rejected. The second taught the rule: a generic chain
// over every address is nobody's page, because "which tool is running" and
// "what is Apple's PE" are not two positions on one rail.
//
//   #/agent       the agent: the run, the call in flight, the order it went in
//   #/mcp         the servers: what each offers, and everything it has said
//   #/financials  Qanat: project, companies, filings, metrics
//   #/research    Lemma, with Vela drawing
//
// Two naming rules, both his, both broken by the version before this one:
// a thing is named by its ADDRESS, and a tab is a NOUN, never a phrase.

const pages = {};

/** The one place a tool's name may appear.
 *
 *  The rule was absolute while every page was generic: a page that names a
 *  tool must be edited when a fourth source arrives. Four pages owned by three
 *  tools makes it a different rule, not a dead one -- `financials` IS Qanat's
 *  page and cannot pretend otherwise. So the names live here, once, and a test
 *  asserts they appear nowhere else in the code. Everything shared -- the
 *  components, the shell, status and log -- still knows no tool at all. */
const PAGE_OWNER = {
  financials: 'qanat',
  research: 'lemma',
};

/** What one call said, in one line. The page reads the emitter's own words and
 *  composes nothing: an input nobody stated is absent, not empty. */
function callLine(event) {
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

/** STATUS -- the front door. Servers, their tools, and the call happening now.
 *
 *  A call event states `server` and `tool` as FIELDS, so a row is matched on
 *  the owner's own words. Nothing here takes an address apart to find out
 *  which tool a call belongs to. */

/** AGENT -- what the agent is doing, in the order it did it.
 *
 *  His division: **this page is the agent, the next one is the servers.** A
 *  reader comes here to see what is happening now and leaves for `mcp` only
 *  when something is stuck. The old status page failed that test by being
 *  organised BY SERVER -- a tool inventory with a few calls hidden inside it,
 *  which answers "what can be called" and not "what is being called". The
 *  inventory moved to `mcp`; what is left is the run, the call in flight, and
 *  the sequence. */
pages.agent = async (page, args) => {
  const runs = (await api.search('', 60, 'run')).body.found || [];
  const calls = (await api.log({ prefix: 'vista:call/', limit: 400, after: 0 })).body.events || [];

  page.append(el('h1', {}, 'agent'));
  page.append(el('p', { class: 'sub' },
    'the run, the call in flight, and every call before it in order'));

  if (!runs.length && !calls.length) {
    page.append(el('div', { class: 'empty' }, 'no agent has reported a call yet'));
    return null;
  }

  // ONE ROW PER CALL, not per statement. A call reports twice -- running, then
  // finished -- and showing both made the list read as a stutter with numbers
  // out of order. The latest statement about a call IS the call's state, and
  // `order` is the agent's own count, so the sequence is the agent's.
  const latest = new Map();
  for (const event of calls) latest.set(event.subject, event);
  const inOrder = [...latest.values()].sort(
    (a, b) => ((b.fields || {}).order ?? 0) - ((a.fields || {}).order ?? 0));

  // THE RUN. Vista's own grouping, and the event says who named it, so a
  // reader is never left wondering whether the name is the agent's or ours.
  // Only what was actually said: a field nobody filled is left out rather than
  // printed as a dash, and a count nobody kept is not printed as zero.
  for (const run of runs) {
    const about = (await api.resolve(run.address)).body;
    const said = (about.attributes && about.attributes.values) || {};
    page.append(panel(about.identity, about.title || null,
      el('div', { class: 'panel-b' }, kv([
        ['calls', inOrder.length],
        ['statements', about.reports || null],
        ...Object.entries(said).filter(([k]) => k !== 'title'),
      ].filter(([, v]) => v !== null && v !== undefined && v !== '')))));
  }

  // WHAT IS HAPPENING NOW. The newest statement, large, because that is the
  // question the page is named after. Vista does not decide it is running: the
  // emitter's own status is on it.
  const newest = inOrder[0];
  if (newest) {
    const f = newest.fields || {};
    const line = callLine(newest);
    page.append(panel('now', f.at || null,
      el('div', { class: 'now' },
        statusMark(line.status, line.progress),
        el('div', { class: 'now-what' },
          addressLink(newest.subject, f.title || null),
          line.said ? el('div', { class: 'now-said' }, line.said) : null),
        ...(line.ref ? [addressLink(line.ref)] : []))));
  }

  // THE ORDER IT WENT IN. Newest first, because a reader arrives asking what
  // just happened; `order` is the agent's own count, never the page's.
  const seen = new Set();
  const made = [];
  const rows = [];
  for (const event of inOrder) {
    const f = event.fields || {};
    const line = callLine(event);
    for (const one of (f.made || []).concat(f.ref ? [f.ref] : [])) {
      if (!seen.has(one)) { seen.add(one); made.push(one); }
    }
    rows.push(el('div', { class: 'row callrow' },
      el('span', { class: 'live-seq' }, f.order !== undefined ? `#${f.order}` : ''),
      statusMark(line.status, line.progress),
      addressLink(event.subject, null),
      el('span', { class: 'meta' }, f.at || ''),
      el('span', { class: 'live-said' }, line.said || '')));
  }
  page.append(panel('calls', String(rows.length), el('div', { class: 'rows' }, ...rows)));

  // WHAT IT MADE. The addresses the calls themselves named, so a reader can
  // leave the agent's story for the thing it produced in one click.
  if (made.length) {
    page.append(panel('made', String(made.length),
      el('div', { class: 'rows' }, made.map((one) =>
        el('div', { class: 'row' }, addressLink(one, null))))));
  }

  page.append(el('div', { class: 'hint' },
    'stuck on one of these? the servers, their tools and the whole history are in ',
    el('a', { class: 'btn', href: '#/mcp' }, 'mcp')));
  return null;
};

/** MCP -- the servers themselves: what each offers, and everything it has said.
 *
 *  Where a reader goes when the agent page shows something stuck. It holds the
 *  two things that answer "why did that not work": the tool's own definition
 *  (so you can see what it expected) and the server's whole history (so you can
 *  see what it actually said). Both used to be split across two pages. */
pages.mcp = async (page, args) => {
  const state = {
    source: args.source || '', prefix: args.prefix || '',
    server: args.server || '', tool: args.tool || '', limit: 400,
  };

  page.append(el('h1', {}, 'mcp'));
  page.append(el('p', { class: 'sub' },
    'every connected server, the tools it offers, and everything it has said'));

  const sideways = el('div', { class: 'clusters' });
  const stream = el('div', {});
  page.append(el('div', { class: 'logpage' }, sideways, stream));

  // The inventory: servers, and the tools each one declared. A tool nobody
  // called is an idle row, never an absence.
  const found = (await api.search('vista:', 600)).body.found || [];
  const resolved = await Promise.all(
    found.filter((f) => f.kind === 'server' || f.kind === 'tool')
      .map(async (f) => (await api.resolve(f.address)).body));

  const servers = new Map();
  for (const r of resolved) {
    const said = (r.attributes && r.attributes.values) || {};
    if (r.kind === 'server') {
      const name = said.server || r.identity;
      servers.set(name, { ...(servers.get(name) || { tools: [] }),
                          address: r.identity, status: r.status, said });
    } else if (said.server) {
      const at = servers.get(said.server) || { tools: [] };
      at.tools = (at.tools || []).concat([{ ...r, said }]);
      servers.set(said.server, at);
    }
  }

  const whole = (await api.log({ limit: 2000, after: 0 })).body;
  const perSource = new Map();
  for (const event of whole.events || []) {
    perSource.set(event.source, (perSource.get(event.source) || 0) + 1);
  }

  sideways.replaceChildren(el('div', { class: 'panel-h' }, 'servers'),
    ...[...perSource.entries()].sort((a, b) => b[1] - a[1]).map(([source, n]) =>
      el('a', {
        class: `cluster ${state.source === source ? 'on' : ''}`,
        href: `#/mcp?source=${encodeURIComponent(source)}`,
      },
        el('span', { class: 'cluster-name' }, source),
        el('span', { class: 'cluster-n' }, String(n)))),
    el('a', { class: `cluster ${state.source ? '' : 'on'}`, href: '#/mcp' },
      el('span', { class: 'cluster-name' }, 'all'),
      el('span', { class: 'cluster-n' }, String(whole.count))));

  for (const [name, server] of servers) {
    if (state.source && state.source !== name) continue;
    const rows = el('div', { class: 'rows' });
    for (const tool of (server.tools || []).sort((a, b) => a.identity.localeCompare(b.identity))) {
      rows.append(toolRow(tool, []));
    }
    const called = (server.tools || []).filter((t) => t.calls).length;
    stream.append(panel(server.address || name,
      `${called} of ${(server.tools || []).length} tools called`,
      (server.tools || []).length ? rows : el('div', { class: 'empty' }, 'no tool declared')));
  }

  const rows = el('div', {});
  const narrowed = state.tool ? `${state.server}/${state.tool}`
    : (state.source ? `${state.source} · history` : 'history');
  const box = panel(narrowed, null,
    el('div', { class: 'filters' },
      el('label', {}, 'address'),
      el('input', {
        value: state.prefix, placeholder: 'an address, or the start of one',
        spellcheck: 'false',
        oninput: (ev) => { state.prefix = ev.target.value; load(); },
      }),
      el('button', { class: 'btn', onclick: () => load() }, 'reload')),
    rows);
  stream.append(box);

  const load = async () => {
    const answer = (await api.log({ ...state, after: 0 })).body;
    box.querySelector('.panel-h').replaceChildren(narrowed,
      el('b', {}, `${answer.events.length} of ${answer.count}`));
    rows.replaceChildren(answer.events.length
      ? logTable(answer.events)
      : el('div', { class: 'empty' }, 'nothing matches'));
  };
  await load();
  return load;
};

/** THE tool row. Named by its address, per his rule; the sentence its owner
 *  wrote is a description beside it, not the name. */
function toolRow(tool, lines) {
  const said = tool.said || {};
  const body = el('div', { class: 'tool-open' });
  let open = false;

  const head = el('div', { class: 'row tool-row' },
    el('span', { class: 'addr mono' }, tool.identity),
    el('span', { class: 'meta' }, tool.calls ? `${tool.calls} calls` : ''),
    el('span', { class: 'meta' }, tool.at || ''),
    statusMark(tool.status, tool.progress));

  const live = el('div', { class: 'tool-live' });
  for (const line of lines) live.append(liveLine(line));

  const box = el('div', { class: 'tool' }, head, live, body);
  head.addEventListener('click', () => {
    open = !open;
    body.replaceChildren();
    if (!open) return;
    if (said.description) body.append(el('div', { class: 'doc' }, said.description));
    if (Array.isArray(said.parameters) && said.parameters.length) {
      body.append(dataTable(['name', 'type', 'required', 'what it is'],
        said.parameters.map((f) => [f.name, f.type,
          f.required ? 'required' : 'optional', f.description ?? null])));
    }
    if (!said.description && !said.parameters) {
      body.append(el('div', { class: 'empty' }, 'its server stated no definition'));
    }
    body.append(el('div', { class: 'hint' },
      el('a', { class: 'btn', href: `#/mcp?prefix=${encodeURIComponent(tool.identity)}` },
        'log'),
      ' ',
      el('a', { class: 'btn', href: callsOf(said) }, 'calls')));
  });
  box.dataset.tool = `${said.server}/${said.tool}`;
  return box;
}

/** One tool's calls, asked for by the emitter's own two fields.
 *
 *  The calls of one tool share NO address prefix with each other -- they are
 *  `vista:call/<run>/<server>/<tool>/<n>`, so every run breaks the prefix --
 *  and assembling an address out of two field values to fake one is exactly
 *  what a page may not do. So the read takes the fields instead, and the
 *  button that used to land on "all 438 statements" lands on this tool. */
const callsOf = (said) => `#/mcp?server=${encodeURIComponent(said.server || '')}`
  + `&tool=${encodeURIComponent(said.tool || '')}`;

const liveLine = (line) => el('div', { class: `live-line ${line.status}`,
                                        'data-seq': String(line.seq) },
  el('span', { class: 'live-seq' }, String(line.seq)),
  statusMark(line.status, line.progress),
  el('span', { class: 'live-said' }, line.said || ''),
  line.ref ? addressLink(line.ref) : null);

/** Where the shell puts a call that just arrived. Null when the status page is
 *  not the one on screen. */
let liveRows = null;

function lightTheRow(event) {
  if (!liveRows) return;
  const f = event.fields || {};
  if (!f.server || !f.tool) return;
  // A DECLARATION is not a call. Both carry a server and a tool, so the live
  // tail was showing "declared · description=..." under every idle tool --
  // which buried the two lines that were actually calls. `order` is the one
  // field only a call has, and asking for a field is not parsing an address.
  if (f.order === undefined || f.order === null) return;
  const box = liveRows.get(`${f.server}/${f.tool}`);
  if (!box) return;
  // The page prefills the last few calls from the record AND the live stream
  // replays from the beginning, so the same call arrived twice and every line
  // was printed twice. `seq` is the record's own number for a statement: the
  // same seq is the same statement, not a second one.
  const live = box.querySelector('.tool-live');
  if (live.querySelector(`[data-seq="${event.seq}"]`)) return;
  box.classList.remove('called');
  void box.offsetWidth;                       // restart the flash, do not queue it
  box.classList.add('called');
  live.append(liveLine(callLine(event)));
  while (live.children.length > 4) live.firstChild.remove();
}


/** The one event table, used by the mcp page and by any face showing raw
 *  statements. One renderer per purpose: a second log table would drift. */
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


function graphSvg(graph, root) {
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



/** PIPELINE -- the whole chain, one lane per stage, in the order the work
 *  runs. The entry page: not "every tool and log", but what has been read,
 *  computed, analysed and drawn. */
/** THING -- any address, when a reader clicked one from a page that does not
 *  own it. A call, a run, a chart: the four pages are shaped around four jobs,
 *  and a subject nobody's page curates still has to open.
 *
 *  Answer first: the thing itself, live if its owner is drawing it, then what
 *  it is connected to, then what was stated about it. It is deliberately plain
 *  -- this page exists so that EVERY address is clickable, which is the
 *  navigation promise the whole addressing scheme was built for. */
pages.thing = async (page, args) => {
  const address = args.address;
  if (!address) { location.replace('#/agent'); return null; }
  const about = (await api.resolve(address)).body;
  const said = (about.attributes && about.attributes.values) || {};

  page.append(el('h1', {}, about.kind || 'unknown'));
  page.append(el('div', { class: 'identity' }, about.identity));
  if (about.title) page.append(el('div', { class: 'sub' }, about.title));

  if (!about.known) {
    page.append(el('div', { class: 'unreachable' },
      `Vista has never been told about this.\n${about.why || ''}`));
    return null;
  }

  const framed = typeof said.live === 'string'
    ? await liveFrame(about.owner, said.live, said.live_probe) : null;
  if (framed) {
    page.append(panel('live, as its owner is drawing it', `from ${about.owner}`, framed));
  } else if (about.artifact && about.artifact.openable) {
    page.append(panel('content', `owned by ${about.artifact.owner}`,
      contentOf(address, await api.content(address))));
  } else if (about.artifact) {
    page.append(panel('content', `owned by ${about.artifact.owner}`,
      el('div', { class: 'empty' },
        `${about.artifact.owner} owns this, and Vista has no way to ask it for a `
        + `${about.artifact.kind}'s contents.`)));
  }

  if (about.relations.length) {
    page.append(panel('connected to', String(about.relations.length),
      el('div', { class: 'rows' }, about.relations.map((r) => el('div', { class: 'row' },
        el('span', { class: 'edge' }, r.via ? `${r.edge} · via ${r.via}` : r.edge),
        kindTag(r.kind),
        addressLink(r.address, r.title))))));
  }

  const drawn = await lineagePanel(address, 2);
  if (drawn) page.append(drawn);

  const facts = Object.entries(said).filter(([k]) => !['title', 'live', 'live_probe'].includes(k));
  if (facts.length) {
    page.append(panel('stated', `by ${about.attributes.said_by}`,
      el('div', { class: 'panel-b' },
        kv(facts.map(([k, v]) => [k, typeof v === 'object' ? JSON.stringify(v) : v])))));
  }

  page.append(el('div', { class: 'hint' },
    el('a', { class: 'btn', href: `#/mcp?prefix=${encodeURIComponent(address)}` },
      'every statement about this')));
  return null;
};

/** The lineage of one thing, drawn where it was asked for rather than on a page
 *  of its own. A graph tab was a page nobody visited; a panel under the metric
 *  you are reading is the same picture where the question is.
 *
 *  **Refusing to draw is not an answer.** Past about a dozen nodes an isometric
 *  tangle lies about which line goes where -- but "too many to draw" left a
 *  reader with nothing, which is worse than an ugly picture. So the panel
 *  always answers: the drawing while it is legible, the same graph as a walk
 *  of hops when it is not, and a depth control either way, because how far out
 *  to look is the reader's question and not Vista's.
 */
async function lineagePanel(address, depth = 2) {
  const box = el('div', {});
  const draw = async (at) => {
    const around = (await api.graph(address, at)).body;
    const nodes = (around.nodes || []).length;
    const edges = around.edges || [];

    const control = el('div', { class: 'hops' },
      el('span', { class: 'meta' }, 'how far out'),
      ...[1, 2, 3, 4].map((n) => el('a', {
        class: `hop ${n === at ? 'on' : ''}`, href: '#',
        onclick: (ev) => { ev.preventDefault(); draw(n); },
      }, String(n))),
      around.truncated ? el('span', { class: 'meta' }, 'there is more beyond this') : null);

    // Which hop each thing sits on, walked from the root over stated edges
    // only. This is layout, not a claim: every row is still an edge a source
    // stated, and the walk decides where it is drawn, not whether it is true.
    const hopOf = new Map([[address, 0]]);
    const edgeTo = new Map();
    for (let step = 0; step < at; step += 1) {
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
    for (const node of around.nodes || []) {
      const hop = hopOf.get(node.address);
      if (hop === undefined || hop === 0) continue;
      byHop.set(hop, (byHop.get(hop) || []).concat([node]));
    }

    const walk = el('div', {}, ...[...byHop.keys()].sort((a, b) => a - b).map((hop) =>
      el('div', { class: 'hopgroup' },
        el('div', { class: 'hophead' }, hop === 1 ? 'one hop away' : `${hop} hops away`),
        el('div', { class: 'rows' }, byHop.get(hop).map((n) => el('div', { class: 'row' },
          el('span', { class: 'edge' }, edgeTo.get(n.address) || ''),
          kindTag(n.kind),
          addressLink(n.address, (n.fields && n.fields.title) || null)))))));

    box.replaceChildren(panel('lineage', `${nodes} things · ${edges.length} edges`,
      control,
      nodes <= 14 ? graphSvg(around, address) : null,
      nodes <= 14
        ? null
        : el('div', { class: 'hint' },
          `${nodes} things within ${at} hops — a drawing of that many crossings `
          + 'says less than the walk below, so here is the walk.'),
      walk));
  };
  await draw(depth);
  return box;
}

pages.financials = async (page, args) => {
  if (!args.address) return financialsRoot(page);

  const about = (await api.resolve(args.address)).body;
  const said = (about.attributes && about.attributes.values) || {};
  page.append(el('h1', {}, about.kind));
  page.append(el('div', { class: 'identity' }, about.identity));
  if (about.title) page.append(el('div', { class: 'sub' }, about.title));

  const out = (edge) => about.relations.filter((r) => r.direction === 'out' && r.edge === edge);
  const into = (edge) => about.relations.filter((r) => r.direction === 'in' && r.edge === edge);

  // What this thing holds, one level down. Each row is an address the record
  // handed back, so clicking stays inside financials.
  const below = out('produces').concat(out('feeds').filter((r) => r.kind === 'table'));
  if (below.length) {
    page.append(panel('holds', String(below.length),
      el('div', { class: 'rows' }, below.map((r) => el('div', { class: 'row' },
        kindTag(r.kind),
        el('a', { class: 'addr mono', href: `#/financials/${r.address}` },
          r.title || r.address))))));
  }

  // The thing itself: a section's text, a table's rows, a chart's drawing.
  if (about.artifact && about.artifact.openable) {
    page.append(panel('content', `owned by ${about.artifact.owner}`,
      contentOf(about.identity, await api.content(about.identity))));
  }

  // How it was made. Stored relations only -- a definition that produced this
  // table, the tables that feed it, and the calls that touched it.
  // `used` is how a metric names the algorithm behind it: the transform that
  // writes it imports that algorithm, and the source read it out of the
  // script. Both directions come from the one stated edge.
  const made = into('produces').concat(into('feeds'), into('produced'), into('read'))
    .concat(out('used'));

  // `used` arrives already followed: the resolver walks the one hop from the
  // definition that made this and marks it `via`. The page does NOT read twice
  // to answer "which algorithm made this number" -- one page doing that is one
  // page; every page doing it is an architecture.
  if (made.length) {
    page.append(panel('made by', String(made.length),
      el('div', { class: 'rows' }, made.map((r) => el('div', { class: 'row' },
        el('span', { class: 'edge' }, r.via ? `${r.edge} · via ${r.via}` : r.edge),
        kindTag(r.kind),
        el('a', { class: 'addr mono', href: `#/financials/${r.address}` },
          r.title || r.address))))));
  }

  // The lineage, where the question is. A graph TAB was a page nobody visited;
  // the same picture under the metric you are reading is the answer in place.
  const drawn = await lineagePanel(about.identity, 2);
  if (drawn) page.append(drawn);

  const facts = Object.entries(said)
    .filter(([k]) => !['title', 'sections', 'parameters', 'description', 'live', 'live_probe', 'handle'].includes(k));
  if (facts.length) {
    page.append(panel('stated', `by ${about.attributes.said_by}`,
      el('div', { class: 'panel-b' },
        kv(facts.map(([k, v]) => [k, typeof v === 'object' ? JSON.stringify(v) : v])))));
  }

  page.append(el('div', { class: 'hint' },
    el('a', { class: 'btn', href: `#/mcp?prefix=${encodeURIComponent(about.identity)}` }, 'log')));
};

/** The top of the walk: the projects, their companies, and their metrics. */
async function financialsRoot(page) {
  // One read per level, each asking for its own kind, so a book with ten
  // thousand filings still answers the top of the walk in four small reads.
  const mine = `${PAGE_OWNER.financials}:`;
  const [projects, companies, tables, filings] = await Promise.all(
    ['project', 'company', 'table', 'filing'].map(async (kind) =>
      (await api.search(mine, 300, kind)).body.found || []),
  );
  const of = (kind) => ({ project: projects, company: companies,
                          table: tables, filing: filings }[kind] || []);

  page.append(el('h1', {}, 'financials'));
  page.append(el('p', { class: 'sub' },
    `project, companies, filings, metrics — everything ${PAGE_OWNER.financials} holds, `
    + 'walked by clicking'));

  // A title that is just the end of the address is not a second column: a row
  // reading `qanat:table/check/metrics.pe   metrics.pe` makes a reader compare
  // two strings to learn nothing.
  const adds = (f) => Boolean(f.title) && !f.address.endsWith(f.title);
  const rows = (list) => el('div', { class: 'rows' }, list.map((f) => el('div', { class: 'row' },
    kindTag(f.kind),
    el('a', { class: 'addr mono', href: `#/financials/${f.address}` }, f.address),
    adds(f) ? el('span', { class: 'meta' }, f.title) : null)));

  // Project, companies, metrics. **Filings are not here**: they belong to the
  // company that filed them, and twenty-two of them flat at the top turned the
  // first screen into a list of accession numbers -- the level below, shown at
  // the level above. The count says they exist; a company opens them.
  for (const [kind, note] of [
    ['project', 'the pipeline that produced everything below'],
    ['company', `who filed — ${filings.length} filings between them`],
    ['table', 'what the pipeline computed'],
  ]) {
    const list = of(kind);
    if (!list.length) continue;
    page.append(panel(kind, String(list.length),
      el('div', { class: 'hint' }, note), rows(list)));
  }
}

/** RESEARCH -- Lemma's page, with Vela drawing.
 *
 *  Ruled 2026-12-30: **Vista executes nothing.** A UI that can run things puts
 *  its own actions into the record it exists to report, which kills the one
 *  claim the product makes. So this page shows what Lemma HAS done -- its
 *  algorithms, the runs already performed, and the metrics they produced --
 *  and the interactive part belongs to Lemma's own page, framed here the way
 *  Vela's live chart already is. */
pages.research = async (page, args) => {
  const [allTools, results, charts] = await Promise.all([
    (async () => (await api.search('', 300, 'tool')).body.found || [])(),
    (async () => (await api.search('', 300, 'result')).body.found || [])(),
    (async () => (await api.search('', 300, 'chart')).body.found || [])(),
  ]);
  const tools = allTools.filter((f) => f.address.includes(`/${PAGE_OWNER.research}/`));

  if (!args.address) {
    page.append(el('h1', {}, 'research'));
    page.append(el('p', { class: 'sub' },
      'the algorithms, what they were run on, and what came out'));
    page.append(panel('algorithm', String(tools.length),
      el('div', { class: 'rows' }, tools.map((f) => el('div', { class: 'row' },
        el('a', { class: 'addr mono', href: `#/research/${f.address}` }, f.address),
        f.title ? el('span', { class: 'meta' }, f.title.split(' · ').slice(1).join(' · ')) : null)))));
    if (results.length) {
      page.append(panel('result', String(results.length),
        el('div', { class: 'rows' }, results.map((f) => el('div', { class: 'row' },
          el('a', { class: 'addr mono', href: `#/research/${f.address}` }, f.address),
          f.title ? el('span', { class: 'meta' }, f.title) : null)))));
    }
    // **The drawing belongs here.** A chart is how an analysis is read, and
    // leaving it off this page is what made the simulation unfindable -- it
    // existed, addressed and live, with nothing pointing at it.
    if (charts.length) {
      page.append(panel('chart', String(charts.length),
        el('div', { class: 'rows' }, charts.map((f) => el('div', { class: 'row' },
          el('a', { class: 'addr mono', href: `#/research/${f.address}` }, f.address),
          f.title ? el('span', { class: 'meta' }, f.title) : null)))));
    }
    return;
  }

  const about = (await api.resolve(args.address)).body;
  const said = (about.attributes && about.attributes.values) || {};
  page.append(el('h1', {}, about.kind), el('div', { class: 'identity' }, about.identity));

  // **The simulator, first.** An algorithm's page should open on the algorithm
  // working, not on a paragraph about it. Vista runs nothing: the frame is the
  // owner's own page, probed before it is shown, so a Lemma that is not
  // serving says so instead of leaving a dead rectangle.
  const serves = said.server || about.owner;
  const live = typeof said.live === 'string'
    ? await liveFrame(serves, said.live, said.live_probe, 'tall') : null;
  if (live) {
    page.append(panel('run it yourself', `served by ${serves}`, live,
      el('div', { class: 'hint' },
        'the knobs are ', el('a', { class: 'addr', href: said.live, target: '_blank' },
          `${serves}’s own page`),
        ' — Vista is framing it, not running it')));
  }

  if (said.description) {
    page.append(panel('definition', `stated by ${about.attributes.said_by}`,
      el('div', { class: 'doc' }, said.description)));
  }
  if (Array.isArray(said.parameters) && said.parameters.length) {
    page.append(panel('parameters', String(said.parameters.length),
      dataTable(['name', 'type', 'required', 'stated'],
        said.parameters.map((f) => [f.name, f.type,
          f.required ? 'required' : 'optional', f.description ?? null]))));
  }

  // Everything this algorithm has been run on, and what each run produced.
  const calls = (await api.log({ prefix: 'vista:call/', limit: 400, after: 0 })).body.events || [];
  const mine = calls.filter((e) => (e.fields || {}).tool === said.tool
                                && (e.fields || {}).server === said.server);
  if (mine.length) {
    page.append(panel('runs', String(mine.length), logTable(mine)));
  }

  // Which metrics were made with this algorithm. The other end of the edge a
  // transform stated when it imported it.
  const usedBy = about.relations.filter((r) => r.edge === 'used' && r.direction === 'in');
  if (usedBy.length) {
    page.append(panel('used by', String(usedBy.length),
      el('div', { class: 'rows' }, usedBy.map((r) => el('div', { class: 'row' },
        kindTag(r.kind),
        el('a', { class: 'addr mono', href: `#/financials/${r.address}` },
          r.title || r.address))))));
  }

  // What came out, including any chart Vela drew from it.
  const produced = about.relations.filter((r) => ['produced', 'read'].includes(r.edge));
  if (produced.length) {
    page.append(panel('touched', String(produced.length),
      el('div', { class: 'rows' }, produced.map((r) => el('div', { class: 'row' },
        el('span', { class: 'edge' }, r.edge),
        kindTag(r.kind),
        el('a', { class: 'addr mono', href: `#/research/${r.address}` },
          r.title || r.address))))));
  }

  // Live first, and live does NOT depend on Vista being able to fetch the
  // file: the reader's own browser frames what the owner is serving. A chart
  // that Vista cannot open is still a chart Vela is drawing. `live` was
  // already framed above when this thing is runnable -- framing it twice would
  // ask the reader which of two identical panels is the real one.
  const framed = live ? null
    : (typeof said.live === 'string'
      ? await liveFrame(serves, said.live, said.live_probe) : null);
  if (framed) {
    page.append(panel('live, as its owner is drawing it', `from ${serves}`, framed));
  } else if (!live && about.artifact && about.artifact.openable) {
    page.append(panel('content', `owned by ${about.artifact.owner}`,
      contentOf(about.identity, await api.content(about.identity))));
  }

  page.append(el('div', { class: 'hint' },
    `running an algorithm from here is ${PAGE_OWNER.research}’s own page, not Vista’s `
    + '— Vista reports, it does not execute. ',
    el('a', { class: 'btn', href: `#/mcp?prefix=${encodeURIComponent(about.identity)}` }, 'log')));
};

// ------------------------------------------------------------------ shell

let refreshCurrentPage = null;

/** The route, and the one thing it must never do: take an address apart.
 *  `#/thing/<address>` and `#/financials/<address>` -- the address carries
 *  slashes, so everything after the page name is the address, whole. */
function parse(hash) {
  const [path, query] = hash.replace(/^#\/?/, '').split('?');
  const bits = path.split('/').filter((b) => b !== '');
  const name = bits.shift() || 'agent';
  const args = Object.fromEntries(new URLSearchParams(query || ''));
  if (bits.length) args.address = bits.join('/');
  return { name, args };
}

/** Old routes keep working, because a link that 404s teaches nobody anything.
 *  Each one maps to the place its subject now lives. */
const MOVED = {
  // `status` and `log` were the right pages under the wrong names: one is the
  // AGENT and one is the SERVERS, and a reader choosing between "status" and
  // "log" cannot tell which holds what they came for.
  status: () => '#/agent',
  log: (a) => `#/mcp${a.source ? `?source=${encodeURIComponent(a.source)}`
    : (a.prefix ? `?prefix=${encodeURIComponent(a.prefix)}` : '')}`,
  live: () => '#/agent',
  events: (a) => `#/mcp${a.prefix ? `?prefix=${encodeURIComponent(a.prefix)}` : ''}`,
  activity: () => '#/agent',
  // The pipeline and step pages are retired: a generic chain over every
  // address was nobody's page (ruled twice). Their links land on the subject
  // itself, which is what they were being used for.
  pipeline: () => '#/agent',
  step: (a) => (a.address ? `#/thing/${a.address}` : '#/agent'),
  lineage: (a) => (a.root ? `#/thing/${a.root}` : '#/agent'),
  view: (a) => (a.address ? `#/thing/${a.address}` : '#/agent'),
};

/** Where you are: the level, the subject, the face. Built from the route
 *  alone, so a page added later gets one without asking. */
function trail(name, args, about) {
  const crumbs = document.getElementById('crumbs');
  // The nav already says which page you are on, in the same words and two
  // centimetres higher. A trail that repeats it ("status / status") reads as a
  // level that is not there -- so the trail appears only when a reader has
  // gone DEEPER than a page, which is exactly when they can get lost.
  const inside = Boolean(args.address);
  if (!inside) {
    crumbs.replaceChildren();
    document.title = `${name} · vista`;
    return;
  }
  const bits = [el('a', { href: `#/${name}` }, name)];
  const say = (node) => { bits.push(el('span', { class: 'sep' }, '/'), node); };
  say(el('span', { class: 'here' }, (about && about.title) || args.address));
  if (args.face) say(el('span', {}, args.face));
  crumbs.replaceChildren(
    el('a', { class: 'back', href: '#', onclick: (ev) => { ev.preventDefault(); history.back(); } }, '← back'),
    ...bits);
  document.title = `${(about && about.title) || args.address || name} · vista`;
}

/** Which drawing is the current one. A page awaits reads, so two renders can
 *  be in flight at once (a click during a slow read); without this the slower
 *  one finishes last and appends its panels under the newer page's. */
let drawing = 0;

async function render() {
  const { name, args } = parse(location.hash);
  if (MOVED[name]) { location.replace(MOVED[name](args)); return; }
  const mine = ++drawing;

  const page = document.getElementById('page');
  page.replaceChildren();
  trail(name, args, null);
  for (const link of document.querySelectorAll('nav a')) {
    link.classList.toggle('on', link.dataset.page === name);
  }
  const draw = pages[name] || pages.agent;
  try {
    const refresher = await draw(page, args);
    if (mine !== drawing) return;            // a newer page started while we read
    refreshCurrentPage = refresher;
  } catch (err) {
    if (mine !== drawing) return;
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
    const event = JSON.parse(ev.data);
    count.textContent = String(event.seq ?? seen);
    // A call lights its own row AT ONCE; the page's own re-read follows at its
    // own pace. Waiting for the re-read is what made "realtime" mean "within
    // half a second if nothing else is queued".
    lightTheRow(event);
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
if (!location.hash) location.hash = '#/agent';
render();
watch();
/* The wrapper: pages composed from six reads, and nothing else.
 *
 * Three rules this file is answerable for, in the order they are easiest to
 * break:
 *
 * 1. IT KNOWS NO TOOL. Search this file for "qanat", "lemma" or "vela" and the
 *    only hits are inside `PAGE_OWNER` below. A page renders what an address
 *    says it is and follows the relations it was handed; it never decides what
 *    connects to what, and it never builds a URL for a thing out of its own
 *    knowledge.
 *
 * 2. ONE RENDERER PER PURPOSE. `addressLink`, `pill`, `rowsOf`, `kv` and
 *    `contentOf` are each defined once and used by every page that needs that
 *    purpose. They live in `parts.js`, because the rule reaches further than
 *    these pages: the widgets an agent composes in the chat draw the same
 *    evidence, and one vocabulary shared between them is the only way the two
 *    cannot drift.
 *
 * 3. IT COMPUTES NOTHING AND CACHES NOTHING. Every number shown came out of a
 *    read. If a page seems to need an arithmetic, the question is which fold
 *    should be reporting it.
 *
 * The six reads live in `api` below and there are six functions. A seventh
 * would mean an endpoint was added for a page.
 *
 * ## The four pages are compositions now
 *
 * **A page is a fixed arrangement of catalog components, rendered by the same
 * renderer the chat uses.** The panels used to be built here by hand, which
 * made them a second opinion about every shape the widgets already draw --
 * and it hid the question this migration answers: *is the catalog complete
 * enough to say what the pages already say?* Each route below now names its
 * components, the addresses come out of the reads, and `a2ui.js` draws them.
 * The routes themselves are untouched, because a widget needs a canonical
 * target for a bookmark, for a cron report and for the agent to point at.
 *
 * The binding is done HERE, through the six reads, and that is deliberate
 * rather than a duplication of `vista/chat/binding.py`. With the chat process
 * stopped Vista must still serve every page route, so a page that needed the
 * binder to be running would break the one property that keeps the chat
 * optional. What stops the two drifting is the catalog: `BOUND_HERE` writes
 * only the slots a component's `binds` declares, and a check refuses out loud
 * if it ever writes another -- which is the same contract the server binder is
 * held to, asserted on the same document.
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
//
// **The components live in `parts.js` now, and this file only arranges them.**
// The widgets an agent composes in the chat draw the same evidence these pages
// draw; the day each side owns its own row renderer is the day one of them
// calls a failed step red and the other calls it grey, and a reader who saw
// both has been told two things about one fact. One import, one vocabulary.

import {
  addressLink, contentOf, el, graphSvg, hopWalk, kindTag, kv, panel,
} from './parts.js';
import { Renderer, loadCatalog, refusal } from './a2ui.js';
import { WIDGETS } from './widgets.js';

// ------------------------------------------------------------------ pages
//
// Four pages, one per tool, each shaped by that tool's own job -- after two
// structures the author rejected. The second taught the rule: a generic chain
// over every address is nobody's page, because "which tool is running" and
// "what is Apple's PE" are not two positions on one rail.
//
//   #/agent       the agent: the run, the call in flight, the order it went in
//   #/mcp         the servers: what each offers, and everything it has said
//   #/financials  the filings tool: project, companies, filings, metrics
//   #/research    the algorithms, and the charts drawn from them
//   #/boards      the dashboards: what was pinned out of a chat, bound today
//
// Two naming rules, both his, both broken by the version before this one:
// a thing is named by its ADDRESS, and a tab is a NOUN, never a phrase.

const pages = {};

/** The one place a tool's name may appear.
 *
 *  The rule was absolute while every page was generic: a page that names a
 *  tool must be edited when a fourth source arrives. Four pages owned by three
 *  tools makes it a different rule, not a dead one -- `financials` IS the
 *  filing tool's page and cannot pretend otherwise. So the names live here,
 *  once, and a test asserts they appear nowhere else in the code. Everything
 *  shared -- the components, the shell, status and log -- still knows no tool
 *  at all. */
const PAGE_OWNER = {
  financials: 'qanat',
  research: 'lemma',
};

/** What each page is for, said once, in the page's own words. A sentence under
 *  a heading is the only part of a page that is not a widget: it names the
 *  question, and the widgets answer it. */
const HEADLINE = {
  agent: 'the run, the call in flight, and every call before it in order',
  mcp: 'every connected server, the tools it offers, and everything it has said',
  financials: 'project, companies, filings, metrics — walked by clicking',
  research: 'the algorithms, what they were run on, and what came out',
};

// ----------------------------------------------------- binding, on the page
//
// One function per component, keyed by the component's name, each returning
// the slots the catalog says that component's values arrive in. It is the same
// division the server binder makes and for the same reason: *which read
// answers this widget* is the binder's knowledge, and the catalog stays a
// document two different programs can read.
//
// Two things these may not do, and both would be invisible if they did:
//
// * **They may not take an address apart.** Where the server binder narrows a
//   log read by parsing a run or a tool out of an address, a page asks the
//   thing itself and uses the fields its emitter stated -- `server` and `tool`
//   are the owner's own words, and asking for a field is not parsing.
// * **They may not compute.** What a read returned goes into the slot whole.

/** The reads behind each component, on the page side.
 *
 *  Exported so a check can assert this list and the catalog name the same
 *  components: an advertised component a page cannot fill is a dashboard that
 *  cannot be opened outside the chat, and a page binder for something nobody
 *  advertises is code no route can reach. */
export const BOUND_HERE = {
  Column: async () => ({}),
  Row: async () => ({}),
  Note: async () => ({}),

  Thing: async (reads, props) => ({ thing: (await reads.resolve(props.address)).body }),
  ToolCard: async (reads, props) => ({ thing: (await reads.resolve(props.address)).body }),

  ThingList: async (reads, props) => {
    // Either the addresses the composition named, or what a search found. One
    // slot either way, because a second name for the searched case would make
    // the widget ask twice for one list.
    if (props.addresses && props.addresses.length) {
      const found = [];
      for (const one of props.addresses) found.push((await reads.resolve(one)).body);
      return { things: found };
    }
    const answer = await reads.search(props.query || '', 200, props.kind || null);
    return { things: answer.body.found || [] };
  },

  RunActivity: async (reads, props) => {
    // The whole call slice, not one run's. Narrowing it would mean building
    // `vista:call/<run>` out of the run's address, which is a page taking an
    // address apart -- and it is what the hand-built page showed anyway.
    const calls = await reads.log({ prefix: 'vista:call/', limit: 400, after: 0 });
    const bound = {
      run: (await reads.resolve(props.address)).body,
      calls: calls.body.events || [],
    };
    if (props.live) bound.follow = { read: 'live', prefix: 'vista:call/' };
    return bound;
  },

  CallList: async (reads, props) => {
    // A tool's calls share NO address prefix with each other, only the two
    // fields its emitter states on every one. So the thing is resolved and its
    // own words are what narrows the read.
    const about = (await reads.resolve(props.address)).body;
    const said = (about.attributes && about.attributes.values) || {};
    const narrow = { limit: props.limit || 400, after: 0 };
    if (said.server) narrow.server = said.server;
    if (said.tool) narrow.tool = said.tool;
    const calls = await reads.log(narrow);
    return { tool: about, calls: calls.body.events || [] };
  },

  ServerList: async (reads) => {
    // The inventory: servers, and the tools each one declared. A tool is
    // placed under a server by the **emitter's own `server` field**, never by
    // cutting a name out of an address -- and a tool nobody called is an idle
    // row rather than an absence.
    const found = (await reads.search('', 600)).body.found || [];
    const resolved = [];
    for (const one of found) {
      if (one.kind !== 'server' && one.kind !== 'tool') continue;
      resolved.push((await reads.resolve(one.address)).body);
    }
    const servers = new Map();
    const place = (name, patch) => servers.set(name,
      Object.assign({ address: name, tools: [] }, servers.get(name) || {}, patch));
    for (const about of resolved) {
      const said = (about.attributes && about.attributes.values) || {};
      if (about.kind === 'server') {
        place(said.server || about.identity,
          { address: about.identity, status: about.status, title: about.title });
      } else if (said.server) {
        const at = servers.get(said.server) || { address: said.server, tools: [] };
        at.tools = (at.tools || []).concat([{
          address: about.identity, title: about.title,
          status: about.status, calls: about.calls,
        }]);
        servers.set(said.server, at);
      }
    }
    return { servers: [...servers.values()] };
  },

  FilingSection: async (reads, props) => ({
    section: (await reads.resolve(props.address)).body,
    content: await reads.content(props.address),
  }),

  MetricChart: async (reads, props) => artifact(reads, props),
  MetricTable: async (reads, props) => artifact(reads, props),

  Lineage: async (reads, props) => ({
    root: (await reads.resolve(props.address)).body,
    graph: (await reads.graph(props.address, props.depth || 2)).body,
  }),

  Statements: async (reads, props) => {
    const narrow = { limit: props.limit || 400, after: 0 };
    if (props.address) narrow.subject = props.address;
    if (props.source) narrow.source = props.source;
    const answer = await reads.log(narrow);
    return { statements: answer.body.events || [] };
  },

  // **Nothing live is fetched.** The binder hands over a filter and the shell,
  // which owns the one live connection, writes the events in as they arrive. A
  // tail fetched once and stored would be one moment, called *now*.
  LiveTail: async (reads, props) => {
    const follow = { read: 'live' };
    if (props.address) follow.address = props.address;
    return { follow };
  },
};

/** A thing and its bytes, when its owner has bytes to give.
 *
 *  `openable` is the resolver's own answer about whether the gateway has a way
 *  to ask: **having an owner is not being openable**, and fetching anyway put
 *  a red "not reachable" under every metric that was perfectly fine. A thing
 *  nobody can open leaves the slot unwritten, and the widget says it is
 *  waiting rather than claiming the record is empty. */
async function artifact(reads, props) {
  const about = (await reads.resolve(props.address)).body;
  const bound = { thing: about };
  if (about.artifact && about.artifact.openable) {
    bound.content = await reads.content(props.address);
  }
  return bound;
}

/** Fill a composition's data model, and refuse a slot the catalog never named.
 *
 *  **This is the anti-drift check, and it is why the binding can live in two
 *  places at all.** The binder and the widget were written in parallel once
 *  and each invented its own key, and a screen came back empty with nothing
 *  wrong in either half. The catalog's `binds` is now the one place that says,
 *  so a page binder writing a slot nobody declared is a refusal on screen
 *  rather than a value nothing draws. */
export async function bindHere(composition, reads, asset) {
  const catalog = (asset && asset.catalog) || asset || {};
  const model = {};
  const follows = [];
  const wrong = [];
  for (const one of composition.components) {
    const entry = catalog[one.component];
    const fill = BOUND_HERE[one.component];
    if (!entry || !fill) {
      wrong.push(`${one.component} · ${one.id}: this page composed a component `
                 + 'the catalog does not advertise');
      continue;
    }
    const bound = await fill(reads, one.properties || {});
    const declared = entry.binds || [];
    for (const slot of Object.keys(bound)) {
      if (!declared.includes(slot)) {
        wrong.push(`${one.component} · ${one.id}: bound ${JSON.stringify(slot)}, `
                   + `which the catalog does not declare; it declares `
                   + `${declared.join(', ') || 'nothing'}`);
      }
    }
    if (Object.keys(bound).length) model[one.id] = bound;
    if (bound.follow) follows.push({ id: one.id, follow: bound.follow });
  }
  return { model, follows, wrong };
}

/** A composition and its model as the three messages a renderer answers to.
 *
 *  The same three the chat sends, in the same order and with the same keys:
 *  a page and a turn differ in who composed them and in nothing else, which is
 *  what makes "the widget shows the same values as the page" a property rather
 *  than a coincidence. */
export function surfaceMessages(surfaceId, composition, model) {
  return [
    { createSurface: { surfaceId, root: composition.root } },
    { updateComponents: { surfaceId, components: composition.components } },
    { updateDataModel: { surfaceId, path: '/', contents: model } },
  ];
}

// ------------------------------------------------------- the compositions
//
// One per route. Each is a function of the route's arguments and the reads,
// because **which addresses fill the arrangement is the record's answer and
// not the page's invention**: the shape is fixed here, and a run, a company or
// a chart appears in it because a read found one. That is the same thing the
// hand-built pages did; what has changed is that the panels are now catalog
// components the chat can compose too.

const component = (id, name, properties = {}, children = []) =>
  ({ id, component: name, properties, children });

/** AGENT -- what the agent is doing, in the order it did it.
 *
 *  His division: **this page is the agent, the next one is the servers.** A
 *  reader comes here to see what is happening now and leaves for `mcp` only
 *  when something is stuck. `LiveTail` is the call in flight, `RunActivity` is
 *  one run and every call under it, and `ThingList` is what those calls said
 *  they made -- the addresses the emitter itself named, so a reader can leave
 *  the agent's story for the thing it produced in one click. */
async function agentComposition(args, reads) {
  const runs = (await reads.search('', 60, 'run')).body.found || [];
  const calls = (await reads.log({ prefix: 'vista:call/', limit: 400, after: 0 }))
    .body.events || [];

  // What the calls said they made. Read off the emitter's own `made` and `ref`
  // fields -- the page names addresses it was handed and composes none.
  const seen = new Set();
  const made = [];
  for (const event of calls) {
    const f = event.fields || {};
    for (const one of (f.made || []).concat(f.ref ? [f.ref] : [])) {
      if (!seen.has(one)) { seen.add(one); made.push(one); }
    }
  }

  const components = [component('now', 'LiveTail', {})];
  const children = ['now'];
  runs.forEach((run, n) => {
    const id = `run${n}`;
    children.push(id);
    components.push(component(id, 'RunActivity', { address: run.address, live: true }));
  });
  if (!runs.length) {
    children.push('runs');
    components.push(component('runs', 'ThingList', { kind: 'run' }));
  }
  if (made.length) {
    children.push('made');
    components.push(component('made', 'ThingList', { addresses: made }));
  }
  return { root: 'root', components: [component('root', 'Column', {}, children), ...components] };
}

/** MCP -- the servers themselves: what each offers, and everything it has said.
 *
 *  Where a reader goes when the agent page shows something stuck. It holds the
 *  two things that answer "why did that not work": what each server declared
 *  (`ServerList`) and everything it has actually said (`Statements`). The route
 *  arguments survive unchanged -- `?source=` narrows to one emitter and
 *  `?prefix=` to one subject -- because every "every statement about this"
 *  button in the estate lands here. */
async function mcpComposition(args) {
  const narrow = { limit: 400 };
  // `?prefix=` has only ever been used with a WHOLE address, which is the one
  // narrowing the record keeps per subject. A free-text start-of-an-address is
  // the one thing this composition cannot say; see `Statements` in the catalog.
  if (args.prefix || args.address) narrow.address = args.prefix || args.address;
  if (args.source) narrow.source = args.source;
  return {
    root: 'root',
    components: [
      component('root', 'Column', {}, ['servers', 'history']),
      component('servers', 'ServerList', {}),
      component('history', 'Statements', narrow),
    ],
  };
}

/** FINANCIALS -- the filing tool's own walk: project, companies, metrics.
 *
 *  One read per level, each asking for its own kind, so a book with ten
 *  thousand filings still answers the top of the walk in three small reads.
 *  **Filings are not listed at the top**: they belong to the company that
 *  filed them, and twenty-two of them flat turned the first screen into a list
 *  of accession numbers -- the level below, shown at the level above. */
async function financialsComposition(args, reads, owner) {
  if (!args.address) {
    const mine = `${owner.financials}:`;
    return {
      root: 'root',
      components: [
        component('root', 'Column', {}, ['project', 'company', 'table']),
        component('project', 'ThingList', { query: mine, kind: 'project' }),
        component('company', 'ThingList', { query: mine, kind: 'company' }),
        component('table', 'ThingList', { query: mine, kind: 'table' }),
      ],
    };
  }
  return thingComposition(args.address, reads);
}

/** RESEARCH -- the algorithms, the runs already performed, and what came out.
 *
 *  Ruled 2026-12-30: **Vista executes nothing.** So this page shows what the
 *  algorithms HAVE done -- their definitions, the calls already made, and the
 *  metrics and charts those produced -- and running one belongs to the page
 *  that owns it. */
async function researchComposition(args, reads, owner) {
  if (!args.address) {
    return {
      root: 'root',
      components: [
        component('root', 'Column', {}, ['algorithm', 'result', 'chart']),
        component('algorithm', 'ThingList',
          { query: `/${owner.research}/`, kind: 'tool' }),
        component('result', 'ThingList', { kind: 'result' }),
        component('chart', 'ThingList', { kind: 'chart' }),
      ],
    };
  }
  return thingComposition(args.address, reads);
}

/** ONE SUBJECT, whatever kind it is: what it is, what it holds, how it was made.
 *
 *  Both deep pages land here, and that is the point of having a catalog: the
 *  question "what is this and where did it come from" has one answer whichever
 *  door it was asked at. Which component carries the CONTENT is decided by the
 *  kind the record says it is -- a section is read, a metric is drawn -- and
 *  nothing else about the arrangement changes. */
async function thingComposition(address, reads) {
  const about = (await reads.resolve(address)).body;
  const kind = about.kind || '';
  const children = ['what'];
  const components = [component('what', 'Thing', { address, relations: true })];
  if (kind === 'section') {
    children.push('content');
    components.push(component('content', 'FilingSection', { address }));
  } else if (kind === 'table' || kind === 'metric') {
    children.push('content');
    components.push(component('content', 'MetricChart', { address }));
  }
  if (kind === 'tool') {
    children.push('tool', 'calls');
    components.push(component('tool', 'ToolCard', { address }));
    components.push(component('calls', 'CallList', { address }));
  }
  children.push('lineage', 'said');
  components.push(component('lineage', 'Lineage', { address, depth: 2 }));
  components.push(component('said', 'Statements', { address, limit: 200 }));
  return {
    root: 'root',
    components: [component('root', 'Column', {}, children), ...components],
  };
}

/** The four routes, as compositions. Exported so a check can walk them without
 *  a browser: a composition naming a component the catalog does not advertise
 *  is a page that refuses itself, and that must fail in a test rather than in
 *  front of a reader. */
export const COMPOSITIONS = {
  agent: agentComposition,
  mcp: mcpComposition,
  financials: financialsComposition,
  research: researchComposition,
};

// -------------------------------------------------------- drawing a page
//
// Where the live stream writes into a surface. One entry per `LiveTail` on
// screen, holding the filter the binder handed over and the events that have
// arrived since -- the shell owns the one connection, so a widget never opens
// a second account of the same stream.

let following = [];

/** One page, composed and drawn. Returns the refresher the shell calls when
 *  the record moves: a page re-COMPOSES rather than patching, because which
 *  runs exist is itself an answer that can change. */
function composedPage(name) {
  return async (page, args) => {
    const asset = await catalogOnce();
    page.append(el('h1', {}, name));
    if (HEADLINE[name]) page.append(el('p', { class: 'sub' }, HEADLINE[name]));
    const host = el('div', {});
    page.append(host);
    const render = new Renderer({ catalog: asset, widgets: WIDGETS, host });
    const surfaceId = `page:${name}`;

    const draw = async () => {
      const composition = await COMPOSITIONS[name](args, api, PAGE_OWNER);
      const { model, follows, wrong } = await bindHere(composition, api, asset);
      for (const message of surfaceMessages(surfaceId, composition, model)) {
        render.handle(message);
      }
      for (const said of wrong) {
        host.append(refusal(`${name} · the page's own binding`, said, []));
      }
      // The tail each follower has already collected SURVIVES the redraw. A
      // page re-composes whenever the record moves, and a buffer rebuilt from
      // nothing each time would mean the one widget whose job is *what just
      // happened* is wiped by the very event that woke it.
      const kept = new Map(following.map((one) => [one.id, one.events]));
      following = follows.map((one) => ({
        ...one, surfaceId, render, events: kept.get(one.id) || [],
      }));
      // An empty tail is written out loud. "Nothing has arrived yet" is a
      // different sentence from "Vista has not bound this", and only one of
      // them is true of a widget whose filter is in place and whose stream is
      // open.
      for (const one of following) {
        render.handle({ updateDataModel: {
          surfaceId, path: '/',
          contents: { [one.id]: { events: one.events.slice() } },
        } });
      }
    };
    await draw();
    return draw;
  };
}

pages.agent = composedPage('agent');
pages.mcp = composedPage('mcp');
pages.financials = composedPage('financials');
pages.research = composedPage('research');

/** The catalog, read once per load.
 *
 *  Fetched rather than compiled in, for the renderer's own reason: the catalog
 *  and the page disagreeing about what exists is exactly the failure the
 *  catalog was built to prevent, and two copies of a list is how that
 *  disagreement starts. */
let catalogAsset = null;
async function catalogOnce() {
  if (!catalogAsset) catalogAsset = await loadCatalog();
  return catalogAsset;
}

// --------------------------------------------------------------- the boards
//
// **A chat turn is frozen and a dashboard is live.** A turn keeps the data it
// was bound to because it is history; a pin keeps only the composition and its
// addresses, and the board binds them again every time it is opened, because
// its whole job is to show today. So this page stores nothing and renders
// nothing of its own: it asks the chat process for each pin bound as of now
// and hands the messages to the same renderer the four pages use.
//
// The boards live in the chat process because that process is the one that
// writes; Vista's API is six reads and gains none. Two processes means two
// origins, so where to ask is a route argument -- `#/boards?at=<url>` -- kept
// for next time, and defaulted to the port the chat command listens on.

const CHAT_AT = 'vista.chat.at';
const CHAT_DEFAULT = 'http://127.0.0.1:8772';

/** Which chat process holds the boards. Named by the reader, not discovered:
 *  a page that probed for one would be a page deciding where a process lives. */
function chatAt(args) {
  if (args.at) {
    try { localStorage.setItem(CHAT_AT, args.at); } catch (err) { /* private mode */ }
    return args.at.replace(/\/$/, '');
  }
  let kept = null;
  try { kept = localStorage.getItem(CHAT_AT); } catch (err) { kept = null; }
  return (kept || CHAT_DEFAULT).replace(/\/$/, '');
}

async function askChat(where, path) {
  const answer = await fetch(`${where}${path}`);
  const body = await answer.json().catch(() => ({ error: `${answer.status}` }));
  return { ok: answer.ok, status: answer.status, body };
}

/** BOARDS -- every dashboard, and one dashboard, bound as of now.
 *
 *  The list is a DRAWER below the breakpoint rather than a column beside the
 *  widgets: a 120-pixel-wide list of names is worse than a list one tap away,
 *  and the widgets are what the reader came for. */
pages.boards = async (page, args) => {
  const where = chatAt(args);
  const asset = await catalogOnce();

  page.append(el('h1', {}, 'boards'));
  page.append(el('p', { class: 'sub' },
    'what was pinned out of a chat, bound against the record as it stands now'));

  const listed = await askChat(where, '/chat/dashboards');
  if (!listed.ok) {
    page.append(el('div', { class: 'unreachable' },
      `the boards are kept by the chat process and it did not answer at ${where}.\n`
      + `${listed.body.error || listed.status}\n`
      + 'name another with #/boards?at=http://host:port — Vista itself keeps no board, '
      + 'because Vista writes nothing.'));
    return null;
  }

  const boards = listed.body.dashboards || [];
  const open = args.address || null;

  // The drawer: every board, one tap each. It is a `<details>` so that being
  // open or shut is the browser's own state rather than a flag this page keeps.
  const rail = el('details', { class: 'drawer', ...(open ? {} : { open: 'open' }) },
    el('summary', { class: 'drawer-tap' }, `boards · ${boards.length}`),
    el('div', { class: 'drawerlist' }, boards.length
      ? boards.map((board) => el('a', {
        class: `drawer-row ${board.id === open ? 'on' : ''}`,
        href: `#/boards/${board.id}`,
      },
      el('span', { class: 'drawer-name' }, board.name),
      el('span', { class: 'meta' }, `${board.pinned}`)))
      : el('div', { class: 'empty' }, 'nothing has been pinned yet')));

  const held = el('div', { class: 'boardbody' });
  page.append(el('div', { class: 'boardpage' }, rail, held));

  if (!open) {
    held.append(panel('a board', null, el('div', { class: 'hint' },
      'a widget is pinned to a board from the chat, and the board keeps the '
      + 'question rather than the answer — it binds its addresses again every '
      + 'time it is opened.')));
    return null;
  }

  const draw = async () => {
    const got = await askChat(where, `/chat/dashboards/${open}/surface`);
    if (!got.ok) {
      held.replaceChildren(el('div', { class: 'unreachable' },
        `${got.body.error || got.status}`));
      return;
    }
    const surfaces = got.body.surfaces || [];
    held.replaceChildren(el('div', { class: 'sub' },
      `${(got.body.dashboard || {}).name || open} · ${surfaces.length} pinned · `
      + `bound ${got.body.bound_at || 'just now'}`));
    for (const one of surfaces) {
      const box = el('div', { class: 'pinned' });
      held.append(box);
      if (one.refused) {
        box.append(refusal(`pin ${one.pin}`, one.refused, []));
        continue;
      }
      const render = new Renderer({ catalog: asset, widgets: WIDGETS, host: box });
      for (const message of one.messages || []) render.handle(message);
      box.append(el('div', { class: 'hint' },
        `pinned ${one.at}`,
        (one.about || {}).asked ? ` · asked: ${one.about.asked}` : '',
        ' · ',
        el('a', { class: 'btn', href: `#/boards/${open}` }, 'bind again')));
    }
  };
  await draw();
  return draw;
};

/** THING -- any address, when a reader clicked one from a page that does not
 *  own it. A call, a run, a chart: the four pages are shaped around four jobs,
 *  and a subject nobody's page curates still has to open.
 *
 *  Answer first: the thing itself, then what it is connected to, then what was
 *  stated about it. It is deliberately plain -- this page exists so that EVERY
 *  address is clickable, which is the navigation promise the whole addressing
 *  scheme was built for. */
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

  if (about.artifact && about.artifact.openable) {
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

/** The lineage of one thing, with the depth control a reader turns.
 *
 *  **Refusing to draw is not an answer.** Past about a dozen nodes an isometric
 *  tangle lies about which line goes where -- but "too many to draw" left a
 *  reader with nothing, which is worse than an ugly picture. So the panel
 *  always answers: the drawing while it is legible, the same graph as a walk
 *  of hops when it is not, and a depth control either way, because how far out
 *  to look is the reader's question and not Vista's.
 *
 *  The widget `Lineage` draws the same two things without the control, which
 *  is the one difference between a composed lineage and this one: a widget
 *  takes its depth from whoever composed it. */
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

    box.replaceChildren(panel('lineage', `${nodes} things · ${edges.length} edges`,
      control,
      nodes <= 14 ? graphSvg(around, address) : null,
      nodes <= 14
        ? null
        : el('div', { class: 'hint' },
          `${nodes} things within ${at} hops — a drawing of that many crossings `
          + 'says less than the walk below, so here is the walk.'),
      hopWalk(around, address, at)));
  };
  await draw(depth);
  return box;
}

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
  following = [];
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

/** A live event, written into every widget that asked to follow it.
 *
 *  **The shell owns the one connection.** A widget subscribing for itself
 *  would be a widget fetching, and two subscriptions to one stream is two
 *  accounts of the same work. So the binder hands over a filter, the stream
 *  arrives here, and the matching events are written into the data model as
 *  `updateDataModel` -- the same message the server sends, so the widget
 *  cannot tell which half of the product filled it. */
function writeLive(event) {
  for (const one of following) {
    const filter = one.follow || {};
    if (filter.address && event.subject !== filter.address) continue;
    if (filter.prefix && !String(event.subject).startsWith(filter.prefix)) continue;
    if (one.events.some((seen) => seen.seq === event.seq)) continue;
    one.events.push(event);
    // A tail is the last few, not the whole record: the question it answers is
    // *what just happened*, and twenty answers of that is a log.
    while (one.events.length > 12) one.events.shift();
    one.render.handle({ updateDataModel: {
      surfaceId: one.surfaceId, path: '/',
      contents: { [one.id]: { events: one.events.slice() } },
    } });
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
    // The tail is written AT ONCE; the page's own re-read follows at its own
    // pace. Waiting for the re-read is what made "realtime" mean "within half
    // a second if nothing else is queued".
    writeLive(event);
    // The page re-composes itself rather than guessing at the change: the fold
    // lives in the backend, and a page that applied an event would be keeping
    // state the record already keeps.
    if (refreshCurrentPage) {
      clearTimeout(pending);
      pending = setTimeout(() => refreshCurrentPage && refreshCurrentPage(), 400);
    }
  });
  stream.addEventListener('error', () => { led.classList.remove('on'); label.textContent = 'stream lost'; });
}

/** The shell starts itself, and only where there is a shell to start.
 *
 *  **The compositions above are exported and must be checkable without a
 *  browser**: a page naming a component the catalog does not advertise has to
 *  fail in a test rather than in front of a reader. A module that reached for
 *  `#find` on evaluation could not be imported by anything but a browser, so
 *  the bootstrap asks whether it is in one first. */
if (typeof document !== 'undefined' && typeof document.getElementById === 'function'
    && document.getElementById('page')) {
  document.getElementById('find').addEventListener('keydown', (ev) => {
    if (ev.key === 'Enter' && ev.target.value.trim()) {
      location.hash = `#/mcp?prefix=${encodeURIComponent(ev.target.value.trim())}`;
    }
  });
  window.addEventListener('hashchange', render);
  if (!location.hash) location.hash = '#/agent';
  render();
  watch();
}

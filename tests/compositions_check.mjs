/* The four pages, as compositions, checked where they actually run.
 *
 * **T-08's claim is that the catalog is complete enough to say what the pages
 * already said**, and the only honest way to check that is to compose each
 * route and hold every component in it against the catalog the server
 * generates -- the same document the renderer and the agent read. A page that
 * names a component Vista does not advertise, or fills one with a property it
 * does not take, must fail here rather than in front of a reader.
 *
 * Three things it is strict about, each the mechanical form of a rule:
 *
 * 1. **A composition is a closed arrangement.** Every child named is carried
 *    and the root is one of them. A page sends its components in one message,
 *    so a child that is merely in flight -- which a streamed turn is allowed to
 *    have -- would be a child that never arrives.
 * 2. **The page binder writes only the slots the catalog declares.** This is
 *    the anti-drift check that lets the binding live both here and in
 *    `vista/chat/binding.py` at all: `binds` is the one place that says what a
 *    slot is called, and a page inventing another would draw an empty widget
 *    with nothing wrong in either half.
 * 3. **Nothing fetches.** `fetch` throws for the whole of the run, and the
 *    reads are a fake handed in, so a composition that reached for the network
 *    of its own accord fails here.
 *
 * Run it directly -- `node tests/compositions_check.mjs <catalog.json>` -- or
 * through pytest, which hands it the catalog as a file so the check and the
 * server are reading the same list of what exists.
 */

import { readFileSync } from 'node:fs';

// ----------------------------------------------------- the fake document
//
// The same minimal document `a2ui_check.mjs` builds, for the same reason: the
// parts are pure functions from data to DOM, and a browser is not needed to
// run them -- only `createElement`, `append` and `textContent`.

class Node {
  constructor(tag, ns) {
    this.nodeType = 1;
    this.tagName = tag;
    this.namespace = ns || null;
    this.className = '';
    this.attributes = {};
    this.children = [];
    this.dataset = {};
    this.parent = null;
    this.listeners = {};
    this.ownText = '';
    this.innerHTML = '';
  }

  setAttribute(name, value) {
    this.attributes[name] = String(value);
    if (name === 'class') this.className = String(value);
  }

  getAttribute(name) { return this.attributes[name]; }

  addEventListener(name, fn) { (this.listeners[name] ||= []).push(fn); }

  append(...kids) {
    for (const kid of kids) {
      if (kid === null || kid === undefined) continue;
      kid.parent = this;
      this.children.push(kid);
    }
  }

  replaceChildren(...kids) { this.children = []; this.append(...kids); }

  remove() {
    if (!this.parent) return;
    this.parent.children = this.parent.children.filter((k) => k !== this);
    this.parent = null;
  }

  set textContent(value) { this.children = []; this.ownText = String(value); }

  get textContent() {
    return this.ownText
      + this.children.map((k) => (k.nodeType === 3 ? k.data : k.textContent)).join('');
  }
}

globalThis.document = {
  createElement: (tag) => new Node(tag, null),
  createElementNS: (ns, tag) => new Node(tag, ns),
  createTextNode: (text) => ({ nodeType: 3, data: String(text) }),
};

const walk = function* (node) {
  if (!node || node.nodeType !== 1) return;
  yield node;
  for (const kid of node.children) yield* walk(kid);
};

const classed = (root, name) => [...walk(root)]
  .filter((n) => String(n.className).split(/\s+/).includes(name));

const sketch = (node, depth = 0) => {
  if (!node) return '';
  if (node.nodeType === 3) return `${'  '.repeat(depth)}"${node.data}"\n`;
  const head = `${'  '.repeat(depth)}${node.tagName}`
    + `${node.className ? `.${String(node.className).trim().replace(/\s+/g, '.')}` : ''}`
    + `${node.ownText ? ` "${node.ownText}"` : ''}\n`;
  return head + node.children.map((k) => sketch(k, depth + 1)).join('');
};

// ------------------------------------------------------------ assertions

let checks = 0;
const failures = [];

function ok(claim, said, context) {
  checks += 1;
  if (claim) return;
  failures.push(`${said}${context ? `\n${context}` : ''}`);
}

// --------------------------------------------------------- what is there
//
// A record with one run, one call that made a chart, one company, one table
// and one tool in it. Small on purpose: what is being checked is the
// arrangement and the slots, and a bigger world would only make a failure
// harder to read.

const CATALOG_ASSET = JSON.parse(readFileSync(process.argv[2], 'utf-8'));
const CATALOG = CATALOG_ASSET.catalog;

const FOUND = {
  run: [{ address: 'vista:run/r1', kind: 'run', owner: 'vista', openable: false,
          title: 'the morning run', stage: null }],
  server: [{ address: 'vista:server/one', kind: 'server', owner: 'vista',
             openable: false, title: null, stage: null }],
  tool: [{ address: 'vista:tool/one/read_section', kind: 'tool', owner: 'vista',
           openable: false, title: 'one · read_section', stage: 'ingestion' }],
  project: [{ address: 'two:project/check', kind: 'project', owner: 'two',
              openable: false, title: null, stage: null }],
  company: [{ address: 'two:company/0000320193', kind: 'company', owner: 'two',
              openable: false, title: 'Apple Inc.', stage: null }],
  table: [{ address: 'two:table/check/metrics.pe', kind: 'table', owner: 'two',
            openable: false, title: 'metrics.pe', stage: 'metrics' }],
  result: [{ address: 'three:result/7', kind: 'result', owner: 'three',
             openable: false, title: null, stage: null }],
  chart: [{ address: 'three:chart/7', kind: 'chart', owner: 'three',
            openable: true, title: 'the pe, smoothed', stage: null }],
  section: [{ address: 'two:section/0000320193-24-000123/7', kind: 'section',
              owner: 'two', openable: true, title: 'Item 7', stage: null }],
};

const EVENTS = [{
  seq: 4, at: '09:31:08', source: 'one', subject: 'vista:call/r1/one/read_section/1',
  kind: 'call',
  fields: { run: 'r1', server: 'one', tool: 'read_section', order: 1,
            status: 'finished', ref: 'three:chart/7',
            made: ['two:section/0000320193-24-000123/7'] },
  relations: [],
}];

const asked = { resolve: 0, search: 0, log: 0, graph: 0, content: 0 };

/** The six reads, faked. The SHAPE is the real one -- `{ok, status, body}` out
 *  of `core.js`'s own `get` -- because a page binder that worked against a
 *  tidier shape than the server serves is a page binder that works only here. */
const reads = {
  resolve: async (address) => {
    asked.resolve += 1;
    const kind = String(address).split(':')[1].split('/')[0];
    const said = kind === 'tool'
      ? { server: 'one', tool: 'read_section', description: 'reads a section',
          parameters: [{ name: 'ref', type: 'string', required: true }] }
      : (kind === 'server' ? { server: 'one' } : { title: 'a thing' });
    return { ok: true, status: 200, body: {
      identity: address, kind, owner: String(address).split(':')[0], known: true,
      status: 'finished', title: 'a thing', stage: null, source: 'one',
      at: '09:31:08', calls: 1, reports: 2,
      attributes: { said_by: 'one', values: said },
      relations: [{ edge: 'produced', address: 'three:chart/7', direction: 'out',
                    kind: 'chart', title: null }],
      artifact: { owner: 'two', kind, openable: kind === 'chart' || kind === 'section',
                  mentioned_by: [] },
    } };
  },
  search: async (q, limit, kind) => {
    asked.search += 1;
    const rows = kind ? (FOUND[kind] || []) : Object.values(FOUND).flat();
    return { ok: true, status: 200, body: { query: q, kind, found: rows } };
  },
  log: async () => {
    asked.log += 1;
    return { ok: true, status: 200, body: { last_seq: 4, count: 4, events: EVENTS } };
  },
  graph: async (root) => {
    asked.graph += 1;
    return { ok: true, status: 200, body: {
      nodes: [{ address: root, kind: 'table', owner: 'two', fields: { title: 'metrics.pe' } },
              { address: 'three:chart/7', kind: 'chart', owner: 'three', fields: {} }],
      edges: [{ src: root, dst: 'three:chart/7', edge: 'produced' }],
      truncated: false,
    } };
  },
  content: async (address) => {
    asked.content += 1;
    return { ok: true, status: 200, body: {
      address, owner: 'two', media: 'json', body: { rows: 3 }, cached: false,
      about: { rows: 3, limit: 50 },
    } };
  },
};

// Nothing in here may reach the network, and this is how that is enforced
// rather than claimed.
globalThis.fetch = () => { throw new Error('a composition tried to fetch'); };
globalThis.localStorage = {
  getItem: () => null,
  setItem: () => undefined,
};

const { COMPOSITIONS, BOUND_HERE, bindHere, surfaceMessages } = await import(
  '../src/vista/static/core/core.js');
const { Renderer } = await import('../src/vista/static/core/a2ui.js');
const { WIDGETS } = await import('../src/vista/static/core/widgets.js');

// THE CATALOG KEEPS ITS PROMISE ON THE PAGE SIDE TOO. An advertised component
// no page can fill is a dashboard that cannot be opened with the chat stopped;
// a page binder for something nobody advertises is code no route can reach.
for (const name of Object.keys(CATALOG)) {
  ok(typeof BOUND_HERE[name] === 'function',
    `the catalog advertises ${name} and the page binder cannot fill it`);
}
for (const name of Object.keys(BOUND_HERE)) {
  ok(name in CATALOG,
    `${name} is bound by the page and advertised by nobody`);
}

const OWNER = { financials: 'two', research: 'three' };

/** Every route a reader can bookmark, and the arguments it arrives with.
 *  The deep routes are here because they are the ones T-08 names in its proof:
 *  `#/financials/<address>` must render from a composition and say what the
 *  hand-built page said, address for address. */
const ROUTES = [
  ['agent', {}],
  ['mcp', {}],
  ['mcp', { source: 'one' }],
  ['mcp', { prefix: 'vista:call/r1/one/read_section/1' }],
  ['financials', {}],
  ['financials', { address: 'two:table/check/metrics.pe' }],
  ['financials', { address: 'two:section/0000320193-24-000123/7' }],
  ['research', {}],
  ['research', { address: 'vista:tool/one/read_section' }],
];

/** The catalog's own check, in the catalog's own words. It is reimplemented
 *  here rather than imported because the check must run against the ASSET --
 *  the JSON the server generates -- which is the document a page, a renderer
 *  and an agent all read, and the only one all three can be wrong about
 *  together. */
function checkAgainstCatalog(name, props, where) {
  const entry = CATALOG[name];
  ok(Boolean(entry), `${where}: the catalog has no widget called ${name}`);
  if (!entry) return;
  ok(typeof WIDGETS[name] === 'function',
    `${where}: the catalog advertises ${name} and nothing can draw it`);
  const declared = entry.properties || {};
  for (const [prop, spec] of Object.entries(declared)) {
    if (spec.required) {
      ok(prop in props, `${where}: ${name} needs ${prop} -- ${spec.says}`);
    }
  }
  for (const prop of Object.keys(props)) {
    ok(prop in declared,
      `${where}: ${name} has no property ${JSON.stringify(prop)}; it takes `
      + `${Object.keys(declared).join(', ') || 'none'}`);
  }
}

for (const [route, args] of ROUTES) {
  const where = `#/${route}${args.address ? `/${args.address}` : ''}`;
  const composition = await COMPOSITIONS[route](args, reads, OWNER);

  ok(Boolean(composition && composition.root),
    `${where}: composed no root, so there is nothing to draw`);
  ok(Array.isArray(composition.components) && composition.components.length > 0,
    `${where}: composed no components`);

  const ids = new Set(composition.components.map((one) => one.id));
  ok(ids.has(composition.root),
    `${where}: the root ${composition.root} is not among the components`);
  for (const one of composition.components) {
    checkAgainstCatalog(one.component, one.properties || {}, where);
    for (const kid of one.children || []) {
      ok(ids.has(kid),
        `${where}: ${one.id} names a child ${kid} that this composition does `
        + 'not carry, and a page sends one message -- it can never arrive');
    }
  }

  // THE ANTI-DRIFT CHECK. `wrong` is non-empty exactly when the page binder
  // wrote a slot the catalog does not declare for that component.
  const { model, wrong, follows } = await bindHere(composition, reads, CATALOG_ASSET);
  ok(wrong.length === 0,
    `${where}: the page binder wrote slots the catalog does not declare:\n`
    + wrong.join('\n'));

  for (const one of composition.components) {
    const binds = (CATALOG[one.component] || {}).binds || [];
    if (!binds.length) {
      ok(!(one.id in model),
        `${where}: ${one.component} binds nothing and yet ${one.id} was filled`);
      continue;
    }
    ok(one.id in model,
      `${where}: ${one.component} · ${one.id} binds through `
      + `${binds.join(', ')} and nothing was filled for it`);
  }

  // And it DRAWS: the same three messages the chat sends, through the same
  // renderer, with no refusal on the surface.
  const host = new Node('div', null);
  const render = new Renderer({ catalog: CATALOG_ASSET, widgets: WIDGETS, host });
  for (const message of surfaceMessages(`page:${route}`, composition, model)) {
    render.handle(message);
  }
  const surface = render.surface(`page:${route}`);
  ok(render.refusals.length === 0,
    `${where}: the renderer refused part of this page:\n`
    + JSON.stringify(render.refusals, null, 1));
  ok(classed(surface.node, 'awaiting').length === 0,
    `${where}: a child was still awaited after one message`, sketch(surface.node));
  ok(classed(surface.node, 'panel').length > 0,
    `${where}: nothing drew a panel`, sketch(surface.node));

  // A live widget binds a SUBSCRIPTION, and the events arrive from the shell.
  for (const one of follows) {
    ok(one.follow.read === 'live',
      `${where}: ${one.id} bound a follow that is not a live subscription`);
  }
}

// The agent page is the one with a live tail on it, and the tail must be a
// filter rather than a slice of the record fetched once and called *now*.
{
  const composition = await COMPOSITIONS.agent({}, reads, OWNER);
  const { model, follows } = await bindHere(composition, reads, CATALOG_ASSET);
  const tail = composition.components.find((one) => one.component === 'LiveTail');
  ok(Boolean(tail), 'the agent page composed no live tail');
  ok(follows.some((one) => one.id === tail.id),
    'the live tail bound no subscription for the shell to follow');
  ok(!('events' in (model[tail.id] || {})),
    'the live tail was filled with events server-side; a tail fetched once is '
    + 'one moment called now');
}

// Every component the four pages use, named, so a reader of this output can
// see which part of the catalog the migration actually exercises.
const used = new Set();
for (const [route, args] of ROUTES) {
  const composition = await COMPOSITIONS[route](args, reads, OWNER);
  for (const one of composition.components) used.add(one.component);
}

// THE TWO BINDERS AGREE, SLOT BY SLOT AND KEY BY KEY.
//
// **The catalog says what a slot is CALLED; nothing said what is inside one.**
// `binds` caught a page binder inventing a slot name and let the mcp page's
// two binders disagree about the rows anyway: `vista/chat/binding.py` handed
// the widget whole `resolve` bodies, where the address lives under `identity`,
// while the page handed it rows with an `address` -- so the one widget that
// draws both drew a server's address on the page and a link to
// `#/thing/undefined` in the chat, with both suites green. The server binder's
// own answer is handed in as a file by `tests/test_core_compositions.py`, and
// the shapes are compared here rather than described in either language.
if (process.argv[3]) {
  const THERE = JSON.parse(readFileSync(process.argv[3], 'utf-8'));

  /** A value's keys, recursively, and nothing of what it holds.
   *
   *  Only the KEYS are compared, never the leaf values or their types: the
   *  two binders read two different records here, so a count one of them has
   *  and the other has not is a different record, not a different contract.
   *  What must match is the set of places a widget can read from. */
  const keysOf = (value, path = '') => {
    if (Array.isArray(value)) return value.length ? keysOf(value[0], `${path}[]`) : [];
    if (value && typeof value === 'object') {
      return Object.keys(value).sort().flatMap((k) =>
        [`${path}.${k}`, ...keysOf(value[k], `${path}.${k}`)]);
    }
    return [];
  };

  for (const [id, slots] of Object.entries(THERE)) {
    const component = slots.__component;
    const fill = BOUND_HERE[component];
    ok(typeof fill === 'function',
      `the chat binds ${component} and the page binder cannot fill it`);
    if (!fill) continue;
    const here = await fill(reads, slots.__properties || {});
    for (const slot of Object.keys(slots)) {
      if (slot.startsWith('__')) continue;
      ok(slot in here,
        `${component} · ${id}: the chat binder writes ${JSON.stringify(slot)} `
        + `and the page binder writes ${Object.keys(here).join(', ') || 'nothing'}`);
      if (!(slot in here)) continue;
      const mine = keysOf(here[slot]).join('\n');
      const theirs = keysOf(slots[slot]).join('\n');
      ok(mine === theirs,
        `${component} · ${id}: the two binders disagree about what is inside `
        + `${JSON.stringify(slot)}. One widget reads both, so one of the two `
        + 'screens is drawing a field nobody filled.',
        `  the page binds:\n    ${mine.replace(/\n/g, '\n    ')}\n`
        + `  the chat binds:\n    ${theirs.replace(/\n/g, '\n    ')}`);
    }
  }
}

if (failures.length) {
  console.error(`${failures.length} of ${checks} checks failed:\n`);
  for (const said of failures) console.error(`  - ${said}\n`);
  process.exit(1);
}
console.log(`${checks} checks passed over ${ROUTES.length} routes`);
console.log(`components used by the four pages: ${[...used].sort().join(', ')}`);
console.log(`catalog entries not used by any page: ${
  Object.keys(CATALOG).filter((n) => !used.has(n)).sort().join(', ') || 'none'}`);
console.log(`reads asked: ${JSON.stringify(asked)}`);

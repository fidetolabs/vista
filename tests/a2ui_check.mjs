/* The renderer, exercised end to end against a fake document.
 *
 * **The acceptance of T-02 is that a stream of messages becomes the right DOM**,
 * and the only honest way to check that is to run the real renderer over the
 * real catalog and look at what came out. So this script builds the smallest
 * `document` the parts need -- createElement, createElementNS, append,
 * textContent -- and asserts on the tree, node for node.
 *
 * Two things it is deliberately strict about:
 *
 * 1. **A child may arrive before its parent.** The components are sent in two
 *    batches, children first, which is what a progressive stream looks like.
 *    A renderer holding a nested tree cannot do this at all.
 * 2. **Nothing fetches.** `fetch` is replaced by a function that throws for the
 *    whole of the render. A widget that reached for the network would fail here
 *    rather than in front of a reader, because the product's one guarantee is
 *    that every value on screen was bound by Vista, server-side.
 *
 * Run it directly -- `node tests/a2ui_check.mjs` -- or through pytest, which
 * hands it the catalog as a file so the check and the server are reading the
 * same list of what exists.
 */

import { execFileSync } from 'node:child_process';
import { readFileSync } from 'node:fs';

// ----------------------------------------------------- the fake document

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
    return this.ownText + this.children.map((k) => (k.nodeType === 3 ? k.data : k.textContent)).join('');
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

const tagged = (root, tag) => [...walk(root)].filter((n) => n.tagName === tag);

const textOf = (node) => (node ? node.textContent : '');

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

const says = (node, needle, said) => ok(textOf(node).includes(needle),
  said || `expected the surface to say ${JSON.stringify(needle)}`, sketch(node));

const saysNot = (node, needle, said) => ok(!textOf(node).includes(needle),
  said || `the surface must not say ${JSON.stringify(needle)}`, sketch(node));

// ------------------------------------------------------------ the catalog
//
// One source of truth for what exists: the catalog the server generates. A
// fixture copy here is exactly the disagreement the catalog was built to stop.

function readCatalog() {
  const given = process.argv[2];
  if (given) return JSON.parse(readFileSync(given, 'utf-8'));
  const said = execFileSync('uv', ['run', 'python', '-c',
    'from vista.core import catalog; print(catalog.as_json())'], { encoding: 'utf-8' });
  return JSON.parse(said);
}

const catalogAsset = readCatalog();

// The renderer and the widgets are imported AFTER the fake document is in
// place, because a module body may touch it on evaluation.
const { Renderer } = await import('../src/vista/static/core/a2ui.js');
const { WIDGETS } = await import('../src/vista/static/core/widgets.js');

// ------------------------------------- the catalog keeps its promise

for (const name of Object.keys(catalogAsset.catalog)) {
  ok(typeof WIDGETS[name] === 'function',
    `the catalog advertises ${name} and nothing can draw it`);
}
for (const name of Object.keys(WIDGETS)) {
  ok(name in catalogAsset.catalog,
    `${name} is drawn by the renderer and advertised by nobody, so no agent can ask for it`);
}

// -------------------------------------------- a surface, arriving in pieces

const host = new Node('div', null);
const render = new Renderer({ catalog: catalogAsset, host });

// Nothing in here may reach the network, and this is how that is enforced
// rather than claimed.
const realFetch = globalThis.fetch;
globalThis.fetch = () => { throw new Error('a widget tried to fetch'); };

render.handle({ type: 'createSurface', surfaceId: 's1', root: 'root' });
ok(render.surface('s1') !== null, 'createSurface made no surface');
ok(host.children.length === 1, 'the surface was not appended to its host');

// BATCH ONE: the children, before the parent that names them.
render.handle({
  type: 'updateComponents',
  surfaceId: 's1',
  components: [
    { id: 'note1', component: 'Note',
      properties: { text: 'the rank flipped twice this year' } },
    { id: 'thing1', component: 'Thing',
      properties: { address: 'two:table/check/metrics.pe', relations: true } },
  ],
});

const surface = render.surface('s1');
ok(classed(surface.node, 'awaiting').length === 1,
  'a surface whose root has not arrived must say so, not render empty',
  sketch(surface.node));
says(surface.node, 'root', 'the awaiting placeholder must name the id it waits for');

// BATCH TWO: the parent. The surface now has a root and draws the whole of it.
render.handle({
  type: 'updateComponents',
  surfaceId: 's1',
  components: [
    { id: 'root', component: 'Column', children: ['note1', 'thing1'] },
  ],
});

ok(classed(surface.node, 'awaiting').length === 0,
  'the parent arrived and the placeholder should be gone', sketch(surface.node));
const column = classed(surface.node, 'wcolumn')[0];
ok(Boolean(column), 'the root Column did not render', sketch(surface.node));
ok(column.children.length === 2,
  `the Column named two children and drew ${column && column.children.length}`,
  sketch(surface.node));
ok(classed(column, 'note').length === 1, 'the agent’s words did not render as prose');
says(column, 'the rank flipped twice this year');
// The order is the ORDER THE PARENT NAMED, not the order the messages arrived:
// the arrangement belongs to the agent, and the stream is just transport.
ok(column.children[0].className === 'note',
  'the children were drawn in arrival order rather than in the order named',
  sketch(column));

// A bound value has not arrived yet, so the widget shows its PATH. A dash or a
// zero here would read as something the record said.
const panelBefore = classed(column, 'panel')[0];
says(panelBefore, 'thing1/thing',
  'an unbound widget must show the binding path, not a placeholder that looks like data');
saysNot(panelBefore, '—', 'a dash in an unbound widget reads as a stated value');

// --------------------------------------------------------- the data model

render.handle({
  type: 'updateDataModel',
  surfaceId: 's1',
  contents: {
    thing1: { thing: {
      identity: 'two:table/check/metrics.pe',
      kind: 'table',
      title: 'price to earnings',
      owner: 'two',
      status: 'finished',
      known: true,
      relations: [{ edge: 'feeds', direction: 'out', kind: 'metric',
                    address: 'two:metric/check/pe', title: null }],
      attributes: { said_by: 'two', values: { rows: 482, stage: 'metrics' } },
    } },
  },
});

const bound = classed(surface.node, 'panel')[0];
says(bound, 'two:table/check/metrics.pe', 'the bound widget lost its address');
says(bound, 'price to earnings', 'the owner’s own title is the short name');
says(bound, '482', 'the value Vista bound did not reach the screen');
says(bound, 'feeds', 'relations were asked for and not drawn');
saysNot(surface.node, 'thing1/thing',
  'the value arrived and the placeholder path should be gone');
ok(surface.refusals.length === 0,
  `a clean surface refused something: ${JSON.stringify(surface.refusals)}`);

// ------------------------------------------------ one example per entry
//
// Every advertised component is composed once with the properties it declares
// required, and must come back as a node -- an advertised widget that throws
// the first time it is asked for is the promise the catalog cannot keep.

const example = {
  address: 'two:table/check/metrics.pe',
  addresses: ['two:table/check/metrics.pe'],
  text: 'what the agent made of it',
  number: 2,
  flag: true,
  fields: ['date', 'value'],
};

for (const [name, entry] of Object.entries(catalogAsset.catalog)) {
  const properties = {};
  for (const [prop, spec] of Object.entries(entry.properties || {})) {
    if (spec.required) properties[prop] = example[spec.type];
  }
  const one = new Renderer({ catalog: catalogAsset, host: new Node('div', null) });
  one.handle({ type: 'createSurface', surfaceId: 'e', root: name });
  one.handle({ type: 'updateComponents', surfaceId: 'e',
               components: [{ id: name, component: name, properties, children: [] }] });
  const drawn = one.surface('e').node;
  ok(one.surface('e').refusals.length === 0,
    `${name} composed from its own catalog entry was refused: `
    + JSON.stringify(one.surface('e').refusals));
  ok(classed(drawn, 'refused').length === 0, `${name} rendered a refusal`, sketch(drawn));
  ok(drawn.children.length === 1, `${name} drew nothing`, sketch(drawn));
}

// A lineage with a real graph, because `graphSvg` and the hop walk are the two
// parts with arithmetic in them and an empty graph never reaches either.
const drawnGraph = new Renderer({ catalog: catalogAsset, host: new Node('div', null) });
drawnGraph.handle({ type: 'createSurface', surfaceId: 'g', root: 'l1' });
drawnGraph.handle({ type: 'updateComponents', surfaceId: 'g', components: [
  { id: 'l1', component: 'Lineage',
    properties: { address: 'two:table/check/metrics.pe', depth: 2 } }] });
drawnGraph.handle({ type: 'updateDataModel', surfaceId: 'g', contents: {
  l1: { graph: {
    nodes: [{ address: 'two:table/check/metrics.pe', kind: 'table', owner: 'two', fields: {} },
            { address: 'two:metric/check/pe', kind: 'metric', owner: 'two',
              fields: { title: 'pe' } }],
    edges: [{ src: 'two:table/check/metrics.pe', dst: 'two:metric/check/pe', edge: 'feeds' }],
  } } } });
const lineage = drawnGraph.surface('g').node;
ok(classed(lineage, 'graphwrap').length === 1, 'the lineage drew no graph', sketch(lineage));
says(lineage, 'one hop away', 'the lineage drew no walk beside the picture');

// --------------------------------------------------------- the refusals

render.handle({
  type: 'updateComponents',
  surfaceId: 's1',
  components: [
    { id: 'bad1', component: 'PieOfEverything', properties: {} },
  ],
});
const refusedComponent = surface.refusals.find((r) => r.what.includes('PieOfEverything'));
ok(Boolean(refusedComponent), 'a component the catalog never advertised was accepted');
ok(refusedComponent && refusedComponent.said.includes('PieOfEverything'),
  'the refusal does not name what was asked for');
ok(refusedComponent && refusedComponent.said.includes('Thing'),
  'the refusal does not say what exists, so the agent can only guess again');
ok(classed(surface.node, 'refused').length >= 1,
  'the refusal was recorded and not shown; a reader cannot see an absence',
  sketch(surface.node));

render.handle({
  type: 'updateComponents',
  surfaceId: 's1',
  components: [
    { id: 'bad2', component: 'Thing',
      properties: { address: 'two:table/check/metrics.pe', colour: 'red' } },
  ],
});
const refusedProperty = surface.refusals.find((r) => r.said.includes('colour'));
ok(Boolean(refusedProperty), 'an invented property was rendered rather than refused');
ok(refusedProperty && refusedProperty.said.includes('address'),
  'a property refusal must list the properties the component does take');

render.handle({ type: 'updateComponents', surfaceId: 's1',
                components: [{ id: 'bad3', component: 'Thing', properties: {} }] });
ok(surface.refusals.some((r) => r.said.includes('the thing to show')),
  'a missing required property must be refused by name and with its meaning');

// A refused component keeps its PLACE: the parent still names the id, and the
// reader must find the reason there rather than a gap.
render.handle({ type: 'updateComponents', surfaceId: 's1', components: [
  { id: 'root', component: 'Column', children: ['note1', 'thing1', 'bad1'] }] });
const redrawn = classed(surface.node, 'wcolumn')[0];
ok(redrawn.children.length === 3, 'a refused child was dropped out of its parent',
  sketch(surface.node));
says(redrawn.children[2], 'PieOfEverything',
  'the refused child must say what was asked for, in its own place');

// An unknown message type is reported on the surface it named.
render.handle({ type: 'beginRendering', surfaceId: 's1' });
ok(surface.refusals.some((r) => r.said.includes('beginRendering')),
  'an unknown message type was silently dropped');
says(surface.node, 'createSurface',
  'the report of an unknown message must say which messages are handled');

// An unknown message naming no surface still lands somewhere a reader looks.
render.handle({ type: 'somethingElse' });
ok(classed(host, 'refused').length >= 1,
  'an unknown message with no surface vanished entirely', sketch(host));

// ------------------------------------------------------------- deletion

render.handle({ type: 'deleteSurface', surfaceId: 's1' });
ok(render.surface('s1') === null, 'deleteSurface left the surface behind');
ok(!host.children.includes(surface.node), 'deleteSurface left the surface’s node on screen');

// A message for a surface that is gone is not an error and not a render.
ok(render.handle({ type: 'updateDataModel', surfaceId: 's1', data: {} }) === null,
   'a data model for a deleted surface was accepted');

// -------------------------------------------- the one-key envelope form

const envelope = new Renderer({ catalog: catalogAsset, host: new Node('div', null) });
envelope.handle({ createSurface: { surfaceId: 'w', root: 'n' } });
envelope.handle({ updateComponents: { surfaceId: 'w', components: [
  { id: 'n', component: 'Note', properties: { text: 'both wire forms render' } }] } });
says(envelope.surface('w').node, 'both wire forms render',
  'a one-key envelope message was not understood');

globalThis.fetch = realFetch;

// ------------------------------------------------------------------ out

if (failures.length) {
  console.error(`${failures.length} of ${checks} checks failed:\n`);
  for (const said of failures) console.error(`  - ${said}\n`);
  process.exit(1);
}
console.log(`a2ui renderer: ${checks} checks passed over `
  + `${Object.keys(catalogAsset.catalog).length} catalog entries`);
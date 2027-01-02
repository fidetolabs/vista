/* The chat shell's own logic, exercised against a fake document.
 *
 * The shell is three claims and this script is those three claims, read back
 * out of the DOM the real module produced:
 *
 * 1. **A call is on screen before the answer is** (T-10). The row and the
 *    surface each carry the beat they arrived on, so the ordering is a number
 *    a test can compare rather than a thing a human thought they saw.
 * 2. **A past turn replays from what was stored** (T-06), with `fetch` replaced
 *    by a function that throws for the whole of the render -- the honest form
 *    of "no fetch and no model", enforced rather than asserted.
 * 3. **Prose is not evidence.** The agent's sentences render as plain text with
 *    no panel and no address; a widget renders in a panel with its address and
 *    a link to its live view. The two must be distinguishable by shape.
 *
 * Run it directly -- `node tests/chat_shell_check.mjs` -- or through pytest,
 * which hands it the catalog as a file so this check and the server are
 * reading one list of what exists.
 */

import { execFileSync } from 'node:child_process';
import { readFileSync } from 'node:fs';

// Statically and first: the module under check touches `document` when it is
// evaluated, so the fake has to be installed before it is imported.
import { Node, classed, harness, sketch, textOf } from './fake_document.mjs';

const { ok, says, saysNot, report } = harness();

function readCatalog() {
  const given = process.argv[2];
  if (given) return JSON.parse(readFileSync(given, 'utf-8'));
  const said = execFileSync('uv', ['run', 'python', '-c',
    'from vista.core import catalog; print(catalog.as_json())'], { encoding: 'utf-8' });
  return JSON.parse(said);
}

const catalogAsset = readCatalog();

const shell = await import('../src/vista/static/chat/chat.js');
const { WIDGETS } = await import('../src/vista/static/core/widgets.js');
const { Renderer } = await import('../src/vista/static/core/a2ui.js');
const parts = await import('../src/vista/static/core/parts.js');

const API = 'http://127.0.0.1:8771';
const ADDRESS = 'qanat:metric/apple-run/gross_margin';

// Nothing in this file may reach the network. The shell's whole safety claim
// is that a value on screen was bound by Vista before the browser saw it.
const realFetch = globalThis.fetch;
globalThis.fetch = () => { throw new Error('the shell tried to fetch'); };

// ------------------------------------------------- the module did not boot

ok(globalThis.vistaChat === undefined,
  'importing the shell started a shell against a fake document');

// ------------------------------------------------------- the live link

ok(shell.liveHref(API, ADDRESS) === `${API}/#/thing/${ADDRESS}`,
  `the live view must be the pages' own route: got ${shell.liveHref(API, ADDRESS)}`);
ok(shell.liveHref('http://127.0.0.1:8771/', ADDRESS)
   === `${API}/#/thing/${ADDRESS}`, 'a trailing slash made a double slash');

const dressed = shell.withLiveViews(WIDGETS, API);
ok(Object.keys(dressed).length === Object.keys(WIDGETS).length,
  'wrapping the widgets lost one');
ok(Object.keys(dressed).every((name) => name in catalogAsset.catalog),
  'the shell draws a widget the catalog does not advertise');

// ---------------------------------------------- a turn, as it arrives

const view = shell.turnFrame('why did the margin move');
ok(view.node.getAttribute('data-frozen') === 'no',
  'a turn being answered now must not claim to be history');
// The DOM order is the reading order: asked, what it did, what it said, the
// evidence. A reader scanning down reads the work before the conclusion.
ok(view.node.children.map((n) => n.className).join(' ')
   === 'chat-asked chat-work chat-prose chat-surface',
  `the turn is laid out ${view.node.children.map((n) => n.className).join(' ')}`);

const render = shell.rendererFor(catalogAsset, API, view);

// This is the sequence the stream delivers, in the order it delivers it.
view.work.append(shell.callRowOf({ id: 't1', name: 'Bash',
  input: { command: `curl -s ${API}/api/search?kind=metric` } }));
shell.answerCall(view.work, { id: 't1', ok: true,
  said: `{"found": [{"address": "${ADDRESS}"}]}` });
view.work.append(shell.callRowOf({ id: 't2', name: 'Bash',
  input: { command: `curl -s ${API}/api/resolve/${ADDRESS}` } }));
view.prose.append(shell.proseOf('One metric, and where it came from.'));
render.handle({ createSurface: { surfaceId: 'sess:1', root: 'root' } });
render.handle({ updateComponents: { surfaceId: 'sess:1', components: [
  { id: 'root', component: 'Column', children: ['note', 'm'] },
  { id: 'note', component: 'Note', properties: { text: 'keyed to one filing' } },
  { id: 'm', component: 'Thing', properties: { address: ADDRESS } },
] } });

const rows = classed(view.work, 'work-row');
ok(rows.length === 2, `two calls were made and ${rows.length} rows drew`,
  sketch(view.work));
says(rows[0], 'Bash', 'a call row must name the word the provider used');
says(rows[0], 'api/search', 'a call row must say what went in');
ok(rows[0].className.includes('ok'),
  'a call that answered must say so on the row that made it', sketch(rows[0]));
ok(rows[1].className.includes('running'),
  'a call still in flight must not look finished');

// **The ordering, which is the whole of T-10.**
const surfaceNode = view.surface.children[0];
ok(Boolean(surfaceNode), 'the surface did not render', sketch(view.node));
const firstCallBeat = Number(rows[0].getAttribute('data-beat'));
const surfaceBeat = Number(surfaceNode.getAttribute('data-beat'));
ok(firstCallBeat < surfaceBeat,
  `the call row arrived on beat ${firstCallBeat} and the surface on `
  + `${surfaceBeat}; a reader handed the answer first is reading a transcript`);
// And in the DOM too: the work is above the evidence, not beside it.
ok(view.node.children.indexOf(view.work) < view.node.children.indexOf(view.surface),
  'the work was drawn below the answer it produced');

// ------------------------------------------ prose is not evidence

const prose = classed(view.node, 'said');
ok(prose.length === 1, 'the agent’s sentence did not render as prose');
ok(classed(prose[0], 'panel').length === 0,
  'commentary was drawn in a panel, where it reads as a reading');
ok(prose[0].parent === view.prose,
  'commentary was drawn inside the evidence rather than beside it');
const note = classed(view.surface, 'note');
ok(note.length === 1 && classed(note[0], 'panel').length === 0,
  'a Note is the agent’s own words and must carry no panel either');

// A widget, by contrast, is a panel with an address and a way to the live view.
const panels = classed(view.surface, 'panel');
ok(panels.length === 1, `one widget was composed and ${panels.length} panels drew`,
  sketch(view.surface));
const widget = classed(view.surface, 'livelink')[0];
ok(Boolean(widget), 'a widget holding an address carries no link to its live view',
  sketch(view.surface));
// **One way to a thing, and it stays in this app.** There was a second link
// out to the standalone page for a day; it was removed on the author's word
// once this app held every screen, because a door to a copy of what you are
// already looking at is furniture.
const anchor = classed(view.surface, 'diglink-a')[0];
ok(Boolean(anchor) && anchor.getAttribute('href').includes(ADDRESS),
  `the dig link points at ${anchor && anchor.getAttribute('href')}`);
ok(classed(view.surface, 'livelink-a').length === 0,
  'a widget still advertises the other process');
// The container and the note hold no address, so there is nothing for them to
// be a live view OF, and they get no link.
ok(classed(view.surface, 'livelink').length === 1,
  'a container or a note was given a live link to nothing');

// ------------------------------------------------------- the data model

render.handle({ updateDataModel: { surfaceId: 'sess:1', contents: { m: { thing: {
  identity: ADDRESS, kind: 'metric', title: 'gross margin', owner: 'qanat',
  status: 'finished', known: true, relations: [],
  attributes: { said_by: 'qanat', values: { value: 46.213, project: 'apple-run' } },
} } } } });
says(view.surface, '46.213', 'the value Vista bound did not reach the screen');
saysNot(view.surface, 'm/thing', 'the value arrived and the path should be gone');

// --------------------------------------------------- frozen replay

// The stored turn, exactly as `GET /chat/sessions/<id>` hands it over.
const stored = {
  seq: 1,
  asked: 'why did the margin move',
  at: '2026-12-31T04:00:00+00:00',
  messages: [
    { createSurface: { surfaceId: 'sess:1', root: 'root' } },
    { updateComponents: { surfaceId: 'sess:1', components: [
      { id: 'root', component: 'Column', children: ['note', 'm'] },
      { id: 'note', component: 'Note', properties: { text: 'keyed to one filing' } },
      { id: 'm', component: 'Thing', properties: { address: ADDRESS } },
    ] } },
  ],
  data: { m: { thing: {
    identity: ADDRESS, kind: 'metric', title: 'gross margin', owner: 'qanat',
    status: 'finished', known: true, relations: [],
    attributes: { said_by: 'qanat', values: { value: 46.213 } },
  }, bound_by: ['resolve'] } },
  about: {
    surface: 'sess:1',
    calls: [{ name: 'Bash', input: { command: 'curl -s /api/search?kind=metric' } }],
    said: ['One metric, and where it came from.'],
    refusals: [],
  },
};

const replayed = shell.replayTurn(catalogAsset, API, stored);
ok(replayed.view.node.getAttribute('data-frozen') === 'yes',
  'a replayed turn must say it is history');
says(replayed.view.node, '46.213',
  'a replayed turn must render the value it was first bound to');
says(replayed.view.node, 'gross margin', 'the stored title did not replay');
says(replayed.view.work, 'api/search',
  'a replayed turn must show the calls that produced it');
says(replayed.view.prose, 'One metric',
  'the agent’s own words were not kept with the turn');
says(replayed.view.node, 'as it was answered',
  'a frozen turn must say that its values are of its own moment');
ok(classed(replayed.view.node, 'diglink-a')[0].getAttribute('href').includes(ADDRESS),
  'a widget in a replayed turn carries no way to open the thing beside it');
ok(replayed.render.refusals.length === 0,
  `replaying a stored turn refused something: `
  + JSON.stringify(replayed.render.refusals));

// Replay with the structure stored and the data model carried only in `data`
// -- the case where the binding message never made it into the messages. The
// stored model is applied regardless, which is what keeps the freeze a freeze.
const structureOnly = shell.replayTurn(catalogAsset, API,
  { ...stored, messages: stored.messages, data: stored.data });
says(structureOnly.view.node, '46.213',
  'the stored data model must be applied, not merely carried');

// ------------------------------------------------------------ the stream

const frame = (name, body) => `event: ${name}\ndata: ${JSON.stringify(body)}\n\n`;
const whole = shell.parseFrames(
  frame('tool', { kind: 'tool', id: 't1', name: 'Bash' })
  + frame('surface', { kind: 'surface', message: {} }));
ok(whole.frames.length === 2, 'two frames arrived and the shell read '
  + `${whole.frames.length}`);
ok(whole.frames[0].name === 'tool' && whole.frames[1].name === 'surface',
  'the frames came back out of order');
ok(whole.rest === '', `the shell kept ${JSON.stringify(whole.rest)} as a tail`);

// Half a frame is the case that breaks a naive reader: it must be held, not
// parsed and not dropped.
const half = shell.parseFrames('event: tool\ndata: {"id": "t1"');
ok(half.frames.length === 0 && half.rest.includes('t1'),
  'half a frame was read as a whole one');
const rest = shell.parseFrames(`${half.rest}}\n\n`);
ok(rest.frames.length === 1 && rest.frames[0].data.id === 't1',
  'a frame split across two reads never arrived');

const broken = shell.parseFrames('event: tool\ndata: {not json}\n\n');
ok(broken.frames.length === 1 && broken.frames[0].name === 'broken',
  'a frame that is not JSON was silently dropped; a silent stream is the '
  + 'failure nobody can debug');

// ------------------------------------------------- a preview is not a transcript
//
// `--include-partial-messages` streams the composition too: the agent writes
// its fenced block as text. A preview that printed it raw would put the JSON
// that makes a widget on screen beside the widget.
ok(shell.previewOf('One metric.\n\n```a2ui\n[{"createSurface": {}}]\n```')
   === 'One metric.\n\n',
  'the preview showed the composition as well as the sentence');
ok(shell.previewOf('still thinking') === 'still thinking',
  'a preview with no fence in it must come through whole');

// --------------------------------------------------------- what it called
ok(shell.calledSaid({ input: { command: 'x'.repeat(400) } }).endsWith('…'),
  'a very long call must be trimmed rather than allowed to push the turn wide');
ok(shell.calledSaid({ name: 'SomeToolNobodyHasWrittenYet', input: 'read it' })
   === 'read it',
  'the shell must pass a provider’s own word through rather than branch on it');
ok(shell.calledSaid({ name: 'Bash' }) === '',
  'a call nobody stated an input for must say nothing, not "{}"');

// --------------------------------------------------------- the thread list

ok(shell.threadOf('#/thread/abc-123') === 'abc-123', 'the thread route did not read');
ok(shell.threadOf('#/') === null, 'an empty hash is a new thread, not a thread');
const row = shell.threadRow(
  { id: 'abc', title: 'why did the margin move', turns: 2 }, 'abc');
ok(row.getAttribute('href') === '#/thread/abc',
  'a thread in the list must be a link, so reopening one is a place');
ok(row.className.includes('on'), 'the open thread is not marked as open');
says(row, '2 turns', 'a thread must say how much is in it');
ok(!shell.threadRow({ id: 'x', title: 't', turns: 1 }, 'abc').className.includes('on'),
  'a thread that is not open was marked open');
says(shell.threadRow({ id: 'x', title: 't', turns: 1 }, 'abc'), '1 turn',
  'one turn must not be called "1 turns"');

// ------------------------------------------------- one app, five places
//
// The route is the navigation of the whole product now: threads, boards, the
// four pages and any address, plus the thing a reader has open BESIDE any of
// them. Each claim below is one sentence of that.

const PLACES = [
  ['#/', 'new', null, null],
  ['#/thread/abc-123', 'thread', 'abc-123', null],
  ['#/dashboard/custom', 'dashboard', 'custom', null],
  ['#/saved', 'saved', null, null],
  ['#/saved/b1', 'saved', 'b1', null],
  ['#/dashboard/agent', 'dashboard', 'agent', null],
  [`#/thing/${ADDRESS}`, 'thing', ADDRESS, null],
  [`#/thread/abc-123?open=${ADDRESS}`, 'thread', 'abc-123', ADDRESS],
  [`#/dashboard/mcp?open=${ADDRESS}`, 'dashboard', 'mcp', ADDRESS],
  [`#/saved/b1?open=${ADDRESS}`, 'saved', 'b1', ADDRESS],
  // **The older names still answer.** Links to them exist in the estate, and
  // a route is an identity rather than a label -- renaming the screens must
  // not break a bookmark somebody already made.
  ['#/board/b1', 'saved', 'b1', null],
  ['#/page/agent', 'dashboard', 'agent', null],
];
for (const [hash, kind, id, open] of PLACES) {
  const at = shell.routeOf(hash);
  ok(at.kind === kind && at.id === id,
    `${hash} reads as ${at.kind}/${at.id} and not ${kind}/${id}`);
  ok(at.open === open,
    `${hash} has ${JSON.stringify(at.open)} open rather than ${JSON.stringify(open)}`);
}

// **The address is carried whole, through the route and back out of it.** It
// holds a colon and slashes; a reader of the hash that split on either would
// open a panel about something that does not exist.
{
  const at = shell.routeOf(`#/thread/abc?open=${ADDRESS}`);
  ok(at.open === ADDRESS, `the open address came back as ${at.open}`);
  ok(shell.hrefOf(at) === '#/thread/abc',
    `closing the panel would go to ${shell.hrefOf(at)} instead of the thread`);
  ok(shell.openHref({ kind: 'thread', id: 'abc' }, ADDRESS)
     === `#/thread/abc?open=${ADDRESS}`,
    'the panel is not in the hash, so it could not be linked to');
  // A page opened ON a subject: the name is the first segment and the rest is
  // the subject, handed on whole.
  const deep = shell.routeOf(`#/dashboard/financials/${ADDRESS}`);
  ok(deep.kind === 'dashboard' && deep.id === 'financials'
     && deep.args.address === ADDRESS,
    `a page on a subject read as ${JSON.stringify(deep)}`);
}

// And the two older readers agree with it, because there is one reader.
ok(shell.savedOf('#/saved/b1') === 'b1', 'the saved route did not read');
ok(shell.savedOf('#/thread/abc') === null, 'a thread was read as a saved board');
ok(shell.threadOf(`#/thread/abc?open=${ADDRESS}`) === 'abc',
  'a thread with a panel open stopped being that thread');

// -------------------------------------- the live view opens BESIDE the thread

{
  const here = { kind: 'thread', id: 'abc-123' };
  const beside = shell.withLiveViews(WIDGETS, API, { at: here });
  const view2 = shell.turnFrame('what is this');
  const render2 = new Renderer({ catalog: catalogAsset, widgets: beside,
                                 host: { append: (n) => view2.surface.append(n) } });
  render2.handle({ createSurface: { surfaceId: 's:1', root: 'root' } });
  render2.handle({ updateComponents: { surfaceId: 's:1', components: [
    { id: 'root', component: 'Column', children: ['m'] },
    { id: 'm', component: 'Thing', properties: { address: ADDRESS } },
  ] } });
  const dig = classed(view2.surface, 'diglink-a')[0];
  ok(Boolean(dig), 'a widget offers no way to dig into its thing',
    sketch(view2.surface));
  ok(dig.getAttribute('href') === `#/thread/abc-123?open=${ADDRESS}`,
    `the live view points at ${dig.getAttribute('href')}; it must open the `
    + 'thing beside THIS thread, at a hash a reader can send to somebody');
  ok(dig.getAttribute('target') === undefined,
    'the live view opened a new tab; the whole point is that it does not leave');
  // And there is no second link out. One app holds every screen now, so a
  // door to a copy of what you are already looking at would be furniture.
  ok(classed(view2.surface, 'livelink-a').length === 0,
    'a widget still advertises the standalone page');

  // **Everything clicked INSIDE a widget opens beside the screen too.** The
  // main panel is for root screens; a row in a lineage or a call list is a
  // glance sideways, and swapping the screen for it costs the reader the
  // place they were reading from. One installed function decides it, so no
  // widget has to know which app it is drawn in.
  const far = 'qanat:filing/0000320193-24-000123';
  parts.addressesOpenAt((a) => shell.openHref(here, a));
  const inside = parts.addressLink(far, null);
  ok(inside.getAttribute('href') === `#/thread/abc-123?open=${far}`,
    `a row inside a widget points at ${inside.getAttribute('href')}`);
  // Including the ones drawn inside an SVG: a lineage node that writes its
  // own `#/thing/` href is a second opinion about where clicking goes, and
  // the reader meets it as the graph throwing them out of the screen.
  ok(parts.hrefFor(far) === `#/thread/abc-123?open=${far}`,
    'the one href builder every drawing shares does not answer for the shell');

  // The pages app has no beside, so with nothing installed it keeps its own
  // answer -- the standalone route.
  parts.addressesOpenAt(null);
  ok(parts.addressLink(far, null).getAttribute('href') === `#/thing/${far}`,
    'the default destination is no longer the standalone route');
  parts.addressesOpenAt((a) => shell.openHref(here, a));
  // One row of links per widget, and the container above it gets none: there
  // is no thing for a Column to be a view of.
  ok(classed(view2.surface, 'livelink').length === 1,
    'a container was given a link to nothing');
}

// ------------------------------------------------------- the rail's pages

ok(shell.PAGES.length === 4,
  `the rail lists ${shell.PAGES.length} pages and there are four`);
{
  const row = shell.pageRow('agent', 'agent');
  ok(row.getAttribute('href') === '#/dashboard/agent',
    'a page in the rail must be a link, so it is a place like a thread is');
  ok(row.className.includes('on'), 'the open page is not marked as open');
  ok(!shell.pageRow('mcp', 'agent').className.includes('on'),
    'a page that is not open was marked open');
  // The rail is the one navigation, so every page the pages app composes has a
  // row here. A page reachable only by typing a hash is a page nobody finds.
  for (const name of shell.PAGES) {
    ok(shell.pageRow(name, null).getAttribute('href') === `#/dashboard/${name}`,
      `${name} has no row in the rail`);
  }
  // **The reader's own dashboards are one of the dashboards.** They were a
  // section of their own for a day, which made a reader decide which list
  // their screen was in before they could open it.
  ok(shell.DASHBOARDS.includes('custom'),
    'custom is not in the rail with the other dashboards');
  ok(shell.DASHBOARDS.length === shell.PAGES.length + 1,
    'the rail gained or lost a dashboard');
  {
    const at = shell.routeOf('#/dashboard/custom/the-morning-run');
    ok(at.kind === 'dashboard' && at.id === 'custom'
       && at.args.address === 'the-morning-run',
      `one custom dashboard read as ${JSON.stringify(at)}`);
  }
}

// --------------------------------------- a custom dashboard is a LAYOUT
//
// The author's ruling: a tile moves when you drag it and resizes when you drag
// its top-right corner. The arithmetic of that is `grid.js` and is checked
// here, because a reflow nobody can check is a reflow that will put two
// widgets on top of each other on the one morning this is read on a train.

const grid = await import('../src/vista/static/chat/grid.js');

{
  // Clamping: a hand that went past the edge meant "as far as it goes".
  const wide = grid.clamp({ x: 11, y: 0, w: 9, h: 10 });
  ok(wide.w === 9 && wide.x === grid.COLUMNS - 9,
    `a tile dragged past the right edge landed at ${JSON.stringify(wide)}`);
  ok(grid.clamp({ x: 0, y: -3, w: 0, h: 0 }).y === 0,
    'a tile was allowed above the top of the board');
  ok(grid.clamp({ x: 0, y: 0, w: 1, h: 1 }).w === grid.MIN_W
     && grid.clamp({ x: 0, y: 0, w: 1, h: 1 }).h === grid.MIN_H,
    'a tile was allowed to shrink to something nothing can be read out of');

  // **The grip is the TOP-right corner**: the right edge and the TOP edge
  // follow the pointer, the bottom edge does not move. Dragging up grows the
  // tile upwards, which is why nothing in this file compacts vertically.
  const from = { x: 2, y: 4, w: 4, h: 8 };
  const cell = 50;
  const up = grid.resized(from, 0, -2 * (grid.ROW + grid.GAP), cell);
  ok(up.y === 2 && up.h === 10 && up.x === 2 && up.w === 4,
    `dragging the corner up gave ${JSON.stringify(up)}; the top edge must `
    + 'move and the bottom edge must not');
  const wider = grid.resized(from, 2 * (cell + grid.GAP), 0, cell);
  ok(wider.w === 6 && wider.x === 2 && wider.y === 4 && wider.h === 8,
    `dragging the corner right gave ${JSON.stringify(wider)}`);
  ok(grid.resized(from, 0, 99 * grid.ROW, cell).h === grid.MIN_H,
    'the top edge was dragged past the bottom edge');

  // Dragging the tile itself moves it and changes nothing about its size.
  const moved = grid.dragged(from, 3 * (cell + grid.GAP), grid.ROW + grid.GAP,
    cell);
  ok(moved.x === 5 && moved.y === 5 && moved.w === 4 && moved.h === 8,
    `dragging the tile gave ${JSON.stringify(moved)}`);
}

{
  // The reflow: what the reader dropped stays where he dropped it, and what it
  // landed on goes DOWN. Anything else reads as the board refusing the drag.
  const tiles = [
    { seq: 1, x: 0, y: 0, w: 6, h: 10 },
    { seq: 2, x: 6, y: 0, w: 6, h: 10 },
  ];
  const onTopOfTwo = grid.settle(
    [{ ...tiles[0], x: 6, y: 0 }, tiles[1]], 1);
  const one = onTopOfTwo.find((t) => t.seq === 1);
  const two = onTopOfTwo.find((t) => t.seq === 2);
  ok(one.x === 6 && one.y === 0,
    `the dragged tile ended at ${JSON.stringify(one)} instead of where it was `
    + 'dropped');
  ok(two.y === 10 && two.x === 6,
    `the tile under it went to ${JSON.stringify(two)} instead of straight down`);
  ok(!grid.overlaps(one, two), 'two tiles are on top of each other');
  // A board nobody is dragging is left exactly as it is -- opening a board
  // must not rearrange it.
  const opened = grid.settle(tiles, null);
  ok(JSON.stringify(opened) === JSON.stringify(tiles),
    `opening the board moved things: ${JSON.stringify(opened)}`);
}

{
  // The phone's order is the SAVED order: down the columns the reader left
  // them in. Handing back the pin order would throw away the only part of his
  // layout a 390px screen can honour.
  const order = grid.readingOrder([
    { seq: 9, x: 0, y: 12, w: 6, h: 6 },
    { seq: 3, x: 6, y: 0, w: 6, h: 6 },
    { seq: 7, x: 0, y: 0, w: 6, h: 6 },
  ]).map((t) => t.seq);
  ok(JSON.stringify(order) === '[7,3,9]',
    `the phone would read the board as ${JSON.stringify(order)}`);
}

{
  // The tile: everything the stacked version had, plus the two handles.
  const tile = shell.boardTile({
    pin: 12, surface: 'board:b:12', at: '2027-01-01T09:00:00+00:00',
    about: { asked: 'what has the run done' },
  }, { x: 6, y: 2, w: 4, h: 9 });
  ok(tile.node.getAttribute('data-pin') === '12',
    'a tile does not say which pin it is, so nothing can move it');
  ok(tile.node.getAttribute('style') === grid.styleOf({ x: 6, y: 2, w: 4, h: 9 }),
    `the tile was drawn at ${tile.node.getAttribute('style')}`);
  ok(tile.node.getAttribute('data-x') === '6'
     && tile.node.getAttribute('data-h') === '9',
    'the geometry is not readable off the element');
  says(tile.node, 'asked: what has the run done',
    'a tile lost the question it was pinned out of', sketch(tile.node));
  says(tile.node, 'pinned 2027-01-01T09:00:00+00:00',
    'a tile lost its "pinned when" note');
  ok(classed(tile.node, 'tile-grip').length === 1,
    'there is no corner to resize this tile by');
  ok(classed(tile.node, 'tile-x').length === 1,
    'there is no way to take this tile off the board');
  ok(tile.host.className.includes('chat-surface'),
    'the widget is not bound into a surface the renderer can draw into');

  // Moving is a geometry written onto the element the widget is ALREADY in:
  // nothing is re-bound and nothing is re-fetched.
  const was = tile.host;
  const entries = [{ seq: 12, node: tile.node, place: { x: 6, y: 2, w: 4, h: 9 },
                     host: tile.host }];
  shell.arrange(entries, 12);
  ok(entries[0].host === was,
    'moving a tile replaced the element its widget was bound into');
  ok(tile.node.getAttribute('data-order') === '0',
    'a tile carries no place in the phone\'s reading order');
}

// ------------------------------------------- what a reader says about a thread

{
  // Pinning and dropping are offered ON the row, and a press on either must
  // not also follow the row's own link -- that would drop a thread and open
  // it in the same gesture.
  const marks = [];
  const pinned = shell.threadRow({ id: 'p', title: 'the one I live in', turns: 9,
                                   pinned: true }, null, (s, said) => marks.push([s.id, said]));
  ok(classed(pinned, 'thread-unpinned').length === 1,
    'a pinned thread offers no way to unpin it');
  says(pinned, '★', 'a pinned thread is not marked in the rail');
  ok(pinned.className.includes('ontop'), 'a pinned thread carries no class');
  // The shared stylesheet lays `.pinned` out as a column -- it means a pinned
  // WIDGET there -- so a thread may not borrow the word.
  ok(!/\bpinned\b/.test(pinned.className),
    'a thread row took the shared `pinned` class and will be laid out as one');

  const plain = shell.threadRow({ id: 'q', title: 'asked once', turns: 1 }, null,
    (s, said) => marks.push([s.id, said]));
  const star = classed(plain, 'thread-pinned')[0];
  const drop = classed(plain, 'thread-dropped')[0];
  ok(Boolean(star) && Boolean(drop), 'a thread offers neither pin nor drop');
  let stopped = 0;
  const press = (node) => (node.listeners.click || []).forEach((fn) => fn({
    preventDefault: () => { stopped += 1; }, stopPropagation: () => { stopped += 1; },
  }));
  press(star);
  press(drop);
  ok(stopped === 4, 'a press on a mark also followed the row\'s own link');
  ok(JSON.stringify(marks) === JSON.stringify([['q', 'pinned'], ['q', 'dropped']]),
    `the row said ${JSON.stringify(marks)}`);

  // A row drawn with nobody listening is still a row: the rail must render
  // before the shell is wired, or a slow boot shows nothing at all.
  ok(classed(shell.threadRow({ id: 'r', title: 't', turns: 1 }, null),
             'thread-mark').length === 0,
    'a row with no listener drew marks that cannot do anything');
}

// ------------------------------------------- how wide a panel may be

{
  // **A sidebar as wide as the main column is not a sidebar.** The cap is
  // arithmetic so it can be checked without a browser, and the floor is what
  // keeps an address line readable.
  ok(shell.PANEL_MIN === 330, 'the narrowest a panel may be is not 330px');
  const cap = shell.panelCap(1440, 252);
  ok(cap < (1440 - 252) - cap,
    `a panel of ${cap}px is not narrower than the ${(1440 - 252) - cap}px beside it`);
  ok(shell.panelWidth(99999, 1440, 252) === cap,
    'dragging past the limit did not stop at the limit');
  ok(shell.panelWidth(10, 1440, 252) === shell.PANEL_MIN,
    'dragging past the floor did not stop at the floor');
  ok(shell.panelWidth(500, 1440, 252) === 500,
    'a width between the floor and the cap was not the reader\'s own number');
  // Even on a narrow desktop the floor wins over the cap rather than
  // collapsing the panel to nothing.
  ok(shell.panelCap(900, 252) >= shell.PANEL_MIN,
    'a narrow window produced a panel narrower than it may be');
}

ok(shell.PHONE === '(max-width:760px)',
  `the board arranges down to ${shell.PHONE}; the one breakpoint is 760px`);

// ------------------------------------------- the rail: folded, or drawn over
//
// The author's ruling: *"I wanna use this like other chat interfaces. At Left,
// chat history which i can fold"*. One rail, and what a press on it means is
// decided by how wide the screen is -- a fold on the desk, the drawer closing
// on a phone. None of that is reachable by a unit test of the markup, so the
// state machine is a function and this is it being driven.

{
  // **One attribute, three independent facts.** They were written one at a
  // time, so opening the right panel wrote `chat digging` over the whole
  // thing and closed a drawer nobody had closed.
  ok(shell.appClasses() === 'chat', `an undressed shell is "${shell.appClasses()}"`);
  ok(shell.appClasses({ digging: true }) === 'chat digging',
    'the right panel lost its class');
  ok(shell.appClasses({ digging: true, folded: true, drawer: true })
     === 'chat digging folded railopen',
    `three facts composed to "${shell.appClasses({ digging: true, folded: true, drawer: true })}"`);
  // `drawer` is the shared stylesheet's word for a bordered panel with rows in
  // it -- the same namespace a pinned THREAD once borrowed `pinned` from.
  ok(!/\bdrawer\b/.test(shell.appClasses({ drawer: true })),
    'the open rail took the shared `drawer` class and will be drawn as a panel');
}

{
  // The desk: the control on the rail folds it, and the choice is the
  // reader's own, so it goes to his browser and nowhere near the record.
  const seen = [];
  const kept = [];
  const nodes = { menu: new Node('button'), fold: new Node('button'),
                  scrim: new Node('div'), rail: new Node('aside') };
  const rail = shell.wireRail(nodes, { phone: () => false,
                                       dress: (how) => seen.push({ ...how }),
                                       remember: (f) => kept.push(f) });
  const press = (node, ev = {}) => (node.listeners.click || [])
    .forEach((fn) => fn({ preventDefault: () => {}, ...ev }));

  press(nodes.fold);
  ok(rail.state.folded === true, 'the rail would not fold');
  ok(JSON.stringify(kept) === '[true]',
    `the fold was remembered as ${JSON.stringify(kept)}; it is a reading `
    + 'preference and belongs in the reader\'s own browser');
  press(nodes.fold);
  ok(rail.state.folded === false, 'the rail would not come back');
  ok(JSON.stringify(kept) === '[true,false]', 'unfolding was not remembered');
  ok(seen.length === 2 && seen[0].folded === true,
    'folding did not say what is now true');
  // And the choice survives a reload because it is read back in: `start` is
  // the boot, not a third way of pressing the control.
  rail.start(true);
  ok(rail.state.folded === true && seen[seen.length - 1].folded === true,
    'a reader who folded the rail was shown it open again after a reload');
  // Folding is not opening a drawer. On the desk the rail is simply there.
  ok(rail.state.drawer === false, 'folding the rail opened a drawer as well');
}

{
  // The phone: one always-visible control opens the rail over the
  // conversation, and three things close it -- the control again, the reach
  // past it, and choosing somewhere to go.
  const nodes = { menu: new Node('button'), fold: new Node('button'),
                  scrim: new Node('div'), rail: new Node('aside') };
  const kept = [];
  const rail = shell.wireRail(nodes, { phone: () => true,
                                       remember: (f) => kept.push(f) });
  const press = (node, ev = {}) => (node.listeners.click || [])
    .forEach((fn) => fn({ preventDefault: () => {}, ...ev }));

  press(nodes.menu);
  ok(rail.state.drawer === true, 'the one control on a phone did not open the rail');
  press(nodes.menu);
  ok(rail.state.drawer === false, 'pressing it again did not put the rail away');

  press(nodes.menu);
  press(nodes.scrim);
  ok(rail.state.drawer === false,
    'reaching past the drawer did not close it; a cover a reader cannot '
    + 'dismiss is a trap');

  // **Choosing something closes it.** A link in the rail is a place; the
  // dashboards' summary is not, and opening that fold must not shut the
  // drawer it is inside.
  press(nodes.menu);
  press(nodes.rail, { target: { closest: () => new Node('a') } });
  ok(rail.state.drawer === false, 'choosing a thread left the list over it');
  press(nodes.menu);
  press(nodes.rail, { target: { closest: () => null } });
  ok(rail.state.drawer === true,
    'pressing the dashboards fold closed the drawer it is inside');

  // The rail's own control means the same thing on both screens -- put the
  // history out of the way -- so on a phone it closes the drawer and does NOT
  // fold anything: there is no column beside it to give the width to.
  press(nodes.fold);
  ok(rail.state.drawer === false && rail.state.folded === false,
    `the phone's rail control left ${JSON.stringify(rail.state)}`);
  ok(kept.length === 0,
    'closing a drawer on a phone wrote a desktop preference to the browser');
}

// ------------------------------------- the sheet closes back onto the screen
//
// On a phone the right panel is the whole screen, so the way out of it is the
// only way back. `hrefOf` is that way out, and it has to name the place the
// reader was -- including the subject a screen was opened ON, or closing a
// sheet over one of his own dashboards would land him on the index.
for (const [hash, back] of [
  [`#/thread/abc?open=${ADDRESS}`, '#/thread/abc'],
  [`#/dashboard/custom/the-morning-run?open=${ADDRESS}`,
   '#/dashboard/custom/the-morning-run'],
  [`#/dashboard/agent?open=${ADDRESS}`, '#/dashboard/agent'],
]) {
  const at = shell.routeOf(hash);
  ok(shell.hrefOf(at) === back,
    `closing the sheet over ${hash} goes to ${shell.hrefOf(at)}, not ${back}`);
}

// ------------------------------------------- the floors are stated ONCE
//
// A floor restated per component is a floor the next component forgets. The
// shell's own stylesheet is read back here: every width the chat decides
// anything at is the one breakpoint, said as `max-width:760px` or as the
// desk's side of it.

{
  const css = readFileSync(
    new URL('../src/vista/static/chat/chat.css', import.meta.url), 'utf-8');
  const widths = [...css.matchAll(/@media\s*\(([a-z-]+):\s*(\d+)px\)/g)]
    .map((m) => `${m[1]}:${m[2]}`);
  const odd = widths.filter((w) => w !== 'max-width:760' && w !== 'min-width:761');
  ok(odd.length === 0,
    `the chat decides things at ${JSON.stringify([...new Set(odd)])} as well as `
    + 'at 760px; one breakpoint, or the floors stop holding somewhere');
  ok(widths.includes('max-width:760'), 'the phone breakpoint went missing');
  // The drawer, the scrim and the two controls are the phone's whole
  // navigation, so they are in the stylesheet that draws the phone.
  for (const said of ['.chat.railopen .chat-rail', '.chat.railopen .chat-scrim',
                      '.chat-menu', '.chat.folded', 'dvh']) {
    ok(css.includes(said), `the stylesheet says nothing about ${said}`);
  }
  // A strip across the top is what this replaced, and what must not come back.
  ok(!/\.chat-threads\{display:flex;flex-direction:row/.test(css),
    'the thread list is a sideways strip again');

  // **And the floors are in ONE of those blocks: the last.** Stated three
  // times, the one that happens to be furthest down wins, which is how a 28px
  // row came back to a 390px screen with the floor sitting in the stylesheet
  // a hundred lines above it.
  const blocks = [];
  for (const m of css.matchAll(/@media[^{]*\{/g)) {
    let depth = 1;
    let i = m.index + m[0].length;
    const from = i;
    while (i < css.length && depth) {
      if (css[i] === '{') depth += 1;
      else if (css[i] === '}') depth -= 1;
      i += 1;
    }
    blocks.push({ head: m[0], body: css.slice(from, i - 1) });
  }
  const phones = blocks.filter((b) => b.head.includes('max-width:760px'));
  ok(phones.length >= 2, 'the phone lost its breakpoint blocks');
  for (const floor of ['font-size:11px', 'min-height:40px', 'min-height:44px']) {
    const held = phones.filter((b) => b.body.includes(floor));
    ok(held.length === 1 && held[0] === phones[phones.length - 1],
      `${floor} is stated in ${held.length} of the phone's blocks; it belongs `
      + 'in the last one only, where nothing can overrule it');
  }
  ok(phones[phones.length - 1].body.includes('.chat-boards .thread'),
    'the boards\' own 28px rows are not held to the floor');
  ok(css.lastIndexOf('@media') === css.lastIndexOf('@media (max-width:760px)'),
    'a rule was added after the floors, where it overrules them');
}

{
  const html = readFileSync(
    new URL('../src/vista/static/chat/chat.html', import.meta.url), 'utf-8');
  ok(html.includes('id="menu"'),
    'there is no always-visible way into the chat history on a phone');
  ok(html.includes('id="railfold"'), 'the rail cannot be folded');
  ok(html.includes('id="scrim"'), 'an open drawer cannot be reached past');
  // The on-screen keyboard must move the window rather than be painted over
  // the ask box -- see the note in the document itself.
  ok(/interactive-widget=resizes-content/.test(html),
    'the keyboard will be painted over the ask box');
  // The control is outside the header this shell rewrites on every change of
  // place, or it is missing for as long as a screen takes to draw.
  ok(html.indexOf('id="menu"') < html.indexOf('id="head"'),
    'the drawer control is drawn inside the header, which is replaced');
}

globalThis.fetch = realFetch;

report(`chat shell: ${Object.keys(dressed).length} widgets, `
  + 'ordering, replay, stream, routing, the right panel and the rail');

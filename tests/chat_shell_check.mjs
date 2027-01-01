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

globalThis.fetch = realFetch;

report(`chat shell: ${Object.keys(dressed).length} widgets, `
  + 'ordering, replay, stream, routing and the right panel');

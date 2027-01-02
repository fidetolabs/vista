/* The chat shell: a list of threads, one conversation, and surfaces kept in place.
 *
 * **This file is chrome and nothing else.** It draws no value and decides no
 * number: every answer on screen is a SURFACE rendered by `a2ui.js` out of the
 * widgets in `widgets.js`, bound server-side before it ever reached the
 * browser. What the shell owns is the conversation around those surfaces --
 * which thread is open, where a turn begins, and what the agent is doing right
 * now -- and that is the whole of its job.
 *
 * ## The imports are relative, deliberately
 *
 * `../core/a2ui.js` rather than `/static/core/a2ui.js`, because the same
 * resolution then works in both places this module is read: a browser serving
 * it from `/static/chat/` and `node` importing it from the checkout to
 * exercise its logic. An absolute path would make the second impossible, and a
 * shell whose logic can only be checked by a human clicking is a shell nobody
 * checks.
 *
 * ## Three orderings this file is answerable for
 *
 * 1. **A call appears before the answer it helped compose.** The `tool` and
 *    `result` events become a live row in the turn, in arrival order, ABOVE
 *    and BEFORE the surface. That ordering is the entire difference between
 *    watching the agent work and being handed a transcript when it finished,
 *    so each row and each surface is stamped with the beat it arrived on and a
 *    test reads the stamps back.
 * 2. **Prose is prose and evidence is evidence.** `text` and `partial` render
 *    as plain commentary with no panel around them, precisely so they do not
 *    look like a reading. The agent is allowed to state a number in a
 *    sentence; what it is not allowed to do is have that sentence mistaken for
 *    a value the record stated. The styling is where that rule is kept.
 * 3. **A past turn is replayed, never re-asked.** Reopening a thread renders
 *    from the stored structure and the stored data model. There is no fetch of
 *    the record in that path and no provider is spawned -- the only request is
 *    for the thread itself.
 *
 * ## The live view opens BESIDE the thread
 *
 * Every widget holding an address gets two ways to that address, and the
 * difference between them is the whole of this file's navigation:
 *
 * * **live view ↙** opens the thing's own view in the RIGHT PANEL of this same
 *   app, at `?open=<address>` on whatever route is already showing. The thread
 *   stays on screen, scrolled where it was, and the stored turn is not touched
 *   -- opening a panel re-binds nothing. It was a `target=_blank` link to the
 *   other process before, and following it cost a reader their place in the
 *   conversation, which is exactly what a reader digging into a widget is
 *   trying not to do.
 * There is no second link out to the other process. There was one for a day --
 * `open as a page ↗` -- and it was removed on the author's word once this app
 * held every screen: a door to a copy of what you are already looking at is
 * furniture, and two ways to the same thing make a reader choose between them
 * for no reason. The standalone pages still EXIST, and still answer with this
 * process stopped; they are simply not advertised from inside here.
 *
 * Either way the address is passed WHOLE. Nothing here takes one apart.
 *
 * ## The four pages are drawn here, from their one definition
 *
 * `COMPOSITIONS`, `bindHere` and `thingComposition` are imported from
 * `core.js` -- the pages app's own module -- and not reimplemented. **A
 * composition defined twice in two languages is two screens that will disagree
 * about what a page contains.** The binding goes through the six reads, which
 * this process serves under `/chat/api/` from the very handlers the API
 * serves at `/api/`: one app, one origin, and no second opinion about a read.
 *
 * A page binds through the reads and a TURN is bound server-side before the
 * browser sees it. That is not an inconsistency -- it is the same division
 * `core.js` already records. A turn is an answer a model composed and must
 * never be trusted with a value; a page is a fixed arrangement this product
 * wrote, and it must keep drawing with the chat's binder stopped.
 */

import { loadCatalog, Renderer, refusal } from '../core/a2ui.js';
import { WIDGETS } from '../core/widgets.js';
import { addressesOpenAt, el } from '../core/parts.js';
import {
  COLUMNS, GAP, clamp, defaultPlace, dragged, readingOrder, resized, settle,
  styleOf,
} from './grid.js';
import {
  COMPOSITIONS, HEADLINE, PAGE_OWNER, bindHere, readsAt, surfaceMessages,
  thingComposition,
} from '../core/core.js';

/** Where this app reaches the six reads: its own origin, under `/chat`.
 *
 *  **One app, one origin.** The author reads this over a tailnet from another
 *  machine; a screen whose values come from a second port needs that port
 *  reachable and a read-only API opened to another origin. The chat process
 *  re-mounts `vista.core.api`'s own six handlers here, so this is not a
 *  seventh read and not a second implementation of any of the six. */
export const READ_BASE = '/chat';

const reads = readsAt(READ_BASE);

/** The four pages, in the order the rail lists them. The names are the routes
 *  the pages app already established; this app adds no page of its own. */
export const PAGES = Object.keys(COMPOSITIONS);

/** The name of the dashboard that holds what the reader built himself.
 *
 *  **It sits with the other four rather than in a section of its own.** A
 *  dashboard somebody assembled out of a chat is the same kind of thing as a
 *  dashboard Vista ships: a screen you open to watch something. Two rail
 *  sections made a reader choose which list their screen was in before they
 *  could go to it. `#/dashboard/custom` is the index and
 *  `#/dashboard/custom/<id>` is one of them, which is the route shape the
 *  pages app already established for a screen opened ON a subject. */
export const CUSTOM = 'custom';

/** The rail's dashboards: the four built ones, and the reader's own. */
export const DASHBOARDS = [...PAGES, CUSTOM];

// ------------------------------------------------------------- the clock
//
// **A monotonic beat, not a timestamp.** What has to be provable is the ORDER
// two things reached the screen in, and a wall clock at millisecond resolution
// makes two events in the same tick look simultaneous. A counter cannot.

let beat = 0;
export const nextBeat = () => (beat += 1);

// ---------------------------------------------------------- where you are
//
// One app, five places, and any of them may have a thing open beside it. The
// route is read here and nowhere else, and the one rule it keeps is the rule
// `core.js` keeps: **everything after the place's name is the address, whole.**

/** The place a hash names, and the address it has open beside it.
 *
 *  `{ kind, id, open }` -- `kind` is where the reader is, `id` is which one,
 *  and `open` is the address in the right panel or null. A hash that names no
 *  place at all is a new thread, because that is what this app opens on. */
export function routeOf(hash) {
  const said = String(hash || '').replace(/^#\/?/, '');
  const cut = said.indexOf('?');
  const path = cut === -1 ? said : said.slice(0, cut);
  const args = new URLSearchParams(cut === -1 ? '' : said.slice(cut + 1));
  const open = args.get('open') || null;
  const rest = Object.fromEntries(args);
  delete rest.open;
  // **A place whose name the reader does not use is a place they cannot say.**
  // The four built screens are what this reader calls dashboards, and what he
  // keeps out of a chat is what he calls saved -- so those are the words in
  // the rail AND in the hash. The old names still answer, because links to
  // them exist in the estate and a route is an identity, not a label.
  if (path === 'saved') return { kind: 'saved', id: null, open, args: rest };
  for (const kind of ['thread', 'saved', 'dashboard', 'board', 'page', 'thing']) {
    if (!path.startsWith(`${kind}/`) || path.length <= kind.length + 1) continue;
    let id = path.slice(kind.length + 1);
    // A page may be opened ON a subject -- `#/page/financials/<address>` is a
    // route the pages app established and links in the estate already hold.
    // The page's NAME is the first segment and everything after it is the
    // subject, handed on whole as the argument the composition takes.
    // The older names for the same two places, answered rather than redirected
    // so a bookmark keeps working and nobody has to be told why it stopped.
    const said = kind === 'board' ? 'saved' : (kind === 'page' ? 'dashboard' : kind);
    if (said === 'dashboard' && id.includes('/')) {
      const cut2 = id.indexOf('/');
      rest.address = id.slice(cut2 + 1);
      id = id.slice(0, cut2);
    }
    return { kind: said, id, open, args: rest };
  }
  return { kind: 'new', id: null, open, args: rest };
}

// ------------------------------------------------- how wide a panel may be

/** The narrowest a panel is worth having: below this the address line wraps
 *  and the thing's own view stops being readable. */
export const PANEL_MIN = 330;

/** The widest a panel may be, given the window and the rail.
 *
 *  **A sidebar as wide as the thing it sits beside is not a sidebar.** At that
 *  point the reader has two columns of equal weight and has to work out which
 *  one they were reading; the panel must stay visibly the smaller of the two.
 *  So the cap is the main column's share minus a margin that is wide enough to
 *  SEE, not merely to measure -- a panel one pixel narrower than the thread
 *  reads as a split screen, which is the thing this avoids.
 */
export const panelCap = (windowWidth, railWidth) => {
  const usable = Math.max(0, windowWidth - railWidth);
  return Math.max(PANEL_MIN, Math.round(usable / 2) - 60);
};

/** What a drag or a press actually sets: the reader's number, held between
 *  the floor and the cap. Clamped rather than refused, because a gesture that
 *  does nothing at the end of its travel feels broken. */
export const panelWidth = (want, windowWidth, railWidth) =>
  Math.min(panelCap(windowWidth, railWidth), Math.max(PANEL_MIN, Math.round(want)));

/** The hash of a place, with nothing open. What `close` points at, and what
 *  a widget's own link is built on top of. */
export function hrefOf(at) {
  if (!at || !at.kind || at.kind === 'new') return '#/';
  // A place opened ON a subject keeps its subject: one of the reader's own
  // dashboards is `dashboard/custom/<board>`, and dropping the board would
  // send every link inside it back to the index.
  const subject = at.args && at.args.address ? `/${at.args.address}` : '';
  return `#/${at.kind}/${at.id}${subject}`;
}

/** The same place, with one address open beside it.
 *
 *  **The panel is in the hash so it can be linked.** "Look at this widget's
 *  thing in this thread" is a sentence one reader sends another, and a panel
 *  held in a variable cannot be sent. */
export const openHref = (at, address) => `${hrefOf(at)}?open=${address}`;

// ------------------------------------------- the rail, folded or drawn over
//
// The author's ruling: *"I wanna use this like other chat interfaces. At Left,
// chat history which i can fold"*. One rail, two ways of getting it out of the
// way, and which one a press means is decided by the width of the screen --
// the same 760px everything else here is decided by.

/** Is this the screen the rail cannot sit beside the conversation on? */
export const onPhone = () => Boolean(globalThis.matchMedia
  && globalThis.matchMedia(PHONE).matches);

/** The app element's classes, composed from what is true rather than written
 *  in pieces.
 *
 *  **Three independent facts share one `class` attribute**, and they were
 *  being assigned one at a time: opening the right panel wrote `chat digging`
 *  over the whole attribute and closed a drawer nobody had closed, and folding
 *  the rail would have thrown the panel out. Composing the string from state
 *  is the only arrangement in which a later answer cannot erase an earlier
 *  one.
 *
 *  The open drawer is `railopen` and not `drawer`, which the shared stylesheet
 *  already uses for a bordered panel with rows in it -- the same namespace a
 *  pinned THREAD once borrowed `pinned` from and was laid out as a pinned
 *  widget for its trouble. A state of this shell takes a word of its own. */
export const appClasses = ({ digging = false, folded = false, drawer = false } = {}) =>
  ['chat', digging ? 'digging' : null, folded ? 'folded' : null,
   drawer ? 'railopen' : null].filter(Boolean).join(' ');

/** Where the reader's own choice about the rail is kept. Beside the panel's
 *  width, in his browser: how he likes to read is not something a tool said,
 *  so it never goes near the record. */
export const RAIL_FOLDED = 'vista:rail-folded';

/** Wire the rail's two gestures and keep the one bit each of them owns.
 *
 *  `menu` opens the drawer and is the only control that is always on screen on
 *  a phone; `fold` is on the rail and means *put the history out of the way*,
 *  which on the desk is a fold the reader keeps and on a phone is the drawer
 *  closing. `scrim` is the reach past an open drawer, and a press on any LINK
 *  in the rail closes it too -- a reader who has just chosen a thread wants
 *  the thread, not the list he chose it from. A press on the dashboards'
 *  summary is not a choice and is deliberately left alone, or opening the fold
 *  would shut the drawer it is inside.
 *
 *  Nothing here touches the document: it calls `dress` with what is now true
 *  and lets the caller write it, so this can be driven without a browser.
 */
export function wireRail({ menu, fold, scrim, rail } = {},
  { phone = onPhone, dress = () => {}, remember = () => {} } = {}) {
  const state = { folded: false, drawer: false };
  const shown = () => dress({ ...state });
  const press = (ev) => { if (ev && ev.preventDefault) ev.preventDefault(); };
  if (menu) {
    menu.addEventListener('click', (ev) => {
      press(ev);
      state.drawer = !state.drawer;
      shown();
    });
  }
  if (fold) {
    fold.addEventListener('click', (ev) => {
      press(ev);
      if (phone()) state.drawer = false;
      else {
        state.folded = !state.folded;
        remember(state.folded);
      }
      shown();
    });
  }
  if (scrim) {
    scrim.addEventListener('click', (ev) => { press(ev); state.drawer = false; shown(); });
  }
  if (rail) {
    rail.addEventListener('click', (ev) => {
      const target = ev && ev.target;
      const chosen = target && target.closest ? target.closest('a[href]') : null;
      if (!chosen || !state.drawer) return;
      state.drawer = false;
      shown();
    });
  }
  return {
    state,
    start: (folded) => { state.folded = Boolean(folded); shown(); },
    close: () => { if (!state.drawer) return; state.drawer = false; shown(); },
  };
}

// -------------------------------------------------------- the live link

/** Where a widget's address is shown as a page of its own: the pages app's own
 *  route, absolute.
 *
 *  Not assembled from parts of the address: the address is passed whole, as
 *  the one opaque string it is, exactly as `addressLink` in `parts.js` does. */
export const liveHref = (api, address) =>
  `${String(api || '').replace(/\/+$/, '')}/#/thing/${address}`;

//: What a widget says about the moment its values belong to. A turn's values
//: were bound when the answer was given; a page's and a board's were bound on
//: the way to this screen, and calling both the same thing would be the one
//: lie this product exists to prevent.
export const BOUND_THEN =
  'this widget shows what Vista bound when the answer was given';
export const BOUND_NOW = 'bound just now, against the record as it stands';

/** The widget set, each renderer wrapped so what it drew carries its two ways
 *  to the thing it is about.
 *
 *  Done HERE rather than in `widgets.js` for one reason: a widget is also
 *  drawn on the standalone pages, where `#/thing/<address>` is already the
 *  document it is in and a link to the current page would be noise.
 *
 *  `at` is the place the widget is being drawn in, so that following the first
 *  link opens the thing BESIDE what is already on screen rather than instead
 *  of it. With no place given -- a widget drawn outside a route -- the link
 *  falls back to this app's own `#/thing/<address>`, which is still this app.
 *
 *  A component with no `address` property -- a container, a note -- gets
 *  nothing, which is right: there is no thing for it to be a view of. */
export function withLiveViews(widgets, api, { at = null, said = BOUND_THEN } = {}) {
  const out = {};
  for (const [name, draw] of Object.entries(widgets)) {
    out[name] = (props, data, helpers) => {
      const node = draw(props, data, helpers);
      const address = props && props.address;
      if (!address || !node || !node.setAttribute) return node;
      node.setAttribute('data-address', String(address));
      node.append(el('div', { class: 'livelink' },
        // **Beside, not instead.** A plain hash link: the browser changes the
        // hash, this app opens the panel, and nothing already drawn is redrawn.
        el('a', { class: 'diglink-a',
                  href: at ? openHref(at, address) : `#/thing/${address}`,
                  title: `open ${address} beside this` },
          'live view ↙'),
        el('span', { class: 'livelink-said' }, said)));
      return node;
    };
  }
  return out;
}

// ---------------------------------------------------------------- SSE
//
// The stream is read off a POST, which rules out `EventSource` -- it only ever
// issues a GET. So the frames are split here. It is a dozen lines and it keeps
// the question in the body where a question belongs.

/** Whole frames out of a buffer, and whatever tail was not a frame yet.
 *
 *  Returned rather than dispatched so the parsing can be checked without a
 *  socket: half a frame arriving is the case that breaks naive readers, and it
 *  is the case a test can only reach if this function is pure. */
export function parseFrames(buffer) {
  const frames = [];
  let rest = String(buffer);
  let cut = rest.indexOf('\n\n');
  while (cut !== -1) {
    const frame = rest.slice(0, cut);
    rest = rest.slice(cut + 2);
    let name = 'message';
    const data = [];
    for (const line of frame.split('\n')) {
      if (line.startsWith('event: ')) name = line.slice(7).trim();
      else if (line.startsWith('data: ')) data.push(line.slice(6));
    }
    if (data.length) {
      try {
        frames.push({ name, data: JSON.parse(data.join('\n')) });
      } catch (err) {
        // A frame that is not JSON is reported, never dropped: a silent
        // stream is the failure nobody can debug.
        frames.push({ name: 'broken', data: { why: String(err), frame } });
      }
    }
    cut = rest.indexOf('\n\n');
  }
  return { frames, rest };
}

// --------------------------------------------------------- what it called

/** One call, said in one line: the word the provider used and what went in.
 *
 *  **The shell names no tool of its own.** `Bash`, `WebFetch` and the rest are
 *  the provider's own words about its own work, passed through unread, exactly
 *  as the record passes an emitter's word through. Nothing here branches on
 *  which one it was. */
export function calledSaid(call, limit = 180) {
  const went_in = call && call.input;
  if (went_in === undefined || went_in === null) return '';
  const said = typeof went_in === 'string'
    ? went_in
    : Object.entries(went_in)
      .map(([k, v]) => `${k}=${typeof v === 'string' ? v : JSON.stringify(v)}`)
      .join(' · ');
  return said.length > limit ? `${said.slice(0, limit)}…` : said;
}

/** A call, as a row in the turn it belongs to.
 *
 *  Stamped with the beat it arrived on, because the claim this row makes is
 *  temporal: it was on screen before the answer was. */
export function callRowOf(call) {
  return el('div', {
    class: 'work-row running',
    'data-call': String((call && call.id) || ''),
    'data-beat': String(nextBeat()),
  },
    el('span', { class: 'work-mark' }),
    el('span', { class: 'work-name' }, String((call && call.name) || 'call')),
    el('span', { class: 'work-said' }, calledSaid(call)));
}

/** What that call came back with, written onto the row that made it.
 *
 *  The answer lands on the CALL rather than as a row of its own: two rows per
 *  call reads as a stutter, and the thing a reader wants to know is whether
 *  the call they can see answered. */
export function answerCall(work, answer) {
  const id = String((answer && answer.id) || '');
  const rows = work && work.children ? [...work.children] : [];
  const row = rows.find((n) => n.getAttribute
                               && n.getAttribute('data-call') === id);
  if (!row) return null;
  row.className = `work-row ${answer.ok ? 'ok' : 'failed'}`;
  row.append(el('span', { class: 'work-back' }, String(answer.said || '')));
  return row;
}

// ----------------------------------------------------------------- a turn

/** The frame one question and its answer live in.
 *
 *  Four parts in a fixed order, and the order is the decision: what was asked,
 *  what the agent did, what it said, and then the evidence. A reader scanning
 *  down the thread reads the work before the conclusion, which is the order it
 *  actually happened in.
 */
export function turnFrame(asked, { frozen = false, at = null } = {}) {
  // The question is kept on the frame: a pin carries it to the board, and a
  // board that cannot say what was asked is a shape with no reason attached.
  const work = el('div', { class: 'chat-work' });
  const prose = el('div', { class: 'chat-prose' });
  const surface = el('div', { class: 'chat-surface' });
  const node = el('article', {
    class: `chat-turn${frozen ? ' frozen' : ''}`,
    'data-frozen': frozen ? 'yes' : 'no',
  },
    el('div', { class: 'chat-asked' },
      el('span', { class: 'chat-who' }, 'asked'),
      el('span', { class: 'chat-q' }, String(asked || '')),
      at ? el('span', { class: 'chat-at' }, String(at)) : null),
    work, prose, surface);
  return { node, work, prose, surface, asked: String(asked || ''), turn: null };
}

/** The agent's own words, as commentary. No panel, on purpose.
 *
 *  The agent reads the record, so a value CAN end up in one of its sentences.
 *  What stops that being a problem is that a sentence does not look like a
 *  reading: prose is plain text in the flow, evidence is a bordered panel with
 *  an address on it, and a reader can tell at a glance which is which. */
export const proseOf = (text) => el('p', { class: 'said' }, String(text || ''));

/** What a half-arrived message may be shown as.
 *
 *  **Everything up to the fence, and not a character past it.** Partial deltas
 *  carry the composition too -- the agent writes its ```a2ui block as text --
 *  and printing that raw would put the JSON that makes a widget on screen
 *  beside the widget. The preview is the sentence; the block becomes the
 *  surface, which is the only place a composition belongs. */
export const previewOf = (text) => String(text || '').split('```')[0];

const refusalOf = (why) => el('div', { class: 'refused' },
  el('div', { class: 'refused-what' }, 'Vista refused part of this answer'),
  el('div', { class: 'refused-why' }, String(why || '')));

/** A renderer pointed at one turn's surface area.
 *
 *  One per turn, never one per thread. Two turns are two surfaces -- that is
 *  what the server's `<session>:<ordinal>` surface id is for -- and a shared
 *  renderer would let a second answer redraw the first. */
export function rendererFor(catalog, api, view, dressing = {}) {
  return new Renderer({
    catalog,
    widgets: withLiveViews(WIDGETS, api, dressing),
    host: {
      append: (node) => {
        // The beat the EVIDENCE arrived on, for the ordering test and for
        // anybody reading the DOM to check the same claim by hand.
        if (node.setAttribute) node.setAttribute('data-beat', String(nextBeat()));
        view.surface.append(node);
      },
    },
  });
}

// ----------------------------------------------------------- frozen replay

/** One stored turn, rendered exactly as it was first seen.
 *
 *  **Nothing here fetches.** The structure is the agent's own messages as they
 *  were stored and the values are the data model they were bound to, both
 *  handed in by the caller out of one read of the thread. The record is not
 *  touched, the provider is not spawned, and with both of them stopped this
 *  function draws the same screen it drew the day the question was asked.
 *
 *  The stored data model is applied again at the end, after the messages. It
 *  is the same values the messages already carried -- `updateDataModel` merges
 *  rather than replaces -- and saying it twice is deliberate: it makes the
 *  freeze explicit at the one place a future reader will look for it, and a
 *  turn whose binding message was lost still replays with its numbers.
 */
export function replayTurn(catalog, api, turn, at = null) {
  const about = turn.about || {};
  const view = turnFrame(turn.asked, { frozen: true, at: turn.at });
  for (const call of about.calls || []) {
    const row = callRowOf(call);
    row.className = 'work-row done';
    view.work.append(row);
  }
  for (const said of about.said || []) view.prose.append(proseOf(said));
  for (const why of about.refusals || []) view.prose.append(refusalOf(why));

  const render = rendererFor(catalog, api, view, { at });
  render.handleAll(turn.messages || []);
  const surfaceId = about.surface;
  if (surfaceId && turn.data && Object.keys(turn.data).length) {
    render.handle({ updateDataModel: { surfaceId, contents: turn.data } });
  }
  view.node.append(el('div', { class: 'chat-frozen' },
    'as it was answered · ', String(turn.at || ''),
    ' · every value here was bound then, not now'));
  return { view, render };
}

// ------------------------------------------------------------- pinning

/** The composition out of a turn, and nothing else.
 *
 *  **A pin copies the question, not the answer.** What travels is the
 *  `updateComponents` message -- the widgets and the addresses they name --
 *  and never the data model, which the board refuses by name anyway: a value
 *  that reached a dashboard file could later be served under today's date,
 *  and a number that is three weeks old wearing this morning's timestamp is
 *  the one lie this whole product exists to prevent.
 */
export function compositionOf(messages) {
  for (const message of messages || []) {
    const body = message.updateComponents
      || (message.type === 'updateComponents' ? message : null);
    if (body && body.components) {
      const root = (body.components.find((one) => one.id === 'root')
                    || body.components[0] || {}).id;
      return { root: body.root || root, components: body.components };
    }
  }
  return null;
}

/** Pin this turn to a board, asking which one by name.
 *
 *  The board is named rather than picked from a list on purpose: a dashboard
 *  is for one job, and the moment to say which job it is is the moment you
 *  decide to keep watching something. A name that already exists appends to
 *  it; a new one is made.
 */
export function pinControl(turn, messages, onPin) {
  const say = el('span', { class: 'pin-said' }, '');
  const button = el('button', { class: 'pin', type: 'button' }, 'pin to a dashboard');
  button.addEventListener('click', async () => {
    const composition = compositionOf(messages);
    if (!composition) { say.textContent = 'there is no widget here to pin'; return; }
    const name = (globalThis.prompt
      ? globalThis.prompt('which dashboard? (a new name makes one)', 'the morning run')
      : null);
    if (!name) return;
    button.disabled = true;
    try {
      const where = await onPin(name, composition, turn);
      say.textContent = `pinned to ${where} · it binds fresh every time it is opened`;
    } catch (whyNot) {
      say.textContent = String(whyNot && whyNot.message ? whyNot.message : whyNot);
    } finally {
      button.disabled = false;
    }
  });
  return el('div', { class: 'chat-pin' }, button, say);
}

// ------------------------------------------------------------ the sidebar

/** One thread in the list. The shape is the author's reference: a title, how
 *  many turns it holds, and when it was opened. */
export function threadRow(session, open, onMark) {
  const row = el('a', {
    // Not `pinned`: the shared stylesheet already uses that word for a pinned
    // WIDGET and lays it out as a column, which turned every pinned thread in
    // the rail into three stacked lines overflowing their row. A modifier
    // class is part of a shared namespace even when the markup is not.
    class: `thread${session.id === open ? ' on' : ''}${session.pinned ? ' ontop' : ''}`,
    href: `#/thread/${session.id}`,
    'data-session': session.id,
    title: session.title,
  },
    el('span', { class: 'thread-hash' }, session.pinned ? '★' : '#'),
    el('span', { class: 'thread-title' }, session.title),
    el('span', { class: 'thread-n' },
      `${session.turns} ${session.turns === 1 ? 'turn' : 'turns'}`));
  if (typeof onMark !== 'function') return row;

  // **Two marks, and they are marks rather than edits.** Pinning says keep
  // this at the top; dropping says stop offering me this one. Neither touches
  // a turn: a dropped thread still replays at its own address, which is why
  // dropping one by accident costs nothing and why it is offered here at all.
  const mark = (said, label, why) => {
    const button = el('button', { class: `thread-mark thread-${said}`, type: 'button',
                                  title: why }, label);
    button.addEventListener('click', (ev) => {
      // The row is a link; a press on its buttons is not a press on it.
      ev.preventDefault();
      ev.stopPropagation();
      onMark(session, said);
    });
    return button;
  };
  row.append(el('span', { class: 'thread-marks' },
    session.pinned
      ? mark('unpinned', '★', 'let this one fall back into the list')
      : mark('pinned', '☆', 'keep this one at the top'),
    mark('dropped', '✕', 'stop offering this thread; its turns stay')));
  return row;
}

// ------------------------------------------------------------- the shell

/** Read the thread id out of the hash, when the hash names a thread.
 *
 *  Both of these read `routeOf` rather than a regular expression of their own:
 *  there is one reader of the hash in this app, and two would be two opinions
 *  about where a reader is. */
export function threadOf(hash) {
  const at = routeOf(hash);
  return at.kind === 'thread' ? at.id : null;
}

/** Read a board id out of the hash. The second place this shell can be. */
export function savedOf(hash) {
  const at = routeOf(hash);
  return at.kind === 'saved' ? at.id : null;
}

/** A page in the rail, beside the threads and the boards.
 *
 *  **The author's ruling was that there is one web app, so there is one
 *  navigation.** A tab bar for the pages above a rail for the threads would be
 *  two, and a reader would have to know which of them held what they came for.
 *  The headline is the page's own sentence, imported rather than rewritten. */
export function pageRow(name, openName) {
  return el('a', {
    class: `thread page${name === openName ? ' on' : ''}`,
    href: `#/dashboard/${name}`,
    'data-page': name,
    title: HEADLINE[name] || name,
  }, el('span', { class: 'thread-title' }, name),
     el('span', { class: 'thread-turns' },
       name === CUSTOM ? 'yours' : 'built in'));
}

/** A board in the rail, beside the threads.
 *
 *  **A dashboard is opened daily, so it lives behind the same door as the
 *  chat.** It was first built as a page on the other process, which made the
 *  one thing a reader returns to every morning the one thing that was not
 *  where the mornings start.
 */
export function boardRow(board, openId) {
  return el('a', {
    class: `thread board${board.id === openId ? ' on' : ''}`,
    href: `#/dashboard/custom/${board.id}`,
  }, el('span', { class: 'thread-title' }, board.name),
     el('span', { class: 'thread-turns' },
       `${board.pinned} pinned`));
}

// ------------------------------------------------- a board is a LAYOUT
//
// The author's ruling: "in each custom dashboard page, use commonly used
// widget view which user can resize by dragging the right top corner and
// replace too by dragging the widget itself." So a board is a grid of tiles a
// reader arranges with his hands, and the arithmetic of that grid lives in
// `grid.js` -- this part is the tile, the pointer, and the one request that
// makes the arrangement survive a reload.
//
// **No drag-and-drop library, and no build step to add one.** Pointer events
// are what the rest of this codebase uses, they are what a phone and a
// trackpad both speak, and a dependency here would be a dependency in the one
// app the author reads over a tailnet from a machine that may have nothing
// installed on it.

/** The screen below which there is nothing to arrange. The same 760px the
 *  panel and the mobile floors use: one breakpoint, said in one number. */
export const PHONE = '(max-width:760px)';

/** Is this a screen a reader can arrange a grid on?
 *
 *  **Below 760px the answer is no, and the drag is not merely hidden but
 *  never wired.** Measured on the 390x844 screen this product is read on: a
 *  twelve-column grid there is a column of 32px tiles, there is no room to put
 *  anything beside anything, and a pointer gesture that captures the pointer
 *  fights the scroll -- which is worse than no drag, because the reader loses
 *  the one thing he actually came to do, which is read down the board. */
export const arranging = () => !(globalThis.matchMedia
  && globalThis.matchMedia(PHONE).matches);

/** How wide one grid column is, in pixels, on the board as it is drawn now.
 *
 *  Measured off the element rather than assumed, because the board's width is
 *  the window's width minus the rail and minus the panel if one is open. A
 *  drag converted with a guessed column width would move a tile by a different
 *  number of columns than the reader's hand did. */
export function cellWidth(grid, columns = COLUMNS) {
  const wide = (grid && grid.clientWidth) || 0;
  return Math.max(1, (wide - GAP * (columns - 1)) / columns);
}

/** Put one tile's geometry on the node, in the one place it is kept.
 *
 *  The style carries it to the browser and the `data-` attributes carry it to
 *  anybody reading the DOM -- a test, or the author with an inspector open.
 *  Both are written here so there is no way for them to disagree. */
export function placeTile(node, place) {
  if (!node || !node.setAttribute) return node;
  node.setAttribute('style', styleOf(place));
  node.setAttribute('data-x', String(place.x));
  node.setAttribute('data-y', String(place.y));
  node.setAttribute('data-w', String(place.w));
  node.setAttribute('data-h', String(place.h));
  return node;
}

/** One pinned widget as a tile: a head you drag, a body, a note, and a grip.
 *
 *  **Everything the stacked version had is still on it.** The widget is bound
 *  fresh by the board's own renderer into `host`; the note says when it was
 *  pinned and what was being asked; the dig link is the widget's own, drawn by
 *  `withLiveViews` exactly as it is in a thread. A tile that lost the question
 *  it came from would be a shape with no reason attached, and the arrangement
 *  was never a reason to drop one.
 *
 *  The remove control is on the tile rather than on a menu because taking a
 *  widget off is the other half of putting one on, and it appends a removal --
 *  the chat turn this was pinned out of is not touched by either.
 */
export function boardTile(surface, place, { onRemove } = {}) {
  const host = el('div', { class: 'chat-surface pinned tile-body' });
  const remove = el('button', {
    class: 'tile-x', type: 'button', title: 'take this widget off the board',
  }, '✕');
  if (onRemove) {
    remove.addEventListener('click', (ev) => {
      ev.preventDefault();
      // The pointer handlers are on the tile, so a press on a control inside
      // it would otherwise start a drag as well as press the control.
      if (ev.stopPropagation) ev.stopPropagation();
      onRemove(surface.pin);
    });
  }
  const node = el('section', {
    class: 'tile', 'data-pin': String(surface.pin),
    'data-surface': String(surface.surface || ''),
  },
    el('header', { class: 'tile-head' },
      el('span', { class: 'tile-drag', title: 'drag the tile to move it' },
        'drag to move'),
      remove),
    host,
    // What it was pinned for, kept with it.
    el('div', { class: 'chat-note tile-note' },
      `pinned ${surface.at || ''}`,
      (surface.about || {}).asked ? ` · asked: ${surface.about.asked}` : ''),
    // The grip, top right, which is the corner the author named.
    el('span', { class: 'tile-grip', title: 'drag this corner to resize' }));
  placeTile(node, place);
  return { node, host, remove, seq: surface.pin };
}

/** Lay every tile out, reflowing around the one that was just put somewhere.
 *
 *  `entries` is the live list of `{ seq, node, place }`; it is read and written
 *  in place, because the arrangement on screen and the arrangement this shell
 *  believes in have to be the same object or they will drift apart mid-drag.
 *  **Nothing here re-binds or re-fetches anything**: a tile is moved by writing
 *  four numbers onto the element the widget is already inside. */
export function arrange(entries, movedSeq = null, columns = COLUMNS) {
  const settled = settle(entries.map((one) => ({ seq: one.seq, ...one.place })),
    movedSeq, columns);
  const order = readingOrder(settled);
  for (const one of settled) {
    const entry = entries.find((e) => e.seq === one.seq);
    if (!entry) continue;
    entry.place = { x: one.x, y: one.y, w: one.w, h: one.h };
    placeTile(entry.node, entry.place);
    // The phone's order, written now rather than on resize: below 760px the
    // grid is one column and `order` is what a flex column reads, so the
    // reader gets the board top-to-bottom as he left it rather than in the
    // order he happened to pin things.
    entry.node.setAttribute('data-order',
      String(order.findIndex((o) => o.seq === one.seq)));
    if (entry.node.style) {
      entry.node.style.order = String(order.findIndex((o) => o.seq === one.seq));
    }
  }
  return entries;
}

/** Wire one tile's two gestures: the tile moves, the corner resizes.
 *
 *  Plain pointer events and a captured pointer, which is the whole mechanism.
 *  Three decisions are recorded here because each of them was a bug first:
 *
 *  * **A press on a link, a button or the grip is not a drag.** The first
 *    version dragged the tile when the reader clicked "dig into this", so the
 *    panel never opened and the board shuffled instead.
 *  * **The geometry is saved once, on release.** Appending on every pointer
 *    move put four hundred entries in the file for one gesture.
 *  * **Every tile the reflow pushed is saved too**, not just the one under the
 *    finger -- otherwise a reload put the pushed tiles back where they had
 *    been and the board came back overlapping.
 */
export function wireTile(entry, board) {
  if (!arranging()) return entry;
  const begin = (how) => (ev) => {
    if (!arranging() || (ev.button !== undefined && ev.button !== 0)) return;
    const inside = ev.target && ev.target.closest
      ? ev.target.closest('a,button,input,textarea,select,summary')
      : null;
    if (how === 'move' && (inside || (ev.target && ev.target.closest
      && ev.target.closest('.tile-grip')))) return;
    ev.preventDefault();
    const from = { ...entry.place };
    const cell = cellWidth(board.grid, board.columns);
    const x0 = ev.clientX;
    const y0 = ev.clientY;
    entry.node.classList.add(how === 'move' ? 'moving' : 'sizing');
    // Capturing the pointer keeps the gesture on this tile even when the hand
    // outruns it; it is attempted rather than relied on, because a pointer id
    // the browser no longer considers active throws here -- and the listeners
    // below are on the window precisely so a failed capture costs nothing.
    try {
      if (entry.node.setPointerCapture) entry.node.setPointerCapture(ev.pointerId);
    } catch (ignored) { /* the window listeners carry the drag regardless */ }
    const went = (m) => {
      const put = how === 'move'
        ? dragged(from, m.clientX - x0, m.clientY - y0, cell, board.columns)
        : resized(from, m.clientX - x0, m.clientY - y0, cell, board.columns);
      entry.place = put;
      arrange(board.entries, entry.seq, board.columns);
    };
    const done = () => {
      globalThis.removeEventListener('pointermove', went);
      globalThis.removeEventListener('pointerup', done);
      globalThis.removeEventListener('pointercancel', done);
      entry.node.classList.remove('moving', 'sizing');
      board.save();
    };
    globalThis.addEventListener('pointermove', went);
    globalThis.addEventListener('pointerup', done);
    globalThis.addEventListener('pointercancel', done);
  };
  entry.node.addEventListener('pointerdown', begin('move'));
  const grip = entry.node.querySelector && entry.node.querySelector('.tile-grip');
  if (grip) grip.addEventListener('pointerdown', begin('size'));
  return entry;
}

export function start(where = document) {
  const parts = {
    app: where.getElementById('app'),
    threads: where.getElementById('threads'),
    boards: where.getElementById('boards'),
    pages: where.getElementById('pages'),
    thread: where.getElementById('thread'),
    head: where.getElementById('head'),
    foot: where.getElementById('foot'),
    form: where.getElementById('ask'),
    question: where.getElementById('question'),
    send: where.getElementById('send'),
    panel: where.getElementById('panel'),
    panelKind: where.getElementById('panel-kind'),
    panelWhat: where.getElementById('panel-what'),
    panelBody: where.getElementById('panel-body'),
    panelClose: where.getElementById('panel-close'),
    rail: where.getElementById('rail'),
    menu: where.getElementById('menu'),
    railFold: where.getElementById('railfold'),
    scrim: where.getElementById('scrim'),
    panelEdge: where.getElementById('panel-edge'),
    panelWide: where.getElementById('panel-wide'),
  };

  const state = {
    catalog: null,
    api: '',
    // Where the reader is. `kind` and `id` together are the place; `digging`
    // is the address in the right panel, which is a different question and is
    // deliberately kept apart from it -- changing one must not redraw the
    // other.
    kind: null,
    id: null,
    // Which subject a place is opened ON, when it takes one -- a custom
    // dashboard is `#/dashboard/custom/<board>`, and the board is the screen.
    subject: null,
    digging: null,
    open: null,
    board: null,
    asking: false,
    // How the reader has asked to be shown the rail. `folded` is his own
    // standing choice and is read back out of his browser at boot; `drawer` is
    // this minute's -- a drawer is opened to pick something and closed by
    // picking it, so it is never stored.
    folded: false,
    drawer: false,
    // One live connection for the whole screen, and the widgets that asked to
    // follow it. The same arrangement `core.js` makes, for the same reason: a
    // widget subscribing for itself would be two accounts of one stream.
    following: [],
    stream: null,
  };
  const at = () => ({ kind: state.kind, id: state.id });

  /** Write the three facts about the shape of the screen onto the app, in one
   *  place. Everything that changes one of them changes it here, so none of
   *  them can be written over by the next one. */
  function dressApp() {
    if (parts.app) parts.app.className = appClasses(state);
    if (parts.menu) {
      parts.menu.setAttribute('aria-expanded', state.drawer ? 'true' : 'false');
    }
    if (parts.railFold) {
      parts.railFold.setAttribute('aria-expanded', state.folded ? 'false' : 'true');
      parts.railFold.setAttribute('title',
        state.folded ? 'show the chat history' : 'fold the chat history');
    }
  }

  // **Which drawing is the current one.**
  //
  // Every place on screen awaits reads, so two of them can be in flight at
  // once -- a reader clicking a board while a thing is still fetching. Without
  // this, the SLOWER one finishes last and writes its header and its panels
  // over the newer screen: the board was opened, the rail marked it open, and
  // the page still said *a thing*, which is the one state a reader cannot
  // recover from because nothing is wrong on either half. The same counter
  // `core.js` keeps, for the same failure, seen here first.
  //
  // The panel has its own, because the panel and the place are deliberately
  // separate questions: a slow panel must not cancel the screen behind it.
  let drawing = 0;
  let digging = 0;
  let railed = null;
  const stale = (mine) => mine !== drawing;

  const say = (node, ...body) => node.replaceChildren(...body.filter(Boolean));

  async function sessions() {
    const got = await fetch('/chat/sessions');
    const body = await got.json();
    state.api = body.api || state.api;
    say(parts.threads,
      ...(body.sessions || []).map((s) => threadRow(s, state.open, markThread)));
    await boards();
    railPages();
    say(parts.foot, el('span', {},
      `${(body.sessions || []).length} threads`));
    return body;
  }

  /** Say something about a whole thread, then redraw the rail from the store
   *  rather than from what we hope happened.
   *
   *  If the reader drops the thread they are reading, the main panel goes back
   *  to a new thread: leaving the conversation on screen under a rail that no
   *  longer lists it is the app disagreeing with itself. The turns are still
   *  there at the same address, which is the whole point of a mark.
   */
  async function markThread(session, said) {
    await fetch(`/chat/sessions/${session.id}/mark`, {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ mark: said }),
    });
    if (said === 'dropped' && state.open === session.id) {
      go('#/');
      return null;
    }
    return sessions();
  }

  /** The boards, as they stand. Names and counts only -- never their values. */
  async function boards() {
    if (!parts.boards) return null;
    const got = await fetch('/chat/dashboards');
    const body = await got.json();
    const all = body.dashboards || [];
    // **The reader's own dashboards hang UNDER the custom row**, indented,
    // rather than in a list of their own: they are the contents of one of the
    // dashboards, and a second top-level section said they were a second kind
    // of thing.
    say(parts.boards, ...all.map((b) => boardRow(b, state.board)));
    return body;
  }

  /** The four pages in the rail. Names only, and which one is open. */
  function railPages() {
    if (!parts.pages) return null;
    // **A fold that hides where you are is worse than no fold.** If the reader
    // is ON a dashboard, the list holding it is opened for them; what they do
    // with it after that is the browser's business, not this shell's.
    const fold = where.getElementById('dashfold');
    if (fold && state.kind === 'dashboard') fold.setAttribute('open', 'open');
    // `custom` is its own row in the markup, because it folds; the four built
    // screens are the ones drawn here.
    const on = state.kind === 'dashboard' ? state.id : null;
    const custom = where.getElementById('customfold');
    if (custom) {
      custom.classList.toggle('on', on === CUSTOM);
      // Being ON the custom dashboard opens its list, for the same reason the
      // outer fold opens: a fold that hides where you are is worse than none.
      if (on === CUSTOM) custom.setAttribute('open', 'open');
    }
    return say(parts.pages, ...PAGES.map((name) => pageRow(name, on)));
  }

  // ------------------------------------------------- composing a screen
  //
  // Three screens are drawn from a composition here -- a page, one thing, and
  // the right panel -- and all three go through this one function. The
  // composition comes from `core.js`, the values come through the six reads,
  // and `a2ui.js` draws them: exactly what the standalone pages do, because it
  // IS what the standalone pages do.

  /** One composition, bound and drawn into `host`. Returns what to follow. */
  async function drawComposition(host, composition, surfaceId, dressing) {
    const { model, follows, wrong } = await bindHere(composition, reads, state.catalog);
    const render = rendererFor(state.catalog, state.api, { surface: host }, dressing);
    for (const message of surfaceMessages(surfaceId, composition, model)) {
      render.handle(message);
    }
    // A refusal is drawn where the widget would have been, never swallowed: a
    // page that quietly drops a panel answers a different question.
    for (const said of wrong) host.append(refusal('the page’s own binding', said, []));
    return { render, follows, surfaceId };
  }

  /** Stop following. Called before every place change, because the widgets
   *  that asked to follow are gone the moment the screen they were on is. */
  function stopFollowing() {
    if (state.stream && state.stream.close) state.stream.close();
    state.stream = null;
    state.following = [];
  }

  /** Follow the record for the widgets that asked to, through the ONE stream.
   *
   *  **Nothing live is fetched; a filter is bound and the events are written
   *  in as they arrive.** A tail fetched once and stored would be one moment
   *  wearing the word *now*. An empty tail is written out loud, because
   *  "nothing has arrived yet" and "Vista has not bound this" are different
   *  sentences and only one of them is true here. */
  function startFollowing(surfaceId, render, follows) {
    state.following = follows.map((one) => ({ ...one, surfaceId, render, events: [] }));
    for (const one of state.following) {
      render.handle({ updateDataModel: { surfaceId, path: '/',
                                         contents: { [one.id]: { events: [] } } } });
    }
    if (!state.following.length) return null;
    state.stream = reads.live(0);
    state.stream.addEventListener('event', (ev) => {
      const event = JSON.parse(ev.data);
      for (const one of state.following) {
        const filter = one.follow || {};
        if (filter.address && event.subject !== filter.address) continue;
        if (filter.prefix && !String(event.subject).startsWith(filter.prefix)) continue;
        if (one.events.some((seen) => seen.seq === event.seq)) continue;
        one.events.push(event);
        // A tail is the last few, not the whole record: the question it
        // answers is *what just happened*, and twenty answers of that is a log.
        while (one.events.length > 12) one.events.shift();
        one.render.handle({ updateDataModel: {
          surfaceId: one.surfaceId, path: '/',
          contents: { [one.id]: { events: one.events.slice() } },
        } });
      }
    });
    return state.stream;
  }

  /** Open one of the four pages, IN this app, through the same renderer.
   *
   *  The composition is `core.js`'s own -- imported, never copied -- so the
   *  panels, the addresses and the values are the same ones the standalone
   *  route shows. What differs is only the chrome around them. */
  async function openPage(name, args = {}) {
    // The reader's own dashboards are a dashboard like any other, and which
    // one is the subject -- the same `#/dashboard/<name>/<subject>` shape the
    // four built screens already take.
    if (name === CUSTOM) {
      return args.address ? openBoard(args.address) : openSaved();
    }
    const mine = ++drawing;
    state.open = null;
    state.board = null;
    say(parts.thread);
    await sessions();
    if (stale(mine)) return null;
    if (!COMPOSITIONS[name]) {
      say(parts.head, el('h2', {}, 'no such page'));
      return null;
    }
    say(parts.head,
      el('h2', {}, name),
      el('p', { class: 'chat-note' }, HEADLINE[name] || ''));
    const host = el('div', { class: 'chat-surface pagebody' });
    parts.thread.append(host);
    const composition = await COMPOSITIONS[name](
      routeOf(globalThis.location.hash).args, reads, PAGE_OWNER);
    if (stale(mine)) return null;
    const drawn = await drawComposition(host, composition, `page:${name}`,
      { at: { kind: 'dashboard', id: name }, said: BOUND_NOW });
    startFollowing(drawn.surfaceId, drawn.render, drawn.follows);
    return drawn;
  }

  /** One address as the main panel: the standalone `#/thing/<address>` route,
   *  inside this app. The same composition the right panel draws, which is the
   *  point -- a reader who wants it wide and a reader who wants it beside the
   *  thread are looking at one thing. */
  async function openThing(address) {
    const mine = ++drawing;
    state.open = null;
    state.board = null;
    say(parts.thread);
    await sessions();
    if (stale(mine)) return null;
    say(parts.head,
      el('h2', {}, 'a thing'),
      el('p', { class: 'chat-note' }, String(address)));
    const host = el('div', { class: 'chat-surface pagebody' });
    parts.thread.append(host);
    const composition = await thingComposition(address, reads);
    if (stale(mine)) return null;
    return drawComposition(host, composition, `thing:${address}`,
      { at: { kind: 'thing', id: address }, said: BOUND_NOW });
  }

  /** THE RIGHT PANEL: one address beside whatever is already on screen.
   *
   *  **Nothing behind it is touched.** The thread is a different element of
   *  this document; it is not re-rendered, it is not re-bound, its scroll is
   *  not reset, and the turn in the store is not read or written. That is the
   *  whole reason this is a panel in one app rather than a page in another.
   */
  /** The boundary, and the one button that takes it to its limit.
   *
   *  The width is the reader's, so it is kept in their browser rather than in
   *  the record or beside the agent: it is a reading preference, not anything
   *  a tool said, and it must not travel to anyone else's screen. Wired once,
   *  here, because a handle re-wired on every route change is a handle with
   *  several listeners on it.
   */
  function widening() {
    const railOf = () => (parts.rail ? parts.rail.getBoundingClientRect().width : 252);
    const setWidth = (want) => {
      const w = panelWidth(want, window.innerWidth, railOf());
      if (parts.app) parts.app.style.setProperty('--panel-w', `${w}px`);
      try { window.localStorage.setItem('vista:panel-w', String(w)); } catch (_) { /* a reader who blocks storage still gets a panel */ }
      return w;
    };
    let saved = null;
    try { saved = window.localStorage.getItem('vista:panel-w'); } catch (_) { saved = null; }
    if (saved) setWidth(Number(saved));

    if (parts.panelEdge) {
      parts.panelEdge.addEventListener('pointerdown', (ev) => {
        ev.preventDefault();
        if (parts.app) parts.app.classList.add('widening');
        // The panel's right edge is the window's right edge, so the width the
        // reader is asking for is simply how far the pointer is from it.
        const move = (e) => setWidth(window.innerWidth - e.clientX);
        const done = () => {
          window.removeEventListener('pointermove', move);
          window.removeEventListener('pointerup', done);
          if (parts.app) parts.app.classList.remove('widening');
        };
        window.addEventListener('pointermove', move);
        window.addEventListener('pointerup', done);
      });
    }

    if (parts.panelWide) {
      parts.panelWide.addEventListener('click', () => {
        // Not 'full screen': a panel that filled the window would have
        // replaced the screen it was opened beside, and the reason it exists
        // is that it does not. This is as wide as a panel may be, and pressing
        // it again gives the reader their narrow panel back.
        const cap = panelCap(window.innerWidth, railOf());
        const now = parts.panel ? parts.panel.getBoundingClientRect().width : 0;
        setWidth(Math.abs(now - cap) < 2 ? PANEL_MIN : cap);
      });
    }
  }

  /** The rail's own two gestures, wired once. The fold is read back out of
   *  the reader's browser here, and written back there on every press: the
   *  same discipline the panel's width keeps, for the same reason. */
  function railing() {
    const keep = (folded) => {
      try { window.localStorage.setItem(RAIL_FOLDED, folded ? 'yes' : 'no'); }
      catch (_) { /* a reader who blocks storage still gets a rail he can fold */ }
    };
    const wired = wireRail(
      { menu: parts.menu, fold: parts.railFold, scrim: parts.scrim,
        rail: parts.rail },
      {
        dress: (how) => {
          state.folded = how.folded;
          state.drawer = how.drawer;
          dressApp();
        },
        remember: keep,
      });
    let said = null;
    try { said = window.localStorage.getItem(RAIL_FOLDED); } catch (_) { said = null; }
    wired.start(said === 'yes');
    return wired;
  }

  async function dig(address) {
    const mine = ++digging;
    state.digging = address || null;
    if (parts.panelClose) parts.panelClose.setAttribute('href', hrefOf(at()));
    if (!parts.panel) return null;
    if (!address) {
      parts.panel.setAttribute('hidden', 'hidden');
      dressApp();
      say(parts.panelBody);
      say(parts.panelWhat);
      return null;
    }
    parts.panel.removeAttribute('hidden');
    dressApp();
    // The address, whole, as the panel's own subject line.
    say(parts.panelWhat, el('span', { class: 'panel-address' }, String(address)));
    say(parts.panelBody, el('p', { class: 'chat-note' }, 'reading the record…'));
    const composition = await thingComposition(address, reads);
    if (mine !== digging) return null;
    say(parts.panelBody);
    return drawComposition(parts.panelBody, composition, `open:${address}`,
      { at: at(), said: BOUND_NOW });
  }

  /** Everything saved, as items. The index of the saved screens.
   *
   *  **A list of names in a rail is not a place.** A reader who keeps several
   *  dashboards needs somewhere that shows them all -- how many widgets each
   *  holds and when it was started -- before they pick one, and a rail row
   *  twelve pixels tall cannot say that.
   */
  async function openSaved() {
    state.board = null;
    say(parts.thread);
    const body = await (await fetch('/chat/dashboards')).json();
    const all = body.dashboards || [];
    say(parts.head,
      el('h2', {}, 'custom'),
      el('p', { class: 'chat-note' },
        `${all.length} ${all.length === 1 ? 'dashboard' : 'dashboards'} you built · `
        + 'each one binds its widgets again every time it is opened'));
    if (!all.length) {
      parts.thread.append(el('p', { class: 'chat-note' },
        'nothing here yet — ask something, then pin a widget out of the '
        + 'answer and the dashboard you pin it to appears here'));
      return null;
    }
    // **A list, not a wall of cards.** These are things to pick, and a row
    // reading name · how many widgets · when it was started is read in one
    // pass down the left edge; a grid of boxes makes the eye hunt for the one
    // name it came for.
    parts.thread.append(el('div', { class: 'savedlist' },
      ...all.map((board) => el('a', {
        class: 'saveditem', href: `#/dashboard/custom/${board.id}`,
      },
        el('span', { class: 'saveditem-name' }, board.name),
        el('span', { class: 'saveditem-n' },
          `${board.pinned} ${board.pinned === 1 ? 'widget' : 'widgets'}`),
        el('span', { class: 'saveditem-at' }, board.opened_at || '')))));
    await sessions();
    return all;
  }

  /** Open a board: every pinned widget, bound NOW, on the grid he left it on.
   *
   *  **The opposite of a thread, on purpose.** A thread replays what was bound
   *  then; a board binds fresh every time it is opened, because the question
   *  it was pinned with is "keep showing me this", and that question is only
   *  answered by today's numbers. The composition is the same in both; which
   *  moment fills it is the whole difference.
   *
   *  The LAYOUT, by contrast, is the reader's and is replayed exactly: the
   *  board read carries the newest appended geometry for each pin, and a pin
   *  nobody has arranged is given a default place here rather than in the
   *  store, so "he put it there" and "we had to put it somewhere" stay two
   *  different facts.
   */
  async function openBoard(id) {
    const mine = ++drawing;
    state.board = id;
    state.open = null;
    say(parts.thread);
    const got = await fetch(`/chat/dashboards/${encodeURIComponent(id)}/surface`);
    if (stale(mine)) return null;
    if (!got.ok) {
      say(parts.head, el('h2', {}, 'no such dashboard'));
      await sessions();
      return null;
    }
    const body = await got.json();
    if (stale(mine)) return null;
    const surfaces = body.surfaces || (body.messages ? [body] : []);
    const columns = body.columns || COLUMNS;
    say(parts.head,
      // The board's own name, which the read carries under `dashboard` --
      // falling back to the id showed a reader the slug, which is a name
      // the store made and nobody chose.
      el('h2', {}, (body.dashboard || {}).name || body.name || id),
      el('p', { class: 'chat-note' },
        `${surfaces.length} pinned · bound ${body.bound_at} · `
        + 'every value here was read just now, not when it was pinned'),
      el('p', { class: 'chat-note board-arrange' },
        'drag a tile to move it · drag its top-right corner to resize it · '
        + 'where you leave it is where it will be'),
      // **Binding again is an ACTION, not a link to where you already are.**
      // This was an anchor to the hash the reader is already on with an empty
      // `onclick` attribute beside it, which threw inside `el` before the
      // header was ever written -- so the board route drew the screen before
      // it and said nothing was wrong. A board is the one screen whose whole
      // job is *today*, so asking for today again has to work.
      el('a', { class: 'chat-new', href: '#',
                onclick: (ev) => { ev.preventDefault(); openBoard(id); } },
        'bind again'));

    const grid = el('div', { class: 'boardgrid' });
    grid.setAttribute('style',
      `grid-template-columns:repeat(${columns},minmax(0,1fr))`);
    parts.thread.append(grid);

    //: What is on the board right now: one entry per tile, each holding the
    //: element the widget was bound into and the geometry it is drawn at. The
    //: saved geometry is remembered beside it so only what actually MOVED is
    //: appended on release -- a board of six tiles must not append six entries
    //: because one of them was nudged.
    const entries = [];
    const saved = new Map();

    /** Append the geometry of every tile that is not where it was saved.
     *
     *  One request per moved tile, and none for a tile that did not move.
     *  Nothing is re-bound and nothing is re-fetched: the board on screen is
     *  already right, and this is only the file catching up with it. */
    async function save() {
      const moved = entries.filter((one) => {
        const was = saved.get(one.seq);
        return !was || was.x !== one.place.x || was.y !== one.place.y
          || was.w !== one.place.w || was.h !== one.place.h;
      });
      for (const one of moved) {
        const answer = await fetch(
          `/chat/dashboards/${encodeURIComponent(id)}/pins/${one.seq}/place`,
          {
            method: 'POST',
            headers: { 'content-type': 'application/json' },
            // Geometry and nothing else. The store refuses a fifth key by
            // name, for the same reason it refuses a pin carrying a value.
            body: JSON.stringify(one.place),
          });
        if (answer.ok) saved.set(one.seq, { ...one.place });
      }
      return moved.length;
    }

    /** Take a tile off the board: append the removal, drop the element.
     *
     *  **The chat turn it was pinned out of is not touched**, here or in the
     *  store -- the removal is a row in the dashboard file and nothing else.
     *  The board is not re-opened either: the other tiles are already bound
     *  and re-reading them would cost the reader a screen of re-fetching to
     *  answer a question he did not ask. */
    async function remove(seq) {
      const answer = await fetch(
        `/chat/dashboards/${encodeURIComponent(id)}/pins/${seq}/remove`,
        { method: 'POST', headers: { 'content-type': 'application/json' },
          body: JSON.stringify({ why: 'taken off the board' }) });
      if (!answer.ok) return false;
      const which = entries.findIndex((one) => one.seq === seq);
      if (which !== -1) {
        entries[which].node.remove();
        entries.splice(which, 1);
      }
      arrange(entries, null, columns);
      await boards();
      return true;
    }

    surfaces.forEach((surface, index) => {
      const place = clamp(surface.place || defaultPlace(index, columns), columns);
      const tile = boardTile(surface, place, { onRemove: remove });
      grid.append(tile.node);
      if (surface.refused) {
        tile.host.append(refusalOf(surface.refused));
      } else {
        const render = rendererFor(state.catalog, state.api,
          { surface: tile.host }, { at: { kind: 'saved', id }, said: BOUND_NOW });
        for (const message of surface.messages || []) render.handle(message);
      }
      const entry = { seq: tile.seq, node: tile.node, place, host: tile.host };
      entries.push(entry);
      if (surface.place) saved.set(tile.seq, { ...place });
    });
    arrange(entries, null, columns);
    for (const entry of entries) {
      wireTile(entry, { grid, entries, columns, save });
    }

    if (!surfaces.length) {
      parts.thread.append(el('p', { class: 'chat-note' },
        'nothing pinned here yet'));
    }
    await sessions();
    return body;
  }

  /** Open a thread: every turn of it, replayed. No provider and no record. */
  async function open(id) {
    const mine = ++drawing;
    state.open = id;
    state.board = null;
    say(parts.thread);
    if (!id) {
      say(parts.head, el('h2', {}, 'a new thread'),
        el('p', { class: 'chat-note' },
          'ask a question and Vista composes the answer out of widgets it '
          + 'already knows how to draw.'));
      await sessions();
      return;
    }
    const got = await fetch(`/chat/sessions/${encodeURIComponent(id)}`);
    if (stale(mine)) return null;
    if (!got.ok) {
      say(parts.head, el('h2', {}, 'no such thread'));
      await sessions();
      return;
    }
    const body = await got.json();
    if (stale(mine)) return null;
    state.api = body.api || state.api;
    say(parts.head,
      el('h2', {}, body.session.title),
      el('p', { class: 'chat-note' },
        `opened ${body.session.opened_at} · ${body.session.turns} `
        + `${body.session.turns === 1 ? 'turn' : 'turns'}, replayed from `
        + 'the store'));
    for (const turn of body.turns || []) {
      parts.thread.append(
        replayTurn(state.catalog, state.api, turn, { kind: 'thread', id }).view.node);
    }
    await sessions();
    parts.thread.scrollTop = parts.thread.scrollHeight;
    return body;
  }

  /** Ask, and put what comes back on screen in the order it comes back.
   *
   *  The turn is APPENDED. Nothing already in the thread is touched, which is
   *  what makes a second question a second answer rather than a redraw. */
  /** Pin a composition to a board, making the board if it is a new name.
   *
   *  Two requests on purpose: a dashboard is a thing with a name and a route,
   *  so it is created as one rather than conjured as a side effect of a pin.
   *  A name that already exists answers 409 and the pin goes to it anyway --
   *  "already there" is the outcome the reader asked for. */
  async function pin(name, composition, view) {
    const made = await fetch('/chat/dashboards', {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ name }),
    });
    let board = await made.json();
    if (!made.ok) {
      // **A board that already exists is the outcome the reader asked for.**
      // The id is the board's own, never one this page works out from the
      // name: making an id out of a name is the page deciding what something
      // is called in the store, which is the store's business.
      const all = await (await fetch('/chat/dashboards')).json();
      board = (all.dashboards || []).find((one) => one.name === name) || {};
    }
    const id = board.id;
    if (!id) throw new Error(`no dashboard called ${name}, and it would not be made`);
    const pinned = await fetch(
      `/chat/dashboards/${encodeURIComponent(id)}/pins`,
      {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({
          composition,
          // **Which question this came from, carried with it.** A widget on a
          // dashboard a month later is a shape with no reason attached unless
          // the board remembers what was being asked when it was kept.
          asked: (view && view.asked) || '',
          turn: (view && view.turn) || null,
        }),
      });
    if (!pinned.ok) {
      const why = await pinned.json().catch(() => ({}));
      throw new Error(why.error || `the board answered ${pinned.status}`);
    }
    return id;
  }

  async function ask(question) {
    if (state.asking) return;
    let id = state.open;
    if (!id) {
      // **The first question is the thread's title.** A thread named by its
      // own opening question needs no naming step and cannot be named
      // something other than what it is about.
      const made = await fetch('/chat/sessions', {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ title: question }),
      });
      const opened = await made.json();
      if (!made.ok) {
        parts.thread.append(refusalOf(opened.error || 'the thread would not open'));
        return;
      }
      id = opened.id;
      state.open = id;
      // The thread is a PLACE now, so the place the router holds must say so
      // too -- otherwise the next hash read would call this a change of place
      // and redraw the turn that is still streaming into it.
      state.kind = 'thread';
      state.id = id;
      // The hash is set without reloading: the thread is now a place, and a
      // reader who reloads gets it back.
      if (globalThis.history && globalThis.history.replaceState) {
        globalThis.history.replaceState(null, '', `#/thread/${id}`);
      }
      say(parts.head, el('h2', {}, question),
        el('p', { class: 'chat-note' }, 'a new thread'));
    }

    state.asking = true;
    parts.send.setAttribute('disabled', 'disabled');
    const view = turnFrame(question);
    parts.thread.append(view.node);
    const render = rendererFor(state.catalog, state.api, view,
      { at: { kind: 'thread', id } });
    // What the agent composed, kept so the turn can be PINNED: a board takes
    // the composition and binds it fresh, so this is the only part a pin needs.
    const composed = [];
    let streaming = null;
    let streamed = '';

    try {
      const answer = await fetch(`/chat/sessions/${encodeURIComponent(id)}/ask`, {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ question }),
      });
      if (!answer.ok || !answer.body) {
        view.prose.append(refusalOf(`the chat process answered ${answer.status}`));
        return;
      }
      const reader = answer.body.getReader();
      const decode = new TextDecoder();
      let buffer = '';
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decode.decode(value, { stream: true });
        const { frames, rest } = parseFrames(buffer);
        buffer = rest;
        for (const { name, data } of frames) {
          if (name === 'tool') {
            view.work.append(callRowOf(data));
          } else if (name === 'result') {
            answerCall(view.work, data);
          } else if (name === 'started') {
            view.work.append(el('div', { class: 'work-row ok',
                                         'data-beat': String(nextBeat()) },
              el('span', { class: 'work-mark' }),
              el('span', { class: 'work-name' }, 'reading Vista'),
              el('span', { class: 'work-said' }, String(data.model || ''))));
          } else if (name === 'partial' || name === 'delta') {
            // The agent thinking out loud: ONE paragraph that grows, and a
            // preview rather than a transcript -- see `previewOf`.
            //
            // Two providers spell the same event differently and both land
            // here. `partial` is Claude Code's content-block delta; `delta` is
            // the warm `codex app-server`'s token stream. They are the same
            // thing to a reader -- words arriving before the message they add
            // up to -- so they grow the same node rather than each getting a
            // branch that would then have to be kept identical by hand.
            if (!streaming) {
              streaming = proseOf('');
              streamed = '';
              view.prose.append(streaming);
            }
            streamed += data.text || '';
            streaming.textContent = previewOf(streamed);
          } else if (name === 'text') {
            // **The whole message REPLACES its own preview.** The deltas and
            // the block they add up to are one sentence, and appending the
            // second beside the first would show a reader the same words
            // twice and make it look like the agent said them twice.
            if (streaming) streaming.textContent = String(data.text || '');
            else if (String(data.text || '').trim()) view.prose.append(proseOf(data.text));
            streaming = null;
          } else if (name === 'surface') {
            composed.push(data.message);
            render.handle(data.message);
          } else if (name === 'refusal' || name === 'broken') {
            view.prose.append(refusalOf(data.why));
          } else if (name === 'failed') {
            view.prose.append(refusalOf(`the turn failed · ${data.why}`));
          } else if (name === 'turn') {
            view.node.setAttribute('data-turn', String(data.turn.seq));
            view.turn = { session: data.turn.session, seq: data.turn.seq };
          }
          parts.thread.scrollTop = parts.thread.scrollHeight;
        }
      }
    } catch (err) {
      view.prose.append(refusalOf(`the stream stopped · ${err}`));
    } finally {
      state.asking = false;
      parts.send.removeAttribute('disabled');
      if (composed.length) view.node.append(pinControl(view, composed, pin));
      await sessions();
    }
    return view;
  }

  function send() {
    const question = String(parts.question.value || '').trim();
    if (!question) return;
    parts.question.value = '';
    parts.question.style.height = '';
    ask(question);
  }

  parts.form.addEventListener('submit', (event) => {
    event.preventDefault();
    send();
  });

  // **Enter sends, shift-enter breaks the line.** It is a textarea so a long
  // question can have paragraphs in it, and a textarea's own Enter is a
  // newline -- which in a chat means every message costs a reach for the
  // mouse. The IME check is not optional: while Korean is being composed,
  // Enter COMMITS the syllable, and sending there would cut a word in half
  // and post it.
  parts.question.addEventListener('keydown', (event) => {
    if (event.key !== 'Enter' || event.shiftKey) return;
    if (event.isComposing || event.keyCode === 229) return;
    event.preventDefault();
    send();
  });

  // The box grows with what is in it, up to a point, so a written-out question
  // is readable while being written and the thread never loses half the screen.
  parts.question.addEventListener('input', () => {
    parts.question.style.height = 'auto';
    parts.question.style.height = `${Math.min(parts.question.scrollHeight, 180)}px`;
  });

  /** One reader for every place this app can be, and for the panel beside it.
   *
   *  **The place and the panel are answered separately, and that is the whole
   *  of the freeze.** Opening, changing or closing the right panel leaves
   *  `state.kind` and `state.id` alone, so nothing re-renders the thread: the
   *  turns on screen are the nodes that were already there, the store is not
   *  read, and a reader keeps their scroll. Only a change of PLACE draws a
   *  place.
   */
  async function go(hash) {
    const there = routeOf(hash);
    // **Choosing something closes the drawer.** On a phone the rail is over
    // the conversation, and a reader who has just picked a thread wants the
    // thread rather than the list he picked it from. It is said here as well
    // as on the rail's own press, because a place can be reached without a
    // press -- the shell sets the hash itself when a new thread is opened.
    if (railed) railed.close();
    // **Everything clicked inside a widget opens BESIDE the screen, never
    // over it.** The main panel holds root screens -- a thread, a dashboard,
    // a thing opened on purpose -- and a row inside a widget is not one of
    // those: it is a glance sideways, and replacing the screen with it costs
    // the reader the place they were reading from. Installed here rather than
    // in the widgets because a component that chose its own destination would
    // be a component that knows what app it is in.
    addressesOpenAt((address) => openHref(
      there.kind === 'new' ? { kind: 'new', id: null } : there, address));
    // **A dashboard opened ON a subject is a different screen.** Comparing
    // only kind and id meant `#/dashboard/custom/<board>` and
    // `#/dashboard/custom` looked like the same place, so clicking one of the
    // reader's own dashboards left the index on screen and nothing said why.
    const subject = there.args ? (there.args.address || null) : null;
    if (there.kind !== state.kind || there.id !== state.id
        || subject !== state.subject) {
      state.subject = subject;
      stopFollowing();
      state.kind = there.kind;
      state.id = there.id;
      try {
        if (there.kind === 'saved') {
          // `#/saved` and `#/board/<id>` were this app's words for a day and a
          // bookmark outlives a word, so they still answer -- as the custom
          // dashboard, which is where the thing they name now lives.
          await openPage(CUSTOM, { address: there.id || null });
        } else if (there.kind === 'dashboard') await openPage(there.id, there.args);
        else if (there.kind === 'thing') await openThing(there.id);
        else await open(there.kind === 'thread' ? there.id : null);
      } catch (whyNot) {
        // **A screen that could not be drawn says so, in place.** This threw
        // once -- a board whose header could not be built -- and what a reader
        // saw was the previous screen, still headed and still wrong, with
        // nothing anywhere admitting that the thing they clicked never
        // happened.
        say(parts.head, el('h2', {}, `${there.kind} · ${there.id || ''}`));
        say(parts.thread, refusal('this screen could not be drawn',
                                  String(whyNot && whyNot.stack ? whyNot.stack : whyNot),
                                  []));
      }
    }
    if (there.open !== state.digging) await dig(there.open);
    return null;
  }

  globalThis.addEventListener('hashchange', () => {
    go(globalThis.location.hash);
  });

  // **The shell is handed out, not hidden.** A browser-driven check needs to
  // reach the same functions a click reaches, and a shell whose only interface
  // is a mouse is a shell nobody can prove anything about.
  const shell = { state, open, openBoard, openSaved, openPage, openThing, dig, boards,
                  railPages, ask, sessions, go, rail: null, ready: null };
  globalThis.vistaChat = shell;

  widening();
  railed = railing();
  shell.rail = railed;

  shell.ready = (async () => {
    state.catalog = await loadCatalog();
    await go(globalThis.location.hash);
    return shell;
  })();
  return shell;
}

// Boot only in a browser. `node` imports this module to exercise the logic
// above against a fake document, and booting a shell against one would be
// starting a screen nobody asked for.
if (typeof document !== 'undefined'
    && typeof document.getElementById === 'function') {
  start();
}

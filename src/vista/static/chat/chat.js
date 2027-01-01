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
 * ## The live view is a LINK
 *
 * Every widget holding an address gets a small link to that address's own page
 * -- the `#/thing/<address>` route the four pages already established as a
 * thing's identity. It is a link and never a refresh: what the widget said
 * then and what the address says now are both reachable and must never be
 * confused for each other. The link opens in its own tab, which is also why
 * following it cannot disturb the stored turn.
 *
 * The page it points at is served by the OTHER process, so the href has to be
 * absolute; the chat process tells the shell that address, because the chat
 * process is the only one that knows it.
 */

import { loadCatalog, Renderer } from '../core/a2ui.js';
import { WIDGETS } from '../core/widgets.js';
import { el } from '../core/parts.js';

// ------------------------------------------------------------- the clock
//
// **A monotonic beat, not a timestamp.** What has to be provable is the ORDER
// two things reached the screen in, and a wall clock at millisecond resolution
// makes two events in the same tick look simultaneous. A counter cannot.

let beat = 0;
export const nextBeat = () => (beat += 1);

// -------------------------------------------------------- the live link

/** Where a widget's address is shown live. The pages' own route, absolute.
 *
 *  Not assembled from parts of the address: the address is passed whole, as
 *  the one opaque string it is, exactly as `addressLink` in `parts.js` does. */
export const liveHref = (api, address) =>
  `${String(api || '').replace(/\/+$/, '')}/#/thing/${address}`;

/** The widget set, each renderer wrapped so what it drew carries its live link.
 *
 *  Done HERE rather than in `widgets.js` for one reason: a widget is also drawn
 *  on a page, where `#/thing/<address>` is already the document it is in and a
 *  link to the current page would be noise. The chat is the one place a widget
 *  is somewhere else, so the chat is where it is told the way back.
 *
 *  A component with no `address` property -- a container, a note -- gets
 *  nothing, which is right: there is no thing for it to be a view of. */
export function withLiveViews(widgets, api) {
  const out = {};
  for (const [name, draw] of Object.entries(widgets)) {
    out[name] = (props, data, helpers) => {
      const node = draw(props, data, helpers);
      const address = props && props.address;
      if (!address || !node || !node.setAttribute) return node;
      node.setAttribute('data-address', String(address));
      node.append(el('div', { class: 'livelink' },
        el('a', { class: 'livelink-a', href: liveHref(api, address),
                  target: '_blank', rel: 'noreferrer',
                  title: `open ${address} as it is now` },
          'live view ↗'),
        el('span', { class: 'livelink-said' },
          'this widget shows what Vista bound when the answer was given')));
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
export function rendererFor(catalog, api, view) {
  return new Renderer({
    catalog,
    widgets: withLiveViews(WIDGETS, api),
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
export function replayTurn(catalog, api, turn) {
  const about = turn.about || {};
  const view = turnFrame(turn.asked, { frozen: true, at: turn.at });
  for (const call of about.calls || []) {
    const row = callRowOf(call);
    row.className = 'work-row done';
    view.work.append(row);
  }
  for (const said of about.said || []) view.prose.append(proseOf(said));
  for (const why of about.refusals || []) view.prose.append(refusalOf(why));

  const render = rendererFor(catalog, api, view);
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
export function threadRow(session, open) {
  return el('a', {
    class: `thread${session.id === open ? ' on' : ''}`,
    href: `#/thread/${session.id}`,
    'data-session': session.id,
    title: session.title,
  },
    el('span', { class: 'thread-hash' }, '#'),
    el('span', { class: 'thread-title' }, session.title),
    el('span', { class: 'thread-n' },
      `${session.turns} ${session.turns === 1 ? 'turn' : 'turns'}`));
}

// ------------------------------------------------------------- the shell

/** Read the thread id out of the hash. One route, and it is a link. */
export function threadOf(hash) {
  const found = /^#\/thread\/(.+)$/.exec(String(hash || ''));
  return found ? found[1] : null;
}

/** Read a board id out of the hash. The second place this shell can be. */
export function boardOf(hash) {
  const found = /^#\/board\/(.+)$/.exec(String(hash || ''));
  return found ? found[1] : null;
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
    href: `#/board/${board.id}`,
  }, el('span', { class: 'thread-title' }, board.name),
     el('span', { class: 'thread-turns' },
       `${board.pinned} pinned`));
}

export function start(where = document) {
  const parts = {
    threads: where.getElementById('threads'),
    boards: where.getElementById('boards'),
    thread: where.getElementById('thread'),
    head: where.getElementById('head'),
    foot: where.getElementById('foot'),
    form: where.getElementById('ask'),
    question: where.getElementById('question'),
    send: where.getElementById('send'),
  };

  const state = { catalog: null, api: '', open: null, board: null, asking: false };

  const say = (node, ...body) => node.replaceChildren(...body.filter(Boolean));

  async function sessions() {
    const got = await fetch('/chat/sessions');
    const body = await got.json();
    state.api = body.api || state.api;
    say(parts.threads,
      ...(body.sessions || []).map((s) => threadRow(s, state.open)));
    await boards();
    say(parts.foot, el('span', {},
      `${(body.sessions || []).length} threads · the live view opens `,
      el('a', { class: 'livelink-a', href: state.api, target: '_blank',
                rel: 'noreferrer' }, 'the pages')));
    return body;
  }

  /** The boards, as they stand. Names and counts only -- never their values. */
  async function boards() {
    if (!parts.boards) return null;
    const got = await fetch('/chat/dashboards');
    const body = await got.json();
    const all = body.dashboards || [];
    say(parts.boards, ...(all.length
      ? all.map((b) => boardRow(b, state.board))
      : [el('p', { class: 'chat-note' },
          'no dashboards yet · pin a widget out of an answer')]));
    return body;
  }

  /** Open a board: every pinned widget, bound NOW.
   *
   *  **The opposite of a thread, on purpose.** A thread replays what was bound
   *  then; a board binds fresh every time it is opened, because the question
   *  it was pinned with is "keep showing me this", and that question is only
   *  answered by today's numbers. The composition is the same in both; which
   *  moment fills it is the whole difference.
   */
  async function openBoard(id) {
    state.board = id;
    state.open = null;
    say(parts.thread);
    const got = await fetch(`/chat/dashboards/${encodeURIComponent(id)}/surface`);
    if (!got.ok) {
      say(parts.head, el('h2', {}, 'no such dashboard'));
      await sessions();
      return null;
    }
    const body = await got.json();
    const surfaces = body.surfaces || (body.messages ? [body] : []);
    say(parts.head,
      el('h2', {}, body.name || id),
      el('p', { class: 'chat-note' },
        `${surfaces.length} pinned · bound ${body.bound_at} · `
        + 'every value here was read just now, not when it was pinned'),
      el('a', { class: 'chat-new', href: `#/board/${id}`,
                onclick: '' }, 'bind again'));
    for (const surface of surfaces) {
      const host = el('div', { class: 'chat-surface pinned' });
      parts.thread.append(host);
      if (surface.refused) {
        host.append(refusalOf(surface.refused));
        continue;
      }
      const render = rendererFor(state.catalog, state.api, { surface: host });
      for (const message of surface.messages || []) render.handle(message);
      // **What it was pinned for, kept with it.** A widget on a board a month
      // later is a shape with no reason attached unless the board can say what
      // was being asked when somebody decided to keep watching it.
      host.append(el('div', { class: 'chat-note' },
        `pinned ${surface.at}`,
        (surface.about || {}).asked ? ` · asked: ${surface.about.asked}` : ''));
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
    if (!got.ok) {
      say(parts.head, el('h2', {}, 'no such thread'));
      await sessions();
      return;
    }
    const body = await got.json();
    state.api = body.api || state.api;
    say(parts.head,
      el('h2', {}, body.session.title),
      el('p', { class: 'chat-note' },
        `opened ${body.session.opened_at} · ${body.session.turns} `
        + `${body.session.turns === 1 ? 'turn' : 'turns'}, replayed from `
        + 'the store'));
    for (const turn of body.turns || []) {
      parts.thread.append(replayTurn(state.catalog, state.api, turn).view.node);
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
    const render = rendererFor(state.catalog, state.api, view);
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
          } else if (name === 'partial') {
            // The agent thinking out loud: ONE paragraph that grows, and a
            // preview rather than a transcript -- see `previewOf`.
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

  parts.form.addEventListener('submit', (event) => {
    event.preventDefault();
    const question = String(parts.question.value || '').trim();
    if (!question) return;
    parts.question.value = '';
    ask(question);
  });

  /** One reader for both places this shell can be. */
  function go(hash) {
    const board = boardOf(hash);
    if (board) return board === state.board ? null : openBoard(board);
    const id = threadOf(hash);
    return (id === state.open && !state.board) ? null : open(id);
  }

  globalThis.addEventListener('hashchange', () => {
    go(globalThis.location.hash);
  });

  // **The shell is handed out, not hidden.** A browser-driven check needs to
  // reach the same functions a click reaches, and a shell whose only interface
  // is a mouse is a shell nobody can prove anything about.
  const shell = { state, open, openBoard, boards, ask, sessions, go, ready: null };
  globalThis.vistaChat = shell;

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

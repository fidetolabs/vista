/* The widgets: one renderer per catalog entry, and not one more.
 *
 * **An advertised component with no renderer is a promise the catalog cannot
 * keep**, and a renderer nothing advertises is a thing the agent can never ask
 * for. So this file and `catalog.py` are edited in one change and a test walks
 * both directions; `WIDGETS` below has exactly the keys `CATALOG` has.
 *
 * Every function here has the same shape and the same three rules.
 *
 *   (properties, data, helpers) -> DOM node
 *
 * 1. IT DOES NOT FETCH. There is no `api` in scope on purpose. The values a
 *    widget shows were bound by Vista, server-side, after the agent finished
 *    composing -- that binding IS the product's safety claim, and a widget
 *    that could read for itself would be a second, unaudited path to the
 *    screen.
 * 2. IT DOES NOT COMPUTE. No sums, no ratios, no counts of anything but the
 *    rows it was handed. If a number is wanted that nobody stated, the
 *    question is which fold should be reporting it.
 * 3. A VALUE NOBODY BOUND IS NOT A ZERO. `helpers.awaiting(slot)` draws the
 *    binding path, because a dash and a zero both read as *the record says so*.
 *
 * ## What each entry asks the binder for
 *
 * The data model is flat and keyed `<component id>/<slot>`. The slots are the
 * contract between the binder and these renderers:
 *
 *   Thing, ToolCard, MetricChart   `thing`     one resolve body
 *   ThingList                      `found`     rows, as search returns them
 *   RunActivity                    `run`       the run's own resolve body
 *   RunActivity, CallList,         `events`    a slice of the record
 *     Statements, LiveTail
 *   ServerList                     `servers`   each server, with the tools it
 *                                              declared nested inside it
 *   FilingSection, MetricChart,    `content`   an artifact, as content answers
 *     MetricTable
 *   Lineage                        `graph`     nodes and edges around the root
 *
 * Nothing here knows which read filled a slot, and nothing here knows a tool's
 * name -- a widget draws what an address says it is, exactly as a page does.
 */

import {
  addressLink, callRow, contentOf, dataTable, el, graphSvg, hopWalk, kindTag, kv,
  logTable, panel, pill, rowsOf, serverPanel, statusMark,
} from './parts.js';

/** The title bar of a bound widget: what it is, and the way back to the thing
 *  itself. **Every widget carries a link to its canonical route** -- a widget
 *  in a frozen turn must be openable live, and the route is the identity the
 *  pages already established for that. */
const titleOf = (address) => (address ? addressLink(address, null) : null);

/** A widget whose values have not arrived yet still occupies its place and
 *  still says which address it is waiting on. */
const unbound = (h, slot, note) => el('div', { class: 'empty' },
  note || 'waiting for Vista to bind this', ' · ', h.awaiting(slot));

/** What the record stated about a thing, minus the fields that are drawn as
 *  something other than a fact. */
const statedFacts = (said, skip = []) => Object.entries(said)
  .filter(([k]) => !['title', 'live', 'live_probe'].concat(skip).includes(k))
  .map(([k, v]) => [k, typeof v === 'object' ? JSON.stringify(v) : v]);

const saidOf = (about) => (about && about.attributes && about.attributes.values) || {};

// ----------------------------------------------------------- containers
//
// A container holds no data and names no address: its whole job is the
// arrangement, which is the one thing the agent is actually allowed to decide.

const Column = (props, data, h) => el('div', { class: 'wcolumn' }, ...h.children());

const Row = (props, data, h) => el('div', { class: 'wrow' }, ...h.children());

// ----------------------------------------------------------- commentary
//
// **Prose plainly, evidence in panels.** The agent's sentences are rendered
// without a panel around them precisely so they do not look like a reading:
// a reader must be able to tell at a glance which marks on the screen came out
// of the record and which came out of a model. This is the rendering half of
// the rule that the agent may not speak values.

const Note = (props) => el('p', { class: 'note' }, props.text || '');

// --------------------------------------------------------------- things

const Thing = (props, data, h) => {
  const about = h.bound('thing');
  if (!about) return panel(titleOf(props.address), null, unbound(h, 'thing'));
  const said = saidOf(about);
  const facts = statedFacts(said);
  return panel(titleOf(about.identity || props.address), about.kind || null,
    el('div', { class: 'panel-b' },
      about.title ? el('div', { class: 'sub' }, about.title) : null,
      pill(about.status),
      facts.length ? kv(facts) : null,
      about.known === false
        ? el('div', { class: 'unreachable' },
          `Vista has never been told about this.\n${about.why || ''}`)
        : null),
    // Relations are shown only when the agent asked for them: "what is this"
    // and "what is this connected to" are two questions, and answering both
    // every time buries the first under the second.
    props.relations && (about.relations || []).length
      ? el('div', { class: 'rows' }, about.relations.map((r) => el('div', { class: 'row' },
        el('span', { class: 'edge' }, r.via ? `${r.edge} · via ${r.via}` : r.edge),
        kindTag(r.kind),
        addressLink(r.address, r.title))))
      : null);
};

const ThingList = (props, data, h) => {
  const found = h.bound('things');
  // **A list of one kind is headed by that kind.** The hand-built financials
  // and research pages drew a panel per kind called `project`, `company`,
  // `table`, `algorithm`; composed, all three became a panel called `things`
  // three times over, which tells a reader nothing about which list they are
  // looking at. `kind` is a property the composition stated, so using it as
  // the heading invents nothing.
  const heading = props.kind || 'things';
  // **Both halves of the question, or the list says the wrong one.** Three
  // lists narrowed to three different kinds all read "matching qanat:" when
  // the note preferred the query, which made one page look like it was
  // showing the same list three times.
  const note = props.query ? `matching ${props.query}` : null;
  // **Ordered the way the work flows.** A list of tables in whatever order a
  // search returned them reads as unordered, and tables are not unordered:
  // raw.documents is read before normalized.facts, which is read before
  // metrics.pe. The position is `after`, which the search read answers out of
  // the edges the sources themselves wrote -- the same arithmetic that ranks
  // the kinds on the rail. No page states an order, and a list where anything
  // stands on no edge keeps the store's order exactly as it came, because a
  // thing with no position must not be given one.
  const inOrder = (rows) => {
    if (!Array.isArray(rows) || !rows.length) return rows;
    const placed = rows.filter((r) => r && typeof r.after === 'number');
    if (placed.length !== rows.length) return rows;
    return [...rows].sort((a, b) => (
      a.after === b.after
        ? String(a.address || '').localeCompare(String(b.address || ''))
        : a.after - b.after));
  };
  if (!found) return panel(heading, note, unbound(h, 'things'));
  return panel(heading, `${found.length}${note ? ` · ${note}` : ''}`,
    rowsOf(inOrder(found), 'nothing in the record matches'));
};

// ------------------------------------------------------- what an agent did

const RunActivity = (props, data, h) => {
  const events = h.bound('calls');
  const about = h.bound('run');
  const said = saidOf(about);
  if (!events) return panel(titleOf(props.address), null, unbound(h, 'calls'));
  // ONE ROW PER CALL, not per statement. A call reports twice -- running, then
  // finished -- and showing both reads as a stutter with numbers out of order.
  // The latest statement about a call IS the call's state, and `order` is the
  // agent's own count, so the sequence is the agent's and not this widget's.
  const latest = new Map();
  for (const event of events) latest.set(event.subject, event);
  const inOrder = [...latest.values()].sort(
    (a, b) => ((b.fields || {}).order ?? 0) - ((a.fields || {}).order ?? 0));
  const facts = statedFacts(said);
  return panel(titleOf(props.address),
    props.live ? 'following it as it goes' : (about && about.title) || null,
    facts.length ? el('div', { class: 'panel-b' }, kv(facts)) : null,
    inOrder.length
      ? el('div', { class: 'rows' }, inOrder.map(callRow))
      : el('div', { class: 'empty' }, 'this run has reported no call'));
};

const CallList = (props, data, h) => {
  const events = h.bound('calls');
  if (!events) return panel(titleOf(props.address), null, unbound(h, 'calls'));
  return panel(titleOf(props.address), `${events.length} calls`,
    events.length
      ? logTable(events)
      : el('div', { class: 'empty' }, 'this tool has never been called'));
};

const ToolCard = (props, data, h) => {
  const about = h.bound('thing');
  if (!about) return panel(titleOf(props.address), null, unbound(h, 'thing'));
  const said = saidOf(about);
  // **Where the algorithm is run goes FIRST, above its own documentation.**
  // Vista still executes nothing: the frame is the OWNER's simulator page,
  // fetched by the reader's browser from the owner's server, exactly as a live
  // chart is. It was built below the description, the parameter table and the
  // call list -- fourteen hundred pixels down a sidebar -- which is the same
  // as not being there: the reason a reader opens a tool at all is to run it.
  const runIt = said.live
    ? el('div', { class: 'runit' },
      el('iframe', { class: 'liveframe liveframe-page', src: said.live,
                     loading: 'lazy', sandbox: 'allow-scripts allow-same-origin',
                     referrerpolicy: 'no-referrer' }),
      el('div', { class: 'borrowed' },
        // The SERVER's own word for itself: the address lives in Vista's
        // namespace, so `owner` here would credit Vista with the page.
        `run it in ${said.server || about.owner} · `,
        el('a', { class: 'btn', href: said.live, target: '_blank',
                  rel: 'noreferrer' }, 'open it there')))
    : null;
  return panel(titleOf(about.identity || props.address),
    about.owner || null,
    runIt,
    el('div', { class: 'panel-b' },
      statusMark(about.status, null),
      said.description
        ? el('div', { class: 'doc' }, said.description)
        : el('div', { class: 'empty' }, 'its server stated no definition')),
    Array.isArray(said.parameters) && said.parameters.length
      ? dataTable(['name', 'type', 'required', 'what it is'],
        said.parameters.map((f) => [f.name, f.type,
          f.required ? 'required' : 'optional', f.description ?? null]))
      : null,
    // **Where the algorithm is run is a field the owner stated, so show it.**
    // Vista still executes nothing: the frame is the OWNER's own simulator
    // page, fetched by the reader's browser from the owner's server, exactly
    // as a live chart is. The tool card was the one place that had the URL in
    // the record and drew nothing with it, so the simulator existed and could
    // not be found from the tool it belongs to.
    // Vista reports and does not execute, so "can it be run from here" has one
    // honest answer: it is run where it lives, and this says where that is.
    el('div', { class: 'hint' }, 'Vista reports this call; it does not make it'));
};

/** The inventory: **one panel per server, its tools nested under it.**
 *
 *  Not one panel listing everything. The flat version of this widget drew
 *  servers and tools as sibling rows of a single `servers` panel and labelled
 *  each row with the sentence its owner wrote, which put the explanatory
 *  title where the name goes and left the tools reading as top-level rows of
 *  the page -- the two things the author reported. The arrangement itself is
 *  the answer to *which server declared this*, so it lives in `serverPanel`
 *  where the page and the widget share it and cannot drift apart.
 */
const ServerList = (props, data, h) => {
  const servers = h.bound('servers');
  if (!servers) return panel('servers', null, unbound(h, 'servers'));
  if (!servers.length) {
    return panel('servers', '0',
      el('div', { class: 'empty' }, 'no server has declared itself here'));
  }
  return el('div', { class: 'wcolumn' }, ...servers.map(serverPanel));
};

// -------------------------------------------------------------- evidence

const FilingSection = (props, data, h) => {
  const got = h.bound('content');
  if (!got) return panel(titleOf(props.address), null, unbound(h, 'content'));
  return panel(titleOf(props.address),
    (got.body && got.body.owner) || null,
    contentOf(props.address, got));
};

const MetricChart = (props, data, h) => {
  const got = h.bound('content');
  const about = h.bound('thing');
  const said = saidOf(about);
  // **Vista draws no chart.** The picture is the owner's own, borrowed whole:
  // when the owner says it is drawing one live at a URL, the frame is that URL
  // so a reader sees the same thing in Vista as in the tool, and otherwise the
  // still copy the content read returned. Never both -- one picture shown
  // twice asks the reader which of them to believe.
  const live = typeof said.live === 'string' ? said.live : null;
  const body = live
    ? el('div', {},
      el('iframe', { class: 'liveframe', src: live, loading: 'lazy',
                     sandbox: 'allow-scripts allow-same-origin',
                     referrerpolicy: 'no-referrer' }),
      el('div', { class: 'borrowed' }, `live from ${about.owner} · `,
        el('a', { class: 'btn', href: live, target: '_blank', rel: 'noreferrer' },
          `open it in ${about.owner}`)))
    : (got ? contentOf(props.address, got, about) : unbound(h, 'content'));
  return panel(titleOf(props.address),
    props.subject || (about && about.kind) || null, body);
};

const MetricTable = (props, data, h) => {
  const got = h.bound('content');
  const about = h.bound('thing');
  if (!got) return panel(titleOf(props.address), null, unbound(h, 'content'));
  return panel(titleOf(props.address), props.subject || null,
    contentOf(props.address, got, about));
};

const Lineage = (props, data, h) => {
  const graph = h.bound('graph');
  if (!graph) return panel('lineage', null, unbound(h, 'graph'));
  const nodes = (graph.nodes || []).length;
  const edges = (graph.edges || []).length;
  const hops = typeof props.depth === 'number' ? props.depth : 2;
  // The drawing while it is legible, the walk when it is not, and never
  // nothing: "too many to draw" leaves a reader worse off than an ugly picture.
  return panel('lineage', `${nodes} things · ${edges} edges`,
    titleOf(props.address),
    nodes <= 14 ? graphSvg(graph, props.address) : null,
    nodes <= 14
      ? null
      : el('div', { class: 'hint' },
        `${nodes} things within ${hops} hops — a drawing of that many crossings `
        + 'says less than the walk below, so here is the walk.'),
    hopWalk(graph, props.address, hops));
};

const Statements = (props, data, h) => {
  const events = h.bound('statements');
  if (!events) return panel('statements', null, unbound(h, 'statements'));
  return panel('statements',
    `${events.length}${props.source ? ` · from ${props.source}` : ''}`,
    props.address ? titleOf(props.address) : null,
    events.length ? logTable(events) : el('div', { class: 'empty' }, 'nothing matches'));
};

const LiveTail = (props, data, h) => {
  const events = h.bound('events');
  if (!events) return panel('now', null, unbound(h, 'events'));
  // The newest first, because the question this widget answers is *what just
  // happened*. The following itself belongs to the shell's one stream: a
  // widget opening a second connection would be a widget fetching.
  const newest = events.slice().reverse();
  return panel('now', String(events.length),
    props.address ? titleOf(props.address) : null,
    newest.length
      ? el('div', { class: 'rows' }, newest.map(callRow))
      : el('div', { class: 'empty' }, 'nothing has arrived yet'));
};

/** The catalog's keys, and the proof it keeps its promise. */
export const WIDGETS = {
  Column,
  Row,
  Note,
  Thing,
  ThingList,
  RunActivity,
  CallList,
  ToolCard,
  ServerList,
  FilingSection,
  MetricChart,
  MetricTable,
  Lineage,
  Statements,
  LiveTail,
};
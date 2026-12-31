/* The renderer: A2UI messages in, Vista's own components out.
 *
 * **No SDK.** Vista's frontend is a document and a few scripts with no
 * dependencies and no build step, and the protocol is small enough to
 * implement directly -- six message types, four of which matter here. An SDK
 * would buy nothing and cost the one property that makes this frontend easy to
 * serve, read and audit: that what is shipped is what was written.
 *
 * ## The model is an adjacency list, and that is not an implementation detail
 *
 * A surface is a FLAT MAP of components by id, where a container names its
 * children by id rather than containing them. The alternative -- a nested tree
 * -- cannot be streamed: a parent would have to be complete before it could be
 * sent, so nothing appears until everything has been composed. Held flat, a
 * child that arrives before its parent is simply stored, and the surface draws
 * more of itself with every message. A child whose parent has not arrived yet
 * is not an error and is not dropped.
 *
 * ## What the renderer refuses, and why it refuses loudly
 *
 * Every component name and every property is held against the catalog the
 * server advertises. A component the catalog does not name renders as a
 * visible refusal block saying what was asked for and what exists -- never a
 * silent drop, and never a surface quietly missing the one widget that was
 * going to answer the question. A reader cannot see an absence; they can see a
 * red box. The refusal text is also kept on the surface, so the process
 * talking to the agent can hand it back verbatim and the next message is a
 * correction rather than another guess.
 *
 * ## Values come from the data model, and from nowhere else
 *
 * A widget is handed `properties` (the agent's arrangement: addresses, flags,
 * limits) and `data` (the values Vista bound server-side, after the agent had
 * finished composing). **A widget may not fetch and may not compute**, because
 * the whole safety claim of the chat is that no number on screen came from a
 * model. A bound value that has not arrived shows its BINDING PATH as a
 * placeholder: a zero or a dash would look like data the record stated, and a
 * number nobody stated is the one thing this screen must never show.
 *
 * ## The shape of the data model
 *
 * `contents[<component id>][<slot>]` -- `contents.c3.thing` is the resolve
 * body bound for `c3`. Keyed by the component that asked for it, with the slot
 * names **declared in the catalog** (`binds`), which is what stops the binder
 * and the widget inventing two names for one value: they were written in
 * parallel and did exactly that, and a screen came back empty with nothing
 * wrong in either half. The catalog is now the one place that says.
 *
 * A component with an empty `binds` holds no address, so a missing entry for
 * it means *nothing to bind* rather than *not arrived yet*.
 */

import { el } from './parts.js';
import { WIDGETS } from './widgets.js';

/** Where the catalog comes from: the asset beside this script.
 *
 *  Fetched rather than compiled in, because the catalog and the renderer
 *  disagreeing about what exists is exactly the failure the catalog was built
 *  to prevent -- and two copies of a list is how that disagreement starts. */
export async function loadCatalog(fetchImpl) {
  const ask = fetchImpl || globalThis.fetch;
  const answer = await ask('/static/core/catalog.json');
  if (!answer.ok) throw new Error(`the catalog could not be read: ${answer.status}`);
  return answer.json();
}

/** The agent-to-renderer messages this renderer answers to. Named here so an
 *  unknown type can say what IS known, in the same voice the catalog refuses a
 *  component in. */
export const MESSAGES = ['createSurface', 'updateComponents', 'updateDataModel',
                         'deleteSurface'];

/** A message arrives either tagged (`{type: 'createSurface', ...}`) or as a
 *  one-key envelope (`{createSurface: {...}}`); both are in use in the wild and
 *  telling them apart is three lines, while refusing one of them would be an
 *  interoperability bug dressed up as strictness. */
function unwrap(message) {
  if (message && typeof message.type === 'string') return [message.type, message];
  const keys = Object.keys(message || {});
  if (keys.length === 1 && message[keys[0]] && typeof message[keys[0]] === 'object') {
    return [keys[0], message[keys[0]]];
  }
  return [null, message || {}];
}

const surfaceIdOf = (payload) => payload.surfaceId || payload.surface || payload.id || null;

/** A refusal, drawn. It names what was asked for, why it was refused, and what
 *  exists instead -- the third part is what turns a dead end into a correction,
 *  for the reader and for the agent reading its own transcript. */
export function refusal(what, why, exists) {
  return el('div', { class: 'refused' },
    el('div', { class: 'refused-what' }, what),
    el('div', { class: 'refused-why' }, why),
    exists && exists.length
      ? el('div', { class: 'hint' }, `what exists: ${exists.join(', ')}`)
      : null);
}

/** A value the binder has not written yet, shown as the path it will arrive at.
 *
 *  Deliberately not a dash and not a zero: both read as *the record says so*.
 *  A path reads as *Vista has not been told this yet*, which is what is true. */
const awaiting = (path) => el('span', { class: 'unbound', title: path }, path);

export class Renderer {
  /**
   * @param {object} options
   * @param {object} options.catalog the `catalog.json` asset, parsed
   * @param {object} [options.widgets] renderer per catalog entry; the real set
   *   by default, and injectable so the renderer can be exercised without one
   * @param {object} [options.host] where surfaces are appended
   */
  constructor({ catalog, widgets, host } = {}) {
    const said = catalog || {};
    this.catalog = said.catalog || said;
    this.widgets = widgets || WIDGETS;
    this.host = host || null;
    this.surfaces = new Map();
  }

  /** Every refusal this renderer has made, newest last, for handing back. */
  get refusals() {
    return [...this.surfaces.values()].flatMap((s) => s.refusals);
  }

  surface(id) {
    return this.surfaces.get(id) || null;
  }

  /** One message. Returns the surface it touched, or null when it touched none. */
  handle(message) {
    const [type, payload] = unwrap(message);
    if (type === 'createSurface') return this.createSurface(payload);
    if (type === 'updateComponents') return this.updateComponents(payload);
    if (type === 'updateDataModel') return this.updateDataModel(payload);
    if (type === 'deleteSurface') return this.deleteSurface(payload);
    // **An unknown message is reported, never swallowed.** A renderer that
    // ignores what it does not understand makes a protocol mismatch look like
    // an agent that said nothing, and the next hour is spent reading the wrong
    // logs. It lands on the surface it named when it named one, so the report
    // is beside the half-answer it belongs to.
    const where = this.surface(surfaceIdOf(payload));
    const said = `Vista's renderer does not handle a ${String(type)} message`;
    if (where) {
      this.refuse(where, 'unknown message', said, MESSAGES);
      this.draw(where);
      return where;
    }
    if (this.host) {
      this.host.append(refusal(`unknown message · ${String(type)}`, said, MESSAGES));
    }
    return null;
  }

  /** Every message of a turn, in order. */
  handleAll(messages) {
    for (const message of messages) this.handle(message);
    return this;
  }

  createSurface(payload) {
    const id = surfaceIdOf(payload);
    const made = {
      id,
      root: payload.root || payload.rootId || null,
      components: new Map(),
      data: {},
      refusals: [],
      node: el('div', { class: 'surface', 'data-surface': String(id) }),
    };
    const already = this.surfaces.get(id);
    if (already && already.node && already.node.remove) already.node.remove();
    this.surfaces.set(id, made);
    if (this.host) this.host.append(made.node);
    this.draw(made);
    return made;
  }

  /** A batch of components, in any order. Each is held against the catalog
   *  before it is stored, so a refused component never reaches a renderer. */
  updateComponents(payload) {
    const where = this.surfaces.get(surfaceIdOf(payload));
    if (!where) return null;
    for (const one of payload.components || []) {
      const id = one.id || one.componentId;
      const name = one.component || one.componentName || one.type;
      const props = one.properties || one.props || {};
      const children = one.children || one.childIds || [];
      const why = this.check(name, props);
      if (why) {
        this.refuse(where, `${String(name)} · ${String(id)}`, why.said, why.exists);
        // The refusal takes the component's PLACE rather than its slot being
        // left empty: a parent still names this id, and a reader following the
        // arrangement must find something there saying what went wrong.
        where.components.set(id, { id, refused: why.said, exists: why.exists, name });
        continue;
      }
      where.components.set(id, { id, component: name, properties: props, children });
    }
    if (!where.root && payload.root) where.root = payload.root;
    this.draw(where);
    return where;
  }

  /** The values, bound server-side, arriving after the structure. Merged
   *  rather than replaced: a binder that answers one read at a time sends one
   *  path at a time, and replacing would blank what already arrived. */
  updateDataModel(payload) {
    const where = this.surfaces.get(surfaceIdOf(payload));
    if (!where) return null;
    const given = payload.contents || payload.data || payload.dataModel
                  || payload.values || {};
    for (const [id, slots] of Object.entries(given)) {
      if (id.includes('/')) {
        // A flat `<id>/<slot>` key is the OTHER half's first guess at this
        // contract, and silently accepting both shapes is how two shapes
        // survive. It is said out loud instead.
        where.refusals.push({
          what: 'the data model',
          said: 'a data model is keyed by component id, not by path: got '
                + JSON.stringify(id),
          exists: [],
        });
        continue;
      }
      where.data[id] = Object.assign({}, where.data[id] || {}, slots || {});
    }
    this.draw(where);
    return where;
  }

  deleteSurface(payload) {
    const id = surfaceIdOf(payload);
    const where = this.surfaces.get(id);
    if (!where) return null;
    if (where.node && where.node.remove) where.node.remove();
    this.surfaces.delete(id);
    return where;
  }

  /** The catalog, as a check. The sentences are the Python side's, word for
   *  word, because the agent may be told either of them and two phrasings of
   *  one refusal is two things for it to learn. */
  check(name, props) {
    const entry = this.catalog[name];
    const exists = Object.keys(this.catalog).sort();
    if (!entry) {
      return { said: `Vista has no widget called ${JSON.stringify(name)}; it has `
                     + `${exists.join(', ')}`, exists };
    }
    if (!this.widgets[name]) {
      // The catalog advertising what nothing can draw is the one failure the
      // catalog itself cannot catch, so the renderer says it out loud rather
      // than rendering an empty box that looks like an empty answer.
      return { said: `the catalog advertises ${name} and this renderer has no `
                     + 'renderer for it', exists: Object.keys(this.widgets).sort() };
    }
    const declared = entry.properties || {};
    const takes = Object.keys(declared).sort();
    for (const [prop, spec] of Object.entries(declared)) {
      if (spec.required && !(prop in props)) {
        return { said: `${name} needs ${JSON.stringify(prop)} -- ${spec.says}`,
                 exists: takes };
      }
    }
    for (const prop of Object.keys(props)) {
      if (!(prop in declared)) {
        return { said: `${name} has no property ${JSON.stringify(prop)}; it takes `
                       + `${takes.join(', ') || 'none'}`, exists: takes };
      }
    }
    return null;
  }

  refuse(where, what, said, exists) {
    where.refusals.push({ what, said, exists });
  }

  /** Draw the whole surface from its root. **Redrawn rather than patched**:
   *  the structure and the data are both held here in full, so a redraw is a
   *  pure function of them -- and a patch would be the renderer keeping state
   *  about what it had already drawn, which is the bug the adjacency list was
   *  chosen to avoid. */
  draw(where) {
    if (!where.node || !where.node.replaceChildren) return where;
    const body = where.root
      ? this.node(where, where.root, new Set())
      : el('div', { class: 'empty' }, 'this surface names no root yet');
    const banner = where.refusals.length
      ? el('div', { class: 'refusals' },
        ...where.refusals.map((r) => refusal(r.what, r.said, r.exists)))
      : null;
    where.node.replaceChildren(...[banner, body].filter(Boolean));
    return where;
  }

  /** One component, by id, with its children drawn under it. */
  node(where, id, seen) {
    if (seen.has(id)) {
      return refusal(`${id} contains itself`,
        'a container naming an ancestor as a child cannot be drawn', []);
    }
    seen.add(id);
    const held = where.components.get(id);
    // **Not yet is not missing.** A surface renders as it arrives, so a child
    // named before it was sent is a message still in flight, not a mistake.
    if (!held) return el('div', { class: 'awaiting', 'data-awaiting': String(id) }, id);
    if (held.refused) return refusal(`${held.name} · ${id}`, held.refused, held.exists);

    const draw = this.widgets[held.component];
    const data = where.data;
    const helpers = {
      id,
      el,
      /** A bound value, or the path it will arrive at. Reads the data model
       *  and nothing else -- there is no fetch here to reach for. */
      bound: (slot, fallback) => {
        const held = data[id] || {};
        const value = held[slot];
        if (value === undefined || value === null) return fallback;
        return value;
      },
      has: (slot) => (data[id] || {})[slot] !== undefined
                     && (data[id] || {})[slot] !== null,
      // The path is still SAID as `id/slot`: it is what a reader sees while a
      // value is in flight, and two dots read as a file rather than a slot.
      path: (slot) => `${id}/${slot}`,
      awaiting: (slot) => awaiting(`${id}/${slot}`),
      refusal,
      children: () => (held.children || []).map((kid) => this.node(where, kid, new Set(seen))),
    };
    try {
      return draw(held.properties || {}, data, helpers);
    } catch (err) {
      // A widget that throws is a bug in Vista, and saying so is better than a
      // surface that stops drawing half-way down with no explanation.
      return refusal(`${held.component} · ${id}`, `this widget could not be drawn\n${err}`, []);
    }
  }
}

/** The whole of a turn in one call: catalog in, messages in, DOM out. */
export function renderSurfaces(catalog, messages, host, widgets) {
  return new Renderer({ catalog, host, widgets }).handleAll(messages);
}

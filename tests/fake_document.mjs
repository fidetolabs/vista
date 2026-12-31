/* The smallest `document` the parts need, and the harness that reads it.
 *
 * **One fake, not one per check script.** The renderer check and the shell
 * check both run real browser code under `node`, and a second copy of this
 * file is how the two of them would come to disagree about what `append` does
 * -- the same drift `parts.js` exists to prevent one layer up.
 *
 * It implements exactly what `parts.js`, `widgets.js`, `a2ui.js` and `chat.js`
 * touch: createElement, createElementNS, createTextNode, append,
 * replaceChildren, remove, setAttribute, getAttribute, addEventListener and
 * textContent. Anything beyond that is deliberately absent, so a module
 * reaching for a browser feature fails here rather than in front of a reader.
 *
 * Importing this module INSTALLS the document, as a side effect, because the
 * order matters: a module body may touch `document` when it is evaluated, so
 * the fake has to be in place before the code under check is imported. A
 * static import of this file is hoisted above everything, which is the whole
 * reason it is a module rather than a function somebody must remember to call.
 */

export class Node {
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

  getAttribute(name) {
    // A class set through `className` is still an attribute to a reader of the
    // DOM, and the shell's checks read `class` back that way.
    if (name === 'class' && !('class' in this.attributes)) return this.className;
    return this.attributes[name];
  }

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

export const walk = function* (node) {
  if (!node || node.nodeType !== 1) return;
  yield node;
  for (const kid of node.children) yield* walk(kid);
};

export const classed = (root, name) => [...walk(root)]
  .filter((n) => String(n.className).split(/\s+/).includes(name));

export const tagged = (root, tag) => [...walk(root)].filter((n) => n.tagName === tag);

export const textOf = (node) => (node ? node.textContent : '');

export const sketch = (node, depth = 0) => {
  if (!node) return '';
  if (node.nodeType === 3) return `${'  '.repeat(depth)}"${node.data}"\n`;
  const head = `${'  '.repeat(depth)}${node.tagName}`
    + `${node.className ? `.${String(node.className).trim().replace(/\s+/g, '.')}` : ''}`
    + `${node.ownText ? ` "${node.ownText}"` : ''}\n`;
  return head + node.children.map((k) => sketch(k, depth + 1)).join('');
};

/** The assertion harness: a count, a list of failures, and a sketch beside
 *  each one. A failure that does not show the tree it failed against sends the
 *  reader looking for the wrong thing. */
export function harness() {
  const state = { checks: 0, failures: [] };
  const ok = (claim, said, context) => {
    state.checks += 1;
    if (claim) return;
    state.failures.push(`${said}${context ? `\n${context}` : ''}`);
  };
  const says = (node, needle, said) => ok(textOf(node).includes(needle),
    said || `expected the surface to say ${JSON.stringify(needle)}`, sketch(node));
  const saysNot = (node, needle, said) => ok(!textOf(node).includes(needle),
    said || `the surface must not say ${JSON.stringify(needle)}`, sketch(node));
  const report = (what) => {
    if (state.failures.length) {
      console.error(`${state.failures.length} of ${state.checks} checks failed:\n`);
      for (const said of state.failures) console.error(`  - ${said}\n`);
      process.exit(1);
    }
    console.log(`${what}: ${state.checks} checks passed`);
  };
  return { state, ok, says, saysNot, report };
}

/* The board's grid: where a tile is, and what happens to the others.
 *
 * **Arithmetic only.** Nothing in this file touches the document, fetches
 * anything or knows what a widget is -- it takes a list of `{seq, x, y, w, h}`
 * and hands one back. That separation is why the reflow can be checked by
 * `node` without a browser, and a reflow nobody can check is a reflow that
 * will put two tiles on top of each other on the one morning the author is
 * reading this on a train.
 *
 * ## The reflow is a push, and deliberately not a simulation
 *
 * When a tile lands somewhere, the tiles it landed on move DOWN, in reading
 * order, by as many rows as it takes to clear. That is the whole algorithm.
 * Two things were tried and rejected before it:
 *
 * * **Swapping** the dragged tile with the one under it read as a glitch: a
 *   widget the reader was not touching jumped the width of the board.
 * * **Gravity** -- pulling every tile up into the space above it, the way the
 *   grid libraries do -- fought the top-right grip. Dragging that corner
 *   upward grows a tile by moving its TOP edge, and a compactor that pulls
 *   everything up then slid the tile straight back to where it started, so the
 *   resize appeared to do nothing. The author asked for the corner; the
 *   corner wins and the gaps stay.
 *
 * So a board can have a hole in it. A hole is a thing the reader made on
 * purpose and can see; a tile that moved by itself is not.
 */

/** How many columns a board is wide. The same number the store clamps to --
 *  `vista.chat.dashboards.COLUMNS` -- and the board read sends it along so a
 *  page that disagreed would be corrected rather than trusted. */
export const COLUMNS = 12;

/** The floor on a tile, in cells. A two-column tile is already narrow; one
 *  column holds a widget nothing can be read out of. */
export const MIN_W = 2;
export const MIN_H = 3;

/** One row's height and the gutter between cells, in CSS pixels.
 *
 *  A row is small on purpose: the height of a widget is the height of whatever
 *  the record had to say, so a reader sizing a tile is choosing how much of it
 *  to show, and a coarse row would make that choice in jumps of half a panel.
 */
export const ROW = 26;
export const GAP = 10;

/** What a tile nobody has arranged gets: two to a row, in pin order.
 *
 *  **A default is not a saved place.** The store returns no geometry for a pin
 *  the reader never touched, and this is the page's answer to that rather than
 *  the store's -- which is what keeps "the reader arranged this" and "we had
 *  to put it somewhere" two different facts in the file.
 */
export function defaultPlace(index, columns = COLUMNS) {
  const w = Math.max(MIN_W, Math.floor(columns / 2));
  return { x: (index % 2) * w, y: Math.floor(index / 2) * 10, w, h: 10 };
}

/** One geometry, held to whole cells inside the board.
 *
 *  Clamped rather than refused, because these numbers come off a pointer and a
 *  reader who dragged past the edge meant "as far as it goes". The store
 *  clamps too, with the same floors; this is the page agreeing with it rather
 *  than relying on it, so a tile does not jump on the next open.
 */
export function clamp(place, columns = COLUMNS) {
  const w = Math.max(MIN_W, Math.min(columns, Math.round(place.w)));
  const h = Math.max(MIN_H, Math.round(place.h));
  return {
    x: Math.max(0, Math.min(columns - w, Math.round(place.x))),
    y: Math.max(0, Math.round(place.y)),
    w,
    h,
  };
}

/** Do these two tiles cover any of the same cells? */
export function overlaps(a, b) {
  return a.x < b.x + b.w && b.x < a.x + a.w
      && a.y < b.y + b.h && b.y < a.y + a.h;
}

/** The board after one tile was put somewhere: that tile where it was put, and
 *  everything it hit pushed down.
 *
 *  `tiles` is every tile including the moved one, in the reader's own order.
 *  The moved one is placed first and never moves again -- **the tile under the
 *  reader's finger is the one thing on the board that must end up where he let
 *  go of it**, or the drag reads as having been refused -- and the rest are
 *  settled in reading order, each pushed straight down until it is clear of
 *  everything already settled.
 */
export function settle(tiles, movedSeq, columns = COLUMNS) {
  const all = tiles.map((one) => ({ ...one, ...clamp(one, columns) }));
  const moved = all.find((one) => one.seq === movedSeq);
  const rest = all
    .filter((one) => one.seq !== movedSeq)
    .sort((a, b) => (a.y - b.y) || (a.x - b.x) || (a.seq - b.seq));
  const settled = moved ? [moved] : [];
  for (const one of rest) {
    const put = { ...one };
    // Straight down, one row at a time: a reader can predict the result of a
    // drop he has not made yet, which is the only property a reflow owes him.
    while (settled.some((other) => overlaps(other, put))) put.y += 1;
    settled.push(put);
  }
  return settled.sort((a, b) => a.seq - b.seq);
}

/** The reading order of a board on a phone: down the columns the reader left
 *  them in, top to bottom and then left to right.
 *
 *  **The saved order, not the pin order.** Below 760px the grid is one column
 *  and there is no arranging to be done, but the arrangement still means
 *  something: the tile the reader put at the top is the one he wanted first,
 *  and handing him back the order he pinned them in would throw away the only
 *  part of his layout a narrow screen can still honour.
 */
export function readingOrder(tiles) {
  return [...tiles].sort((a, b) => (a.y - b.y) || (a.x - b.x) || (a.seq - b.seq));
}

/** A board's geometry as CSS: explicit placement, so a tile is where it says.
 *
 *  Explicit rather than auto-flow because auto-flow is the browser deciding
 *  the layout, and the layout is the reader's. The rows are a fixed height so
 *  that "three rows taller" means the same number of pixels everywhere on the
 *  board -- a drag whose effect depended on what the widget under it happened
 *  to contain would be a drag nobody could aim.
 */
export function styleOf(place) {
  return `grid-column:${place.x + 1}/span ${place.w};`
       + `grid-row:${place.y + 1}/span ${place.h}`;
}

/** How many whole cells a pointer moved, given how many pixels it moved.
 *
 *  The one place pixels become cells. A drag is measured from where it started
 *  rather than accumulated tick by tick, because accumulating rounded steps
 *  drifts: the author's 390px phone and his 2560px desk would disagree about
 *  where a tile ended up after the same gesture.
 */
export function cellsMoved(dx, dy, cellWidth) {
  return {
    dx: Math.round(dx / Math.max(1, cellWidth + GAP)),
    dy: Math.round(dy / (ROW + GAP)),
  };
}

/** Where a tile lands when it is DRAGGED by `(dx, dy)` pixels. */
export function dragged(from, dx, dy, cellWidth, columns = COLUMNS) {
  const moved = cellsMoved(dx, dy, cellWidth);
  return clamp({ ...from, x: from.x + moved.dx, y: from.y + moved.dy }, columns);
}

/** Where a tile lands when its TOP-RIGHT corner is dragged by `(dx, dy)`.
 *
 *  **The grip the author named, with the semantics that name has.** The right
 *  edge follows the pointer and so does the TOP edge; the left edge and the
 *  BOTTOM edge do not move. Dragging up therefore grows the tile upwards,
 *  which is what a reader who grabbed the top-right corner of anything else on
 *  a computer expects, and it is also the reason this file does not compact
 *  vertically: a gravity pass would undo the top edge the instant it moved.
 */
export function resized(from, dx, dy, cellWidth, columns = COLUMNS) {
  const moved = cellsMoved(dx, dy, cellWidth);
  const bottom = from.y + from.h;
  const top = Math.min(bottom - MIN_H, Math.max(0, from.y + moved.dy));
  return clamp({
    x: from.x,
    y: top,
    w: from.w + moved.dx,
    h: bottom - top,
  }, columns);
}

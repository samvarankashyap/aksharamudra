/**
 * Selecting text in the preview, as in an editor.
 *
 * The preview is a picture of each page, so the browser cannot select its
 * text by itself.  Instead the server sends a *page map* for every page:
 * the position of each line and of each akshara boundary on it, with the
 * paragraph number and character offset each boundary stands for.  With
 * that, a mouse position becomes "offset 42 of paragraph 7", and a
 * selection becomes rectangles to draw over the page.
 *
 *   click            put the caret in a paragraph (selects that paragraph
 *                    for paragraph formatting)
 *   drag             select a stretch of text
 *   shift + click    extend the selection
 *   double click     edit the paragraph's text in place
 *   Enter or F2      the same, for the paragraph the caret is in
 *   Escape           clear the selection
 *
 * A position is `{block, offset}`: paragraph number and character offset
 * in that paragraph's text.  Positions stay valid when settings change,
 * because they refer to the manuscript, not to the page.
 */

import { h } from "./dom.js";

/** "To the end of the paragraph" when the paragraph's length is not known here. */
const TO_END = 2 ** 30;
/** How far left of the text the paragraph marker is drawn, in points. */
const MARKER_GAP = 7;

/** Compare two positions: negative if `a` comes first. */
function compare(a, b) {
  return a.block - b.block || a.offset - b.offset;
}

export class SelectionLayer {
  /**
   * @param {HTMLElement} viewport   the scrolling preview element
   * @param {PdfView} view           supplies the page elements and their scale
   * @param {(page: number) => Promise<Object|null>} loadMap  fetches a page map
   * @param {(selection: SelectionLayer) => void} onChange    called when the selection changed
   */
  constructor(viewport, view, loadMap, onChange) {
    this.viewport = viewport;
    this.view = view;
    this.loadMap = loadMap;
    this.onChange = onChange;
    /** Where the selection was started and where it ends now; null if nothing is selected. */
    this.anchor = null;
    this.focus = null;
    /** Page maps by page index (promises, so a page is asked for only once). */
    this.maps = new Map();
    this.dragging = false;
    /** True while the mouse button is held down over the preview. */
    this.pressed = false;
    this.moves = 0;
    /**
     * Called as `onEdit(block, pageIndex)` when the user asks to edit a
     * paragraph's text.  Without it a double click selects the paragraph.
     */
    this.onEdit = null;
    viewport.addEventListener("mousedown", (event) => this.onDown(event));
    window.addEventListener("mousemove", (event) => this.onMove(event));
    window.addEventListener("mouseup", () => this.onUp());
    viewport.addEventListener("dblclick", (event) => this.onDoubleClick(event));
    viewport.addEventListener("keydown", (event) => {
      if (event.target !== viewport) return; // typing in the paragraph editor is not for us
      if (event.key === "Escape") this.clear();
      if ((event.key === "Enter" || event.key === "F2") && this.active && this.onEdit) {
        event.preventDefault();
        this.editAtCaret();
      }
    });
  }

  // -------------------------------------------------------------------- state

  /** True if something (at least a caret) is selected. */
  get active() {
    return this.anchor !== null;
  }

  /** True if the selection is only a caret. */
  get collapsed() {
    return this.active && compare(this.anchor, this.focus) === 0;
  }

  /** The selection's two ends in document order. */
  ends() {
    return compare(this.anchor, this.focus) <= 0 ? [this.anchor, this.focus] : [this.focus, this.anchor];
  }

  /**
   * The selection as the server wants it: one `{block, start, end}` per
   * paragraph touched.  A caret gives one empty range (start = end).
   */
  ranges() {
    if (!this.active) return [];
    const [first, last] = this.ends();
    const ranges = [];
    for (let block = first.block; block <= last.block; block += 1) {
      ranges.push({
        block,
        start: block === first.block ? first.offset : 0,
        end: block === last.block ? last.offset : TO_END,
      });
    }
    return ranges;
  }

  /** Select a given stretch (used by the list of local changes). */
  select(block, start, end) {
    this.anchor = { block, offset: start };
    this.focus = { block, offset: end };
    this.draw();
    this.onChange(this);
  }

  /** Forget the selection. */
  clear() {
    if (!this.active) return;
    this.anchor = null;
    this.focus = null;
    this.draw();
    this.onChange(this);
  }

  /** A new preview arrived: the old page maps no longer describe the pages. */
  reset() {
    this.maps.clear();
  }

  // ------------------------------------------------------------------- mouse

  /** True for events inside the paragraph editor, which handles its own mouse and keys. */
  static inEditor(event) {
    return Boolean(event.target.closest && event.target.closest(".paragraph-editor"));
  }

  async onDown(event) {
    if (event.button !== 0 || SelectionLayer.inEditor(event)) return;
    const page = event.target.closest(".page");
    if (!page) return;
    event.preventDefault(); // no native text or image selection
    this.viewport.focus({ preventScroll: true });
    this.pressed = true;
    const position = await this.positionAt(page, event.clientX, event.clientY);
    if (!position) return;
    if (event.shiftKey && this.active) {
      this.focus = position;
    } else {
      this.anchor = position;
      this.focus = position;
    }
    this.draw();
    if (this.pressed) {
      this.dragging = true;
    } else {
      // The button was released while the page map was still loading: a plain click.
      this.onChange(this);
    }
  }

  async onMove(event) {
    if (!this.dragging) return;
    const page = document.elementFromPoint(event.clientX, event.clientY)?.closest?.(".page");
    if (!page) return;
    const move = ++this.moves;
    const position = await this.positionAt(page, event.clientX, event.clientY);
    // A later mouse position may have been resolved first; keep the latest.
    if (!position || move !== this.moves || !this.dragging) return;
    if (compare(position, this.focus) !== 0) {
      this.focus = position;
      this.draw();
    }
  }

  onUp() {
    this.pressed = false;
    if (!this.dragging) return;
    this.dragging = false;
    this.onChange(this);
  }

  async onDoubleClick(event) {
    if (SelectionLayer.inEditor(event)) return;
    const page = event.target.closest(".page");
    if (!page) return;
    const position = await this.positionAt(page, event.clientX, event.clientY);
    if (!position) return;
    const index = Number(page.dataset.page) - 1;
    if (this.onEdit) {
      this.onEdit(position.block, index);
      return;
    }
    const map = await this.map(index);
    const length = map?.blocks?.[position.block]?.length ?? TO_END;
    this.select(position.block, 0, length);
  }

  /** Ask to edit the paragraph the selection starts in. */
  async editAtCaret() {
    const [first] = this.ends();
    const page = await this.pageOf(first.block);
    if (page !== null && this.active) this.onEdit(first.block, page);
  }

  /** Index of the first drawn page that shows paragraph `block`, or null. */
  async pageOf(block) {
    for (const page of this.view.pageElements()) {
      if (!page.dataset.drawn) continue;
      const index = Number(page.dataset.page) - 1;
      const map = await this.map(index);
      if (map && map.lines.some((line) => line.b === block)) return index;
    }
    return null;
  }

  // ------------------------------------------------------------- hit testing

  /** The page map of page `index` (0-based), fetched once. */
  map(index) {
    if (!this.maps.has(index)) this.maps.set(index, this.loadMap(index).catch(() => null));
    return this.maps.get(index);
  }

  /** Turn a mouse position over a page into a text position. */
  async positionAt(page, clientX, clientY) {
    const map = await this.map(Number(page.dataset.page) - 1);
    if (!map || !map.lines.length) return null;
    const box = page.getBoundingClientRect();
    const scale = box.width / map.width;
    const x = (clientX - box.left) / scale;
    const y = (clientY - box.top) / scale;
    // The line whose band (ascent above, descent below the baseline) is nearest.
    let best = map.lines[0];
    let bestDistance = Infinity;
    for (const line of map.lines) {
      const top = line.y - line.a;
      const bottom = line.y + line.d;
      const distance = y < top ? top - y : y > bottom ? y - bottom : 0;
      if (distance < bestDistance) {
        best = line;
        bestDistance = distance;
      }
    }
    // The akshara boundary nearest to the pointer on that line.
    let index = 0;
    for (let i = 1; i < best.x.length; i += 1) {
      if (Math.abs(best.x[i] - x) < Math.abs(best.x[index] - x)) index = i;
    }
    return { block: best.b, offset: best.o[index] };
  }

  // ----------------------------------------------------------------- drawing

  /** Draw the selection on every page whose picture is on screen. */
  draw() {
    return Promise.all(this.view.pageElements().map((page) => this.drawPage(page)));
  }

  /**
   * Draw the selection on one page.  Pages that were not drawn yet are
   * skipped (their map is not fetched); the view calls this again when a
   * page's picture appears.
   */
  async drawPage(page) {
    const overlay = this.overlay(page);
    if (!this.active || !page.dataset.drawn) {
      overlay.replaceChildren();
      return;
    }
    const map = await this.map(Number(page.dataset.page) - 1);
    if (!map || !this.active || !page.isConnected) {
      overlay.replaceChildren();
      return;
    }
    overlay.replaceChildren(...this.marks(map, parseFloat(page.style.width) / map.width));
  }

  /** The overlay element of a page (created on first use). */
  overlay(page) {
    let overlay = page.querySelector(".selection-overlay");
    if (!overlay) {
      overlay = h("div", { class: "selection-overlay" });
      page.append(overlay);
    }
    return overlay;
  }

  /** The highlight rectangles, caret and paragraph markers for one page. */
  marks(map, scale) {
    const [first, last] = this.ends();
    const collapsed = this.collapsed;
    const marks = [];
    const box = (className, x, top, width, height) => {
      const element = h("div", { class: className });
      element.style.left = `${x * scale}px`;
      element.style.top = `${top * scale}px`;
      element.style.width = `${Math.max(width * scale, 1)}px`;
      element.style.height = `${height * scale}px`;
      return element;
    };
    for (const line of map.lines) {
      if (line.b < first.block || line.b > last.block) continue;
      const top = line.y - line.a;
      const height = line.a + line.d;
      // A bar in the margin shows which paragraphs the selection touches.
      marks.push(box("selection-paragraph", map.frame[0] - MARKER_GAP, top, 2, height));
      const lineStart = line.o[0];
      const lineEnd = line.o[line.o.length - 1];
      const from = Math.max(lineStart, line.b === first.block ? first.offset : -Infinity);
      const to = Math.min(lineEnd, line.b === last.block ? last.offset : Infinity);
      const xOf = (offset) => {
        for (let i = 0; i < line.o.length; i += 1) {
          if (line.o[i] >= offset) return line.x[i];
        }
        return line.x[line.x.length - 1];
      };
      if (collapsed) {
        if (first.offset >= lineStart && first.offset <= lineEnd && !marks.some((mark) => mark.className === "selection-caret")) {
          marks.push(box("selection-caret", xOf(first.offset), top, 0, height));
        }
      } else if (from < to) {
        marks.push(box("selection-range", xOf(from), top, xOf(to) - xOf(from), height));
      }
    }
    return marks;
  }
}

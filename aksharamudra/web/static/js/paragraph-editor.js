/**
 * Editing a paragraph right where it stands in the preview.
 *
 * Double-click a paragraph (or press Enter / F2 with the caret in it) and a
 * text box opens over it, holding that paragraph's Markdown.  It is an
 * ordinary text box, so any input method works in it — the keyboard's own,
 * or a browser extension such as Google Input Tools.
 *
 *   Ctrl+Enter, the Save button,
 *   or a click elsewhere on a page     keep the edit
 *   Escape, the Cancel button          drop it
 *
 * Enter makes a line break, exactly where it is typed (the server writes it
 * into the Markdown as a real line break).  A blank line splits the
 * paragraph in two; emptying the box deletes the paragraph.  `**bold**` and
 * `*italic*` are written as in the manuscript.
 *
 * The preview is not re-typeset while the box is open (the page would move
 * under the cursor); it follows as soon as the edit is kept.  Keeping an
 * edit hands the text to `onCommit`, which rewrites the manuscript.
 */

import { h } from "./dom.js";

/** How far from the page the editor looks for a paragraph that moved, in pages. */
const SEARCH_PAGES = 6;

export class ParagraphEditor {
  /**
   * @param {HTMLElement} viewport          the scrolling preview
   * @param {PdfView} view                  supplies the page elements
   * @param {SelectionLayer} selection      supplies the page maps
   * @param {Object} hooks
   * @param {(block: number) => Promise<Object>} hooks.loadSource   `{text, editable, reason}`
   * @param {(block: number, text: string) => Promise<void>} hooks.onCommit
   * @param {(message: string) => void} hooks.onMessage
   */
  constructor(viewport, view, selection, { loadSource, onCommit, onMessage }) {
    this.viewport = viewport;
    this.view = view;
    this.selection = selection;
    this.loadSource = loadSource;
    this.onCommit = onCommit;
    this.onMessage = onMessage;
    /** `{block, page, original}` while a paragraph is being edited. */
    this.session = null;
    this.busy = false;

    this.textarea = h("textarea", { class: "paragraph-text", lang: "te", spellcheck: "false", rows: "2" });
    this.saveButton = h("button", { type: "button", class: "button small primary", text: "Save", title: "Keep the edit (Ctrl+Enter)" });
    this.cancelButton = h("button", { type: "button", class: "button small", text: "Cancel", title: "Drop the edit (Esc)" });
    this.box = h(
      "div",
      { class: "paragraph-editor" },
      this.textarea,
      h(
        "div",
        { class: "paragraph-editor-bar" },
        h("span", { class: "paragraph-editor-hint", text: "Enter: line break · blank line: new paragraph · Ctrl+Enter: save",
          title: "Enter makes a line break. A blank line starts a new paragraph. Ctrl+Enter saves, Esc cancels." }),
        this.cancelButton,
        this.saveButton
      )
    );
    this.textarea.addEventListener("input", () => this.grow());
    this.textarea.addEventListener("keydown", (event) => this.onKey(event));
    this.saveButton.addEventListener("click", () => this.commit());
    this.cancelButton.addEventListener("click", () => this.cancel());
    // A click on a page outside the box means "I am done here".
    viewport.addEventListener(
      "mousedown",
      (event) => {
        if (this.open && !this.box.contains(event.target) && event.target.closest(".page")) this.commit();
      },
      true
    );
  }

  /** True while a paragraph is being edited. */
  get open() {
    return this.session !== null;
  }

  /**
   * Open the editor on paragraph `block`.
   *
   * @param {number} block  paragraph number
   * @param {number} page   index of the page it was clicked on
   */
  async edit(block, page) {
    if (this.busy) return;
    if (this.open) await this.commit();
    this.busy = true;
    try {
      const source = await this.loadSource(block);
      if (!source.editable) {
        this.onMessage(source.reason || "This paragraph cannot be edited here.");
        return;
      }
      this.session = { block, page, original: source.text };
      this.textarea.value = source.text;
      await this.place();
      this.textarea.focus({ preventScroll: true });
      this.textarea.setSelectionRange(source.text.length, source.text.length);
    } catch (error) {
      this.onMessage(error.message);
    } finally {
      this.busy = false;
    }
  }

  /** Keep the edit: hand the text over and close. */
  async commit() {
    if (!this.open || this.busy) return;
    const { block, original } = this.session;
    const text = this.textarea.value;
    if (text === original) {
      this.close();
      return;
    }
    this.busy = true;
    this.box.classList.add("saving");
    try {
      await this.onCommit(block, text);
      this.close();
    } catch (error) {
      // The box stays open with the text, so nothing typed is lost.
      this.onMessage(error.message);
    } finally {
      this.busy = false;
      this.box.classList.remove("saving");
    }
  }

  /** Drop the edit and close. */
  cancel() {
    if (this.open) this.close();
  }

  /**
   * Put the box over its paragraph.  The page elements are rebuilt whenever
   * the preview is laid out again (zoom, window size); the view calls this
   * afterwards so that the box — and what was typed — survives.
   */
  async place() {
    if (!this.open) return;
    const found = await this.locate();
    if (!this.open) return;
    const pages = this.view.pageElements();
    const page = pages[found ? found.page : Math.min(this.session.page, pages.length - 1)];
    if (!page) return;
    const hadFocus = document.activeElement === this.textarea;
    const scale = parseFloat(page.style.width) / (found ? found.map.width : 1);
    if (found) {
      const { top, bottom, pitch, height } = found;
      const [frameX, , frameWidth] = found.map.frame;
      this.session.page = found.page;
      this.box.style.left = `${frameX * scale - 6}px`;
      this.box.style.width = `${frameWidth * scale + 12}px`;
      this.box.style.top = `${top * scale - 4}px`;
      this.textarea.style.minHeight = `${Math.max((bottom - top) * scale + 8, 44)}px`;
      this.textarea.style.fontSize = `${Math.min(30, Math.max(13, (height / 1.5) * scale))}px`;
      this.textarea.style.lineHeight = pitch ? `${Math.max(pitch * scale, 16)}px` : "1.6";
    }
    page.append(this.box);
    this.grow();
    if (hadFocus) this.textarea.focus({ preventScroll: true });
  }

  // ---------------------------------------------------------------- internal

  /** Find the page that shows the paragraph, and where on it. */
  async locate() {
    const { block, page } = this.session;
    const count = this.view.pageElements().length;
    const order = [page];
    for (let distance = 1; distance <= SEARCH_PAGES; distance += 1) order.push(page - distance, page + distance);
    for (const index of order) {
      if (index < 0 || index >= count) continue;
      const map = await this.selection.map(index);
      const lines = map ? map.lines.filter((line) => line.b === block) : [];
      if (!lines.length) continue;
      return {
        page: index,
        map,
        top: Math.min(...lines.map((line) => line.y - line.a)),
        bottom: Math.max(...lines.map((line) => line.y + line.d)),
        pitch: lines.length > 1 ? lines[1].y - lines[0].y : 0,
        height: lines[0].a + lines[0].d,
      };
    }
    return null;
  }

  onKey(event) {
    if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      this.cancel();
    } else if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
      event.preventDefault();
      this.commit();
    }
  }

  /** Let the box grow with its text. */
  grow() {
    this.textarea.style.height = "auto";
    this.textarea.style.height = `${this.textarea.scrollHeight + 2}px`;
  }

  close() {
    this.session = null;
    this.box.remove();
    this.viewport.focus({ preventScroll: true });
  }
}

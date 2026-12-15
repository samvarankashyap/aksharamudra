/**
 * The page preview: draws the PDF sent by the server with pdf.js.
 *
 * - Pages are laid out as single pages or as book spreads (page 1 alone on
 *   the right, then 2–3, 4–5 …).
 * - Only pages near the visible area are drawn; the rest are drawn when
 *   they scroll into view, so a 400-page book opens as fast as a short story.
 * - When a new PDF arrives the pages on screen are drawn *before* the old
 *   ones are replaced, and the scroll position is kept, so changing a
 *   setting does not make the view jump or flash.
 * - If pdf.js cannot be loaded the PDF is shown with the browser's own
 *   viewer instead.
 */

import { h, clear } from "./dom.js";

/** CSS pixels per PDF point at 100%. */
const PX_PER_PT = 96 / 72;
/** Padding of the viewport and gaps between pages, in CSS pixels (see app.css). */
const PADDING = 22;
const GAP = 18;
/** Zoom steps used by the + and − buttons. */
const ZOOM_STEPS = [0.5, 0.75, 1, 1.25, 1.5, 2, 3, 4];
/** How long to wait for the pdf.js worker before working without it, in ms. */
const WORKER_PATIENCE = 8000;

export class PdfView {
  /**
   * @param {HTMLElement} viewport  the scrolling element
   * @param {Object} [options]      `{zoom, mode, onPage}`
   */
  constructor(viewport, options = {}) {
    this.viewport = viewport;
    /** "fit-width", "fit-page" or a number (1 = 100%). */
    this.zoom = options.zoom ?? "fit-page";
    /** "spread" or "single". */
    this.mode = options.mode || "spread";
    /** Called with (current page, page count) while scrolling. */
    this.onPage = options.onPage || (() => {});
    /** Called after the page elements were rebuilt (new PDF, zoom, arrangement). */
    this.onLayout = options.onLayout || (() => {});
    /** Called with a page element once its picture has been drawn. */
    this.onPageDrawn = options.onPageDrawn || (() => {});
    /** CSS pixels per point of the pages now on screen. */
    this.currentScale = PX_PER_PT;
    this.lib = null;
    this.libFailed = false;
    /** True once pdf.js runs without its background worker. */
    this.mainThread = false;
    this.doc = null;
    /** Page sizes in points: `[{width, height}]`. */
    this.sizes = [];
    this.container = null;
    this.observer = null;
    this.generation = 0;
    this.fallbackUrl = null;
    this.viewport.addEventListener("scroll", () => this.reportPage(), { passive: true });
    new ResizeObserver(() => {
      if (typeof this.zoom === "string") this.relayout();
    }).observe(this.viewport);
  }

  /** Load pdf.js once; a failure switches to the browser's own viewer. */
  async loadLibrary() {
    if (this.lib || this.libFailed) return this.lib;
    try {
      const lib = await import(new URL("../vendor/pdfjs/pdf.min.mjs", import.meta.url).href);
      const worker = new URL("../vendor/pdfjs/pdf.worker.min.mjs", import.meta.url).href;
      lib.GlobalWorkerOptions.workerSrc = worker;
      // "?pdfworker=off" runs pdf.js on the main thread.  Slower, but it works
      // where web workers are blocked (and in automated page checks): once the
      // worker module is loaded here, pdf.js uses it directly.
      if (new URLSearchParams(window.location.search).get("pdfworker") === "off") {
        await import(worker);
        this.mainThread = true;
      }
      this.lib = lib;
    } catch (error) {
      console.warn("pdf.js could not be loaded; using the browser's PDF viewer.", error);
      this.libFailed = true;
    }
    return this.lib;
  }

  /**
   * Show a new PDF.
   *
   * @param {ArrayBuffer} buffer
   * @returns {Promise<boolean>} false if a newer call overtook this one
   */
  async show(buffer) {
    const generation = ++this.generation;
    const lib = await this.loadLibrary();
    if (generation !== this.generation) return false;
    if (!lib) {
      this.showFallback(buffer);
      return true;
    }
    const doc = await this.open(lib, buffer);
    const sizes = [];
    for (let number = 1; number <= doc.numPages; number += 1) {
      const page = await doc.getPage(number);
      const box = page.getViewport({ scale: 1 });
      sizes.push({ width: box.width, height: box.height });
    }
    if (generation !== this.generation) {
      doc.destroy();
      return false;
    }
    const previous = this.doc;
    this.doc = doc;
    this.sizes = sizes;
    await this.relayout({ generation, keepPage: true });
    if (previous) previous.destroy();
    return true;
  }

  /**
   * Open a PDF with pdf.js.  If its background worker gives no answer in
   * time (some browser setups block workers) the worker code is loaded on
   * the main thread and the document is opened again there.
   */
  async open(lib, buffer) {
    // pdf.js takes ownership of the bytes, so each attempt gets its own copy.
    const attempt = () => lib.getDocument({ data: new Uint8Array(buffer.slice(0)) });
    if (this.mainThread) return attempt().promise;
    const task = attempt();
    let timer = null;
    const late = new Promise((resolve) => { timer = setTimeout(() => resolve(null), WORKER_PATIENCE); });
    const doc = await Promise.race([task.promise, late]);
    clearTimeout(timer);
    if (doc) return doc;
    console.warn("The pdf.js worker did not answer; continuing on the main thread.");
    task.destroy().catch(() => {});
    await import(lib.GlobalWorkerOptions.workerSrc);
    this.mainThread = true;
    return attempt().promise;
  }

  /** Change the zoom: "fit-width", "fit-page" or a factor. */
  setZoom(zoom) {
    this.zoom = zoom;
    this.relayout();
  }

  /** Change the arrangement: "spread" or "single". */
  setMode(mode) {
    this.mode = mode;
    this.relayout();
  }

  /** The next zoom step above (+1) or below (−1) the current scale. */
  stepZoom(direction) {
    const current = this.scale() / PX_PER_PT;
    const steps = direction > 0 ? ZOOM_STEPS.filter((step) => step > current + 0.01) : ZOOM_STEPS.filter((step) => step < current - 0.01).reverse();
    return steps.length ? steps[0] : current;
  }

  /** CSS pixels per point for the current zoom setting. */
  scale() {
    if (typeof this.zoom === "number") return this.zoom * PX_PER_PT;
    const page = this.sizes[0] || { width: 396, height: 612 };
    const across = this.mode === "spread" ? 2 : 1;
    const fitWidth = (this.viewport.clientWidth - 2 * PADDING) / (page.width * across);
    if (this.zoom === "fit-width") return Math.max(0.2, fitWidth);
    const fitHeight = (this.viewport.clientHeight - 2 * PADDING - GAP) / page.height;
    return Math.max(0.2, Math.min(fitWidth, fitHeight));
  }

  /**
   * Rebuild the page elements for the current document, zoom and mode.
   * The pages that were on screen are drawn before the swap.
   */
  async relayout({ generation = this.generation, keepPage = false } = {}) {
    if (!this.doc) return;
    const doc = this.doc;
    const scale = this.scale();
    const anchor = this.anchor();
    const container = h("div", { class: `pages ${this.mode}` });
    const pages = this.sizes.map((size, index) => {
      // In a spread, page 1 is a right-hand (recto) page; even pages are verso.
      const side = index % 2 === 0 ? "recto" : "verso";
      const element = h(
        "div",
        { class: `page ${side}`, dataset: { page: String(index + 1) } },
        h("span", { class: "page-number", text: String(index + 1) })
      );
      element.style.width = `${size.width * scale}px`;
      element.style.height = `${size.height * scale}px`;
      container.append(element);
      return element;
    });

    // Draw what the user is looking at before anything is replaced.
    const first = Math.min(anchor.page, pages.length - 1);
    const eager = pages.slice(Math.max(0, first - 1), first + 3);
    await Promise.all(eager.map((element) => this.draw(doc, element, scale)));
    if (generation !== this.generation || doc !== this.doc) return;

    if (this.observer) this.observer.disconnect();
    if (this.fallbackUrl) {
      URL.revokeObjectURL(this.fallbackUrl);
      this.fallbackUrl = null;
    }
    clear(this.viewport);
    this.viewport.append(container);
    this.container = container;
    this.viewport.dataset.pages = String(pages.length);

    // Put the same page (and the same place within it) back under the eye.
    const target = pages[first];
    if (target && (keepPage || anchor.page > 0 || anchor.offset > 0)) {
      this.viewport.scrollTop = Math.max(0, target.offsetTop - this.viewport.offsetTop + anchor.offset * target.offsetHeight - PADDING);
    }

    this.observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting) this.draw(doc, entry.target, scale);
        }
      },
      { root: this.viewport, rootMargin: "600px" }
    );
    for (const element of pages) this.observer.observe(element);
    this.currentScale = scale;
    this.onLayout();
    this.reportPage();
  }

  /** Which page is at the top of the view, and how far into it (0–1). */
  anchor() {
    if (!this.container) return { page: 0, offset: 0 };
    const top = this.viewport.scrollTop + PADDING;
    const pages = [...this.container.children];
    for (let index = 0; index < pages.length; index += 1) {
      const element = pages[index];
      const start = element.offsetTop - this.viewport.offsetTop;
      if (start + element.offsetHeight > top) {
        return { page: index, offset: Math.max(0, (top - start) / element.offsetHeight) };
      }
    }
    return { page: Math.max(0, pages.length - 1), offset: 0 };
  }

  /** Draw one page into its element (once). */
  async draw(doc, element, scale) {
    if (element.dataset.drawn) return;
    element.dataset.drawn = "1";
    try {
      const page = await doc.getPage(Number(element.dataset.page));
      // Draw at the screen's real resolution so text stays sharp.
      const ratio = Math.min(window.devicePixelRatio || 1, 3);
      const viewport = page.getViewport({ scale: scale * ratio });
      const canvas = h("canvas", { width: Math.ceil(viewport.width), height: Math.ceil(viewport.height) });
      await page.render({ canvasContext: canvas.getContext("2d"), viewport }).promise;
      element.prepend(canvas);
      this.onPageDrawn(element);
    } catch (error) {
      if (doc === this.doc) console.warn("A page could not be drawn.", error);
    }
  }

  /** The page elements now on screen, in page order. */
  pageElements() {
    return this.container ? [...this.container.children] : [];
  }

  /** Tell the listener which page is in view. */
  reportPage() {
    if (!this.container) return;
    this.onPage(this.anchor().page + 1, this.sizes.length);
  }

  /** Show the PDF in an <iframe> with the browser's own viewer. */
  showFallback(buffer) {
    if (this.fallbackUrl) URL.revokeObjectURL(this.fallbackUrl);
    this.fallbackUrl = URL.createObjectURL(new Blob([buffer], { type: "application/pdf" }));
    clear(this.viewport);
    this.container = null;
    this.viewport.append(h("iframe", { class: "fallback-frame", src: this.fallbackUrl, title: "PDF preview" }));
  }
}

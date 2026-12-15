/**
 * The akshara inspector: type a word, see how the typesetter cuts it.
 *
 * Letter spacing is added *between* these units and never inside one, and
 * a word may only be divided at their boundaries.  The inspector asks the
 * server, so it always shows what the typesetter itself does.
 */

import { h, clear, debounce } from "./dom.js";

/** How a space is drawn in the list of units. */
const VISIBLE = { space: "␣", nbsp: "⍽", tab: "⇥" };

export class AksharaInspector {
  /**
   * @param {Object} elements  `{input, summary, units}`
   * @param {ApiClient} api
   * @param {() => string} finalVirama  returns the current "final virama" setting
   */
  constructor(elements, api, finalVirama) {
    this.elements = elements;
    this.api = api;
    this.finalVirama = finalVirama;
    this.controller = null;
    this.update = debounce(() => this.run(), 150);
    elements.input.addEventListener("input", this.update);
  }

  /** Put `text` in the box and analyse it. */
  setText(text) {
    this.elements.input.value = text;
    this.run();
  }

  /** Ask the server and show the answer. */
  async run() {
    if (this.controller) this.controller.abort();
    this.controller = new AbortController();
    const { summary, units } = this.elements;
    try {
      const result = await this.api.aksharas(this.elements.input.value, this.finalVirama(), this.controller.signal);
      clear(units);
      let number = 0;
      for (const unit of result.units) {
        const isAkshara = unit.kind === "akshara";
        if (isAkshara) number += 1;
        units.append(
          h(
            "span",
            { class: `unit ${unit.kind}`, title: `${unit.kind}: ${unit.codepoints.join(" ")}` },
            VISIBLE[unit.kind] || unit.text,
            h("small", { text: isAkshara ? String(number) : unit.kind === "linebreak" ? "" : unit.kind })
          )
        );
      }
      const others = Object.entries(result.counts)
        .filter(([kind]) => kind !== "akshara")
        .map(([kind, count]) => `${count} ${kind}`)
        .join(", ");
      summary.textContent = `${result.aksharas} aksharas${others ? ` — ${others}` : ""}`;
    } catch (error) {
      if (error.name !== "AbortError") summary.textContent = error.message;
    }
  }
}

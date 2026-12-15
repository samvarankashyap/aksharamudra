/**
 * The "Selection" panel: formatting for the selected text or paragraphs only.
 *
 * The settings panel changes the whole book.  This panel changes just what
 * is selected in the preview.  It has two scopes:
 *
 *   Selected text   font, size, akshara spacing, bold, italic, ink — for
 *                   the highlighted characters;
 *   Paragraph       alignment, indents, spacing … — for every paragraph the
 *                   selection touches (a click in a paragraph is enough).
 *
 * A field shows the value the selection has now; an empty field (or a
 * "mixed" choice) means the value differs inside the selection.  A red dot
 * marks a value that was set locally; clicking it returns the text to what
 * the book's settings say.
 *
 * The panel holds no formatting logic.  It reports what the user asked for
 * (`onFormat(scope, {property: value | null})`) and shows what the server
 * says the selection looks like.
 */

import { h, clear, debounce, trimNumber } from "./dom.js";

const SCOPES = [
  ["text", "Selected text"],
  ["paragraph", "Paragraph"],
];

/** One row of the panel: label, control and reset dot for one property. */
class LocalField {
  /**
   * @param {Object} property  schema entry from the server's local schema
   * @param {Object[]} fonts   installed fonts
   * @param {(value: any) => void} onChange  value chosen by the user (null = reset)
   */
  constructor(property, fonts, onChange) {
    this.property = property;
    this.fonts = fonts;
    this.onChange = onChange;
    this.id = `l-${Math.random().toString(36).slice(2, 9)}`;
    this.reset = h("button", {
      type: "button",
      class: "field-reset",
      title: "Set for this selection — click to return to the book's settings",
      "aria-label": `Reset ${property.label}`,
      onclick: () => this.onChange(null),
    });
    this.control = this.build();
    this.row = h(
      "div",
      { class: "field" },
      h("div", { class: "field-label" }, this.reset, h("label", { for: this.id, text: property.label, title: property.help || property.label })),
      h("div", { class: "field-control" }, this.control, property.unit ? h("span", { class: "field-unit", text: property.unit }) : null)
    );
  }

  /** Build the input element for the property's kind. */
  build() {
    const { property } = this;
    if (property.kind === "boolean") {
      const input = h("input", { type: "checkbox", id: this.id });
      input.addEventListener("change", () => this.onChange(input.checked));
      return input;
    }
    if (property.kind === "choice" || property.kind === "font") {
      const options =
        property.kind === "font"
          ? this.fonts.map((font) => h("option", { value: font.id, text: font.telugu ? font.full_name : `${font.full_name} (no Telugu)` }))
          : property.choices.map((choice) => h("option", { value: choice.value, text: choice.label }));
      this.mixed = h("option", { value: "", text: "(mixed)", hidden: true });
      const select = h("select", { id: this.id }, this.mixed, options);
      select.addEventListener("change", () => {
        if (select.value !== "") this.onChange(select.value);
      });
      return select;
    }
    const input = h("input", {
      type: "number", id: this.id, min: property.min, max: property.max, step: property.step || "any", placeholder: "mixed",
    });
    // Typing sends the value after a short pause; leaving the field sends it at once.
    const send = () => {
      const value = Number(input.value);
      if (input.value.trim() !== "" && Number.isFinite(value)) this.onChange(value);
    };
    this.pending = debounce(send, 350);
    input.addEventListener("input", this.pending);
    input.addEventListener("change", () => this.pending.flush());
    return input;
  }

  /**
   * Show the selection's current value.
   *
   * @param {any} value       the value, or null if it differs inside the selection
   * @param {boolean} isLocal true if a local change sets this property
   */
  show(value, isLocal) {
    const { control, property } = this;
    this.row.classList.toggle("changed", isLocal);
    if (property.kind === "boolean") {
      control.checked = value === true;
      control.indeterminate = value === null || value === undefined;
    } else if (property.kind === "choice" || property.kind === "font") {
      const known = [...control.options].some((option) => option.value === String(value));
      this.mixed.hidden = known;
      control.value = known ? String(value) : "";
    } else if (document.activeElement !== control) {
      control.value = value === null || value === undefined ? "" : trimNumber(value, 3);
    }
  }
}

export class LocalPanel {
  /**
   * @param {Object} elements  `{summary, scopes, form, list, clearAll}`
   * @param {Object} schema    the server's local schema: `{text: [...], paragraph: [...]}`
   * @param {Object[]} fonts   installed fonts
   * @param {Object} handlers  `{onFormat(scope, values), onPick(change), onRemove(index), onRemoveAll()}`
   */
  constructor(elements, schema, fonts, handlers) {
    this.elements = elements;
    this.schema = schema;
    this.fonts = fonts;
    this.handlers = handlers;
    this.scope = "paragraph";
    this.description = null;
    /** scope → property key → LocalField */
    this.fields = { text: new Map(), paragraph: new Map() };
    this.forms = {};
    this.build();
    this.show(null);
  }

  build() {
    const { scopes, form, clearAll } = this.elements;
    clear(scopes);
    this.buttons = {};
    for (const [scope, label] of SCOPES) {
      const button = h("button", { type: "button", class: "scope", text: label, onclick: () => this.setScope(scope) });
      this.buttons[scope] = button;
      scopes.append(button);
    }
    clear(form);
    for (const [scope] of SCOPES) {
      const group = h("div", { class: "group-body local-group" });
      for (const property of this.schema[scope]) {
        const field = new LocalField(property, this.fonts, (value) => this.handlers.onFormat(scope, { [property.key]: value }));
        this.fields[scope].set(property.key, field);
        group.append(field.row);
      }
      group.append(
        h("button", {
          type: "button",
          class: "button small local-reset",
          text: scope === "text" ? "Clear formatting of this text" : "Clear formatting of these paragraphs",
          onclick: () => {
            const local = this.description?.[scope]?.local || [];
            if (local.length) this.handlers.onFormat(scope, Object.fromEntries(local.map((key) => [key, null])));
          },
        })
      );
      this.forms[scope] = group;
      form.append(group);
    }
    clearAll.addEventListener("click", () => this.handlers.onRemoveAll());
  }

  /** Switch between "Selected text" and "Paragraph". */
  setScope(scope) {
    this.scope = scope;
    this.render();
  }

  /**
   * Show the formatting of the current selection.
   *
   * @param {Object|null} description  the server's description, or null when nothing is selected
   */
  show(description) {
    const hadText = Boolean(this.description?.characters);
    this.description = description;
    const hasText = Boolean(description?.characters);
    // Selecting a stretch of text means "format this text"; a click means "this paragraph".
    if (hasText && !hadText) this.scope = "text";
    if (!hasText) this.scope = "paragraph";
    this.render();
  }

  render() {
    const { summary, form, scopes } = this.elements;
    const description = this.description;
    const hasText = Boolean(description?.characters);
    form.hidden = !description;
    scopes.hidden = !description;
    if (!description) {
      summary.textContent = "Click a paragraph in the preview, or drag across text, to format only that.";
      return;
    }
    const paragraphs = `${description.paragraphs} ${description.paragraphs === 1 ? "paragraph" : "paragraphs"}`;
    const styles = description.styles.join(", ");
    summary.textContent = hasText
      ? `${description.characters} characters in ${paragraphs} (${styles}): “${description.excerpt}${description.characters > description.excerpt.length ? "…" : ""}”`
      : `${paragraphs} (${styles}): “${description.excerpt}…”`;
    this.buttons.text.disabled = !hasText;
    this.buttons.text.title = hasText ? "" : "Drag across text in the preview to format a stretch of text";
    for (const [scope] of SCOPES) {
      this.buttons[scope].classList.toggle("active", scope === this.scope);
      this.forms[scope].hidden = scope !== this.scope;
      const { values = {}, local = [] } = description[scope] || {};
      for (const [key, field] of this.fields[scope]) field.show(values[key], local.includes(key));
      this.forms[scope].querySelector(".local-reset").disabled = !local.length;
    }
  }

  /**
   * Show the list of all local changes.
   *
   * @param {Object[]} changes  from the server: `{index, scope, block, start, end, excerpt, values, placed}`
   */
  showChanges(changes) {
    const { list, clearAll, listTitle } = this.elements;
    clear(list);
    listTitle.textContent = changes.length ? `Local changes (${changes.length})` : "No local changes yet";
    clearAll.hidden = !changes.length;
    for (const change of changes) {
      const what = Object.entries(change.values)
        .map(([key, value]) => `${this.label(change.scope, key)}: ${typeof value === "boolean" ? (value ? "yes" : "no") : value}`)
        .join(" · ");
      list.append(
        h(
          "li",
          { class: `local-change${change.placed ? "" : " lost"}` },
          h(
            "button",
            {
              type: "button",
              class: "local-pick",
              title: change.placed ? "Select this in the preview" : "Its paragraph is no longer in the manuscript",
              disabled: !change.placed,
              onclick: () => this.handlers.onPick(change),
            },
            h("span", { class: "local-scope", text: change.scope === "text" ? "Text" : "¶" }),
            h("span", { class: "local-excerpt", lang: "te", text: change.excerpt || "(empty paragraph)" }),
            h("span", { class: "local-values", text: what })
          ),
          h("button", {
            type: "button", class: "local-remove", text: "×", title: "Remove this local change",
            "aria-label": "Remove this local change", onclick: () => this.handlers.onRemove(change.index),
          })
        )
      );
    }
  }

  /** The display label of a property. */
  label(scope, key) {
    return this.fields[scope]?.get(key)?.property.label || key;
  }
}

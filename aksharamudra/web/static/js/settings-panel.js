/**
 * The settings panel, generated from the server's settings schema.
 *
 * Nothing here knows a particular setting by name (the page-size preset is
 * the one exception, because choosing it changes other fields).  Add a
 * setting on the server and it appears here.
 *
 * Each field kind of the schema has a small control class:
 *
 *   number, integer  → NumberControl   (number box, plus a slider when bounded)
 *   length           → LengthControl   (number box that converts pt / mm / in)
 *   boolean          → BooleanControl  (checkbox)
 *   choice           → ChoiceControl   (drop-down)
 *   font             → FontControl     (drop-down of the fonts in fonts/)
 *   text             → TextControl     (text box)
 *   page_preset      → PresetControl   (drop-down of publication sizes)
 */

import { h, clear, debounce, trimNumber } from "./dom.js";

/** Points per display unit. */
const UNITS = { pt: 1, mm: 72 / 25.4, in: 72 };
/** Decimals shown per display unit. */
const UNIT_DIGITS = { pt: 2, mm: 2, in: 3 };
/** Groups that start open. */
const OPEN_GROUPS = ["page", "body", "spacing"];

/** Base class of all field controls. */
class FieldControl {
  /**
   * @param {Object} field    schema entry of the field
   * @param {Object} context  `{fonts, presets, customPreset, unit}`
   */
  constructor(field, context) {
    this.field = field;
    this.context = context;
    /** Called with the new value when the user changes the control. */
    this.onChange = () => {};
    this.id = `f-${Math.random().toString(36).slice(2, 9)}`;
    this.nodes = this.build();
  }

  /** Build and return the control's elements (override). */
  build() {
    return [];
  }

  /** Show `value` in the control (override). */
  setValue(_value) {}

  /** Elements placed below the row, across both columns (optional). */
  extras() {
    return [];
  }
}

/** A number box; bounded numbers also get a slider. */
class NumberControl extends FieldControl {
  build() {
    const { field } = this;
    const bounded = typeof field.min === "number" && typeof field.max === "number";
    const step = field.step || (field.kind === "integer" ? 1 : "any");
    this.input = h("input", { type: "number", id: this.id, min: field.min, max: field.max, step });
    this.input.addEventListener("input", () => this.commit(this.input.value));
    const nodes = [];
    if (bounded) {
      this.slider = h("input", { type: "range", min: field.min, max: field.max, step, "aria-hidden": "true", tabindex: "-1" });
      this.slider.addEventListener("input", () => {
        this.input.value = this.slider.value;
        this.commit(this.slider.value);
      });
      nodes.push(this.slider);
    }
    nodes.push(this.input);
    if (field.unit) nodes.push(h("span", { class: "field-unit", text: field.unit }));
    return nodes;
  }

  /** Validate the typed text and report the number. */
  commit(text) {
    const value = this.parse(text);
    const valid = value !== null;
    this.input.closest(".field")?.classList.toggle("invalid", !valid);
    if (!valid) return;
    if (this.slider) this.slider.value = String(value);
    this.onChange(value);
  }

  /** Number typed by the user, or null if it is not acceptable. */
  parse(text) {
    if (String(text).trim() === "") return null;
    let value = Number(text);
    if (!Number.isFinite(value)) return null;
    if (this.field.kind === "integer") value = Math.round(value);
    if (typeof this.field.min === "number" && value < this.field.min) return null;
    if (typeof this.field.max === "number" && value > this.field.max) return null;
    return value;
  }

  setValue(value) {
    if (document.activeElement !== this.input) this.input.value = trimNumber(value, 3);
    if (this.slider) this.slider.value = String(value);
    this.input.closest(".field")?.classList.remove("invalid");
  }
}

/** A length: stored in points, shown in the unit chosen at the top of the panel. */
class LengthControl extends FieldControl {
  build() {
    this.input = h("input", { type: "number", id: this.id, step: "any" });
    this.unitLabel = h("span", { class: "field-unit" });
    this.input.addEventListener("input", () => {
      const shown = Number(this.input.value);
      const points = shown * UNITS[this.context.unit];
      const { min, max } = this.field;
      const valid =
        this.input.value.trim() !== "" &&
        Number.isFinite(shown) &&
        !(typeof min === "number" && points < min - 1e-6) &&
        !(typeof max === "number" && points > max + 1e-6);
      this.input.closest(".field")?.classList.toggle("invalid", !valid);
      if (valid) this.onChange(Number(points.toFixed(4)));
    });
    return [this.input, this.unitLabel];
  }

  setValue(value) {
    this.points = value;
    const unit = this.context.unit;
    this.unitLabel.textContent = unit;
    this.input.step = unit === "pt" ? "0.5" : unit === "mm" ? "0.5" : "0.05";
    if (document.activeElement !== this.input) this.input.value = trimNumber(value / UNITS[unit], UNIT_DIGITS[unit]);
    this.input.closest(".field")?.classList.remove("invalid");
  }
}

/** A checkbox. */
class BooleanControl extends FieldControl {
  build() {
    this.input = h("input", { type: "checkbox", id: this.id });
    this.input.addEventListener("change", () => this.onChange(this.input.checked));
    return [this.input];
  }

  setValue(value) {
    this.input.checked = Boolean(value);
  }
}

/** A drop-down with the choices listed in the schema. */
class ChoiceControl extends FieldControl {
  build() {
    this.select = h("select", { id: this.id }, this.options());
    this.select.addEventListener("change", () => this.onChange(this.select.value));
    return [this.select];
  }

  /** The <option> elements (override for other sources). */
  options() {
    return (this.field.choices || []).map((choice) => h("option", { value: choice.value, text: choice.label }));
  }

  setValue(value) {
    this.select.value = String(value);
    // A value the list does not know (an uninstalled font) is still shown.
    if (this.select.value !== String(value)) {
      this.select.append(h("option", { value: String(value), text: `${value} (not available)` }));
      this.select.value = String(value);
    }
  }
}

/** A drop-down of the installed fonts; the empty value means "automatic". */
class FontControl extends ChoiceControl {
  options() {
    const automatic = h("option", { value: "", text: this.field.auto || "Automatic" });
    const fonts = this.context.fonts.map((font) =>
      h("option", { value: font.id, text: font.telugu ? font.full_name : `${font.full_name} (no Telugu)` })
    );
    return [automatic, ...fonts];
  }
}

/** A text box. */
class TextControl extends FieldControl {
  build() {
    this.input = h("input", { type: "text", id: this.id, placeholder: this.field.auto || "" });
    this.input.addEventListener("input", () => this.onChange(this.input.value));
    return [this.input];
  }

  setValue(value) {
    if (document.activeElement !== this.input) this.input.value = value ?? "";
  }
}

/** The page-size drop-down: publication sizes by category, then "Custom". */
class PresetControl extends ChoiceControl {
  options() {
    const titles = { "indian-trade": "Indian book sizes", iso: "ISO sizes", "uk-trade": "UK trade sizes", "us-trade": "US trade sizes", other: "Other" };
    const groups = new Map();
    for (const preset of this.context.presets) {
      if (!groups.has(preset.category)) groups.set(preset.category, []);
      groups.get(preset.category).push(preset);
    }
    const nodes = [];
    for (const [category, presets] of groups) {
      nodes.push(
        h("optgroup", { label: titles[category] || category }, presets.map((preset) => h("option", { value: preset.id, text: preset.label })))
      );
    }
    nodes.push(h("option", { value: this.context.customPreset, text: "Custom size…" }));
    return nodes;
  }

  build() {
    const nodes = super.build();
    this.margins = h("input", { type: "checkbox", checked: true });
    this.typeSize = h("input", { type: "checkbox" });
    this.notes = h("p", { class: "preset-notes" });
    return nodes;
  }

  extras() {
    return [
      h(
        "div",
        { class: "preset-options" },
        h("label", { class: "inline", title: "Also set the margins recommended for the chosen size" }, this.margins, " with its margins"),
        h("label", { class: "inline", title: "Also set the body size and leading recommended for the chosen size" }, this.typeSize, " with its type size")
      ),
      this.notes,
    ];
  }

  setValue(value) {
    super.setValue(value);
    const preset = this.context.presets.find((entry) => entry.id === value);
    this.notes.textContent = preset && preset.notes ? preset.notes : "";
    this.notes.hidden = !this.notes.textContent;
  }
}

const CONTROLS = {
  number: NumberControl,
  integer: NumberControl,
  length: LengthControl,
  boolean: BooleanControl,
  choice: ChoiceControl,
  font: FontControl,
  text: TextControl,
  page_preset: PresetControl,
};

/** Builds the form and keeps it in step with the settings store. */
export class SettingsPanel {
  /**
   * @param {HTMLElement} root    where the form goes
   * @param {Object[]} schema     groups with their fields
   * @param {SettingsStore} store
   * @param {Object} options      `{fonts, presets, customPreset, unit, openGroups, onPreset, onGroupToggle}`
   */
  constructor(root, schema, store, options) {
    this.root = root;
    this.schema = schema;
    this.store = store;
    this.context = {
      fonts: options.fonts || [],
      presets: options.presets || [],
      customPreset: options.customPreset || "custom",
      unit: options.unit || "pt",
    };
    this.openGroups = new Set(options.openGroups || OPEN_GROUPS);
    this.onPreset = options.onPreset || (() => {});
    this.onGroupToggle = options.onGroupToggle || (() => {});
    this.showAdvanced = false;
    this.filter = "";
    /** `group.key` → `{row, control, field, group}` */
    this.rows = new Map();
    /** group key → `{element, changed}` */
    this.groups = new Map();
    this.build();
    this.store.subscribe(() => this.refresh());
  }

  /** Build the whole form. */
  build() {
    clear(this.root);
    this.rows.clear();
    this.groups.clear();
    for (const group of this.schema) this.root.append(this.buildGroup(group));
    this.refresh();
  }

  buildGroup(group) {
    const changed = h("button", {
      type: "button",
      class: "group-changed",
      title: "Reset this group to its defaults",
      onclick: (event) => {
        event.preventDefault();
        this.store.reset(group.key);
      },
    });
    const body = h("div", { class: "group-body" }, group.fields.map((field) => this.buildField(group, field)));
    const element = h(
      "details",
      { class: "group", open: this.openGroups.has(group.key), dataset: { group: group.key } },
      h("summary", {}, h("span", { class: "group-title", text: group.title }), changed),
      group.description ? h("p", { class: "group-description", text: group.description }) : null,
      body
    );
    element.addEventListener("toggle", () => {
      if (element.open) this.openGroups.add(group.key);
      else this.openGroups.delete(group.key);
      this.onGroupToggle([...this.openGroups]);
    });
    this.groups.set(group.key, { element, changed });
    return element;
  }

  buildField(group, field) {
    const Control = CONTROLS[field.kind] || TextControl;
    const control = new Control(field, this.context);
    control.onChange = (value) => this.userChanged(group, field, value);
    const help = field.help ? h("p", { class: "field-help", text: field.help, hidden: true }) : null;
    const row = h(
      "div",
      { class: `field${field.advanced ? " advanced" : ""}`, dataset: { path: `${group.key}.${field.key}` } },
      h(
        "div",
        { class: "field-label" },
        h("button", {
          type: "button",
          class: "field-reset",
          title: "Changed — click to restore the default",
          "aria-label": `Reset ${field.label}`,
          onclick: () => this.store.reset(group.key, field.key),
        }),
        h("label", { for: control.id, text: field.label, title: field.help || field.label }),
        help
          ? h("button", {
              type: "button",
              class: "field-help-toggle",
              text: "?",
              "aria-label": `About ${field.label}`,
              onclick: () => { help.hidden = !help.hidden; },
            })
          : null
      ),
      h("div", { class: "field-control" }, control.nodes),
      control.extras(),
      help
    );
    this.rows.set(`${group.key}.${field.key}`, { row, control, field, group });
    return row;
  }

  /** The user changed a control: update the store (and related fields). */
  userChanged(group, field, value) {
    if (field.kind === "page_preset") {
      const control = this.rows.get(`${group.key}.${field.key}`).control;
      this.onPreset(value, { margins: control.margins.checked, typeSize: control.typeSize.checked });
      return;
    }
    // Typing a width or height means "my own size": leave the preset.
    if (group.key === "page" && (field.key === "width" || field.key === "height")) {
      this.store.set("page", "preset", this.context.customPreset);
    }
    this.store.set(group.key, field.key, value);
  }

  /** Show lengths in another unit. */
  setUnit(unit) {
    this.context.unit = unit;
    this.refresh();
  }

  /** Show or hide the advanced settings. */
  setAdvanced(show) {
    this.showAdvanced = show;
    this.refresh();
  }

  /** Show only settings whose label, group or help contains `text`. */
  setFilter(text) {
    this.filter = text.trim().toLowerCase();
    this.refresh();
  }

  /** Replace the font list (after a rescan). */
  setFonts(fonts) {
    this.context.fonts = fonts;
    this.build();
  }

  /** Bring every control, marker and visibility rule up to date. */
  refresh() {
    const counts = new Map();
    const visible = new Map();
    for (const { row, control, field, group } of this.rows.values()) {
      const value = this.store.get(group.key, field.key);
      control.setValue(value);
      const changed = this.store.isChanged(group.key, field.key);
      row.classList.toggle("changed", changed);
      if (changed) counts.set(group.key, (counts.get(group.key) || 0) + 1);
      const matches =
        !this.filter ||
        `${field.label} ${group.title} ${field.help || ""} ${field.key}`.toLowerCase().includes(this.filter);
      // A changed advanced setting stays visible: nothing is changed out of sight.
      const show = matches && (this.showAdvanced || !field.advanced || changed || Boolean(this.filter));
      row.hidden = !show;
      if (show) visible.set(group.key, true);
    }
    for (const [key, { element, changed }] of this.groups) {
      const count = counts.get(key) || 0;
      changed.textContent = count ? `${count} changed · reset` : "";
      changed.hidden = !count;
      element.hidden = !visible.get(key);
      if (this.filter && visible.get(key)) element.open = true;
    }
  }
}

/** `debounce` re-exported for callers that only import this module. */
export { debounce };

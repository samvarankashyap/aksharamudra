/**
 * The "History" panel: the saved versions of the manuscript.
 *
 * Every version is a full copy of the manuscript and its settings, kept by
 * the server beside the file.  The panel lists them, newest first, and lets
 * the user
 *
 *   - save the present state as a version, with a note;
 *   - compare a version with the present text (a line-by-line difference);
 *   - go back to a version (the present state is saved first, so going back
 *     can itself be undone);
 *   - give a version a note, which also keeps an automatic version for good.
 *
 * The panel only shows and asks; the application does the work.
 */

import { h, clear } from "./dom.js";

const KIND_LABELS = {
  original: "original file",
  auto: "auto-saved",
  manual: "saved",
  restore: "restore point",
  external: "changed outside",
};

/** "Today 3:42 pm", "12 Mar 2026, 9:05 am". */
function formatTime(seconds) {
  const date = new Date(seconds * 1000);
  const time = date.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  if (date.toDateString() === new Date().toDateString()) return `Today ${time}`;
  return `${date.toLocaleDateString([], { day: "numeric", month: "short", year: "numeric" })}, ${time}`;
}

export class VersionsPanel {
  /**
   * @param {Object} elements  `{status, note, save, list, diff}`
   * @param {Object} handlers
   * @param {(note: string) => Promise<void>} handlers.onSave
   * @param {(version: Object) => Promise<Object>} handlers.onCompare   resolves to a difference
   * @param {(version: Object) => void} handlers.onRestore
   * @param {(version: Object, note: string) => void} handlers.onRename
   */
  constructor(elements, handlers) {
    this.elements = elements;
    this.handlers = handlers;
    this.compared = null;
    elements.save.addEventListener("click", () => this.save());
    elements.note.addEventListener("keydown", (event) => {
      if (event.key === "Enter") this.save();
    });
  }

  /** Show that there is no file, hence no history. */
  showUnavailable(message) {
    const { status, note, save, list, diff } = this.elements;
    status.textContent = message;
    note.disabled = true;
    save.disabled = true;
    clear(list);
    clear(diff);
  }

  /** Show the list of versions (newest first). */
  show(versions, fileName) {
    const { status, note, save, list } = this.elements;
    note.disabled = false;
    save.disabled = false;
    status.textContent = versions.length
      ? `${versions.length} ${versions.length === 1 ? "version" : "versions"} of ${fileName}`
      : `No versions of ${fileName} yet. The first is saved with your first change.`;
    clear(list);
    for (const version of versions) list.append(this.item(version));
  }

  /** Show how a version differs from the present text. */
  showDiff(version, difference) {
    const { diff } = this.elements;
    clear(diff);
    this.compared = version.id;
    const title = difference.hunks.length
      ? `Version ${version.id} → now: ${difference.added} added, ${difference.removed} removed (lines)`
      : `Version ${version.id} has the same text as now.`;
    diff.append(
      h(
        "div",
        { class: "diff-head" },
        h("span", { text: title }),
        h("button", { type: "button", class: "button small", text: "Close", onclick: () => this.hideDiff() })
      )
    );
    for (const hunk of difference.hunks) {
      const block = h("div", { class: "diff-hunk" }, h("div", { class: "diff-where", text: `line ${hunk.new_start}` }));
      for (const line of hunk.lines) {
        const kind = line.op === "+" ? "added" : line.op === "-" ? "removed" : "same";
        block.append(h("div", { class: `diff-line ${kind}`, lang: "te" }, h("span", { class: "diff-op", text: line.op }), h("span", { text: line.text || " " })));
      }
      diff.append(block);
    }
    diff.scrollIntoView({ block: "nearest" });
  }

  hideDiff() {
    this.compared = null;
    clear(this.elements.diff);
  }

  // ---------------------------------------------------------------- internal

  async save() {
    const { note, save } = this.elements;
    save.disabled = true;
    try {
      await this.handlers.onSave(note.value.trim());
      note.value = "";
    } finally {
      save.disabled = false;
    }
  }

  /** One row of the list. */
  item(version) {
    const label = KIND_LABELS[version.kind] || version.kind;
    const noteText = version.note || (version.kind === "auto" ? "" : label);
    const compare = h("button", { type: "button", class: "button small", text: "Compare", title: "Show how this version differs from the present text" });
    compare.addEventListener("click", async () => {
      compare.disabled = true;
      try {
        this.showDiff(version, await this.handlers.onCompare(version));
      } finally {
        compare.disabled = false;
      }
    });
    const restore = h("button", {
      type: "button", class: "button small", text: "Go back to this",
      title: "Bring this version back. The present state is saved as a version first.",
      onclick: () => this.handlers.onRestore(version),
    });
    const rename = h("button", {
      type: "button", class: "button small", text: version.note ? "Edit note" : "Add note",
      title: "A note names the version; an auto-saved version with a note is kept for good.",
      onclick: () => {
        const note = window.prompt("Note for this version:", version.note || "");
        if (note !== null) this.handlers.onRename(version, note);
      },
    });
    return h(
      "li",
      { class: `version ${version.kind}` },
      h(
        "div",
        { class: "version-head" },
        h("span", { class: "version-id", text: `#${version.id}` }),
        h("span", { class: "version-time", text: formatTime(version.time) }),
        h("span", { class: "version-kind", text: label })
      ),
      noteText ? h("div", { class: "version-note", lang: "te", text: noteText }) : null,
      h("div", { class: "version-size", text: `${version.words.toLocaleString()} words · ${version.lines.toLocaleString()} lines` }),
      h("div", { class: "version-actions" }, compare, restore, rename)
    );
  }
}

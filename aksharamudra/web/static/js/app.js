/**
 * Akshara Mudra — the application.
 *
 * `App` wires the parts together:
 *
 *   SettingsStore ──► SettingsPanel        (the form shows the store)
 *        │
 *        └─► schedulePreview ──► ApiClient.preview ──► PdfView
 *
 * Every change of a setting or of the manuscript asks the server for a new
 * PDF after a short pause.  A newer request cancels an older one, so the
 * preview always ends on the latest state.
 *
 * The *document* is the manuscript text plus the settings (which include
 * the local formatting).  Every change to it goes through
 * `documentChanged()`, which
 *
 *   - records the new state for undo / redo        (UndoHistory),
 *   - schedules the new preview, and
 *   - saves it into the manuscript file            (DocumentSaver),
 *
 * and every state brought back — by undo, redo, a restored version or a
 * reloaded file — goes through `applyState()`.
 */

import { ApiClient } from "./api.js";
import { h, clear, debounce, downloadBlob } from "./dom.js";
import { UndoHistory } from "./history.js";
import { AksharaInspector } from "./inspector.js";
import { LocalPanel } from "./local-panel.js";
import { ParagraphEditor } from "./paragraph-editor.js";
import { PdfView } from "./pdf-view.js";
import { DocumentSaver } from "./saver.js";
import { SelectionLayer } from "./selection.js";
import { SettingsPanel } from "./settings-panel.js";
import { ManuscriptMemory, SettingsStore, ViewMemory } from "./store.js";
import { VersionsPanel } from "./versions-panel.js";

/** Pause before re-typesetting after a settings change / a key stroke, in ms. */
const SETTINGS_DELAY = 120;
const TYPING_DELAY = 400;
/** Words the akshara inspector opens with. */
const INSPECTOR_SAMPLE = "స్త్రీత్వం ద్రౌపది కృష్ణార్జునులు రామన్";

/** Show script errors on the page instead of only in the console. */
function reportErrors() {
  const box = document.getElementById("js-errors");
  const show = (message) => {
    box.hidden = false;
    box.textContent += `${message}\n`;
  };
  window.addEventListener("error", (event) => show(`${event.message} (${event.filename}:${event.lineno})`));
  window.addEventListener("unhandledrejection", (event) => {
    const reason = event.reason;
    if (reason && reason.name === "AbortError") return;
    show(`Unhandled: ${reason && reason.stack ? reason.stack : reason}`);
  });
}

class App {
  constructor() {
    this.api = new ApiClient();
    this.view = new ViewMemory();
    /** `{name, markdown}` of the manuscript being typeset. */
    this.manuscript = { name: "", markdown: "" };
    this.sample = { name: "", markdown: "" };
    this.controller = null;
    this.requests = 0;
    this.lastInfo = null;
    this.elements = Object.fromEntries(
      [
        "doc-name", "open-manuscript", "manuscript-file", "save-settings", "load-settings", "settings-file",
        "reset-settings", "settings-filter", "length-unit", "show-advanced", "settings-form", "manuscript",
        "revert-manuscript", "akshara-text", "akshara-summary", "akshara-units", "zoom", "zoom-in", "zoom-out",
        "view-mode", "page-indicator", "busy", "timing", "error-banner", "viewport", "problems", "problems-toggle",
        "stats", "selection-summary", "selection-scopes", "local-form", "local-changes", "local-list-title", "clear-local",
        "undo", "redo", "save-status", "conflict-bar", "conflict-text", "conflict-reload", "conflict-overwrite",
        "edit-paragraph", "download-manuscript", "manuscript-hint", "versions-status", "version-note", "save-version",
        "versions-list", "version-diff",
      ].map((id) => [id, document.getElementById(id)])
    );
    /** True while a whole state is being put in place (no undo step, no save for the pieces). */
    this.applying = false;
  }

  /** The document as undo, saving and the version history see it. */
  state() {
    return { markdown: this.manuscript.markdown, settings: this.store.snapshot() };
  }

  /** Load the schema and the sample, build the interface, show the first preview. */
  async start() {
    const boot = await this.api.bootstrap();
    this.boot = boot;
    this.sample = boot.sample;
    /** The manuscript file the server edits, or null when it was started without one. */
    this.workspace = boot.workspace || null;
    this.store = new SettingsStore(boot.defaults, boot.retired_defaults);
    const adopted = this.openWorkspace();
    this.panel = new SettingsPanel(this.elements["settings-form"], boot.schema, this.store, {
      fonts: boot.fonts,
      presets: boot.presets,
      customPreset: boot.custom_preset,
      unit: this.view.get("unit", "pt"),
      openGroups: this.view.get("openGroups", undefined),
      onPreset: (preset, options) => this.choosePreset(preset, options),
      onGroupToggle: (groups) => this.view.set("openGroups", groups),
    });
    this.pdf = new PdfView(this.elements.viewport, {
      zoom: this.parseZoom(this.view.get("zoom", "fit-page")),
      mode: this.view.get("mode", "spread"),
      onPage: (page, count) => {
        this.elements["page-indicator"].textContent = count ? `Page ${page} of ${count}` : "";
      },
      // Pages were rebuilt (new PDF, zoom): put the selection and an open
      // paragraph editor back on them.
      onLayout: () => {
        if (this.selection) this.selection.draw();
        if (this.editor) this.editor.place();
      },
      onPageDrawn: (page) => this.selection && this.selection.drawPage(page),
    });
    // Selecting text in the preview, and the panel that formats the selection.
    this.selection = new SelectionLayer(
      this.elements.viewport,
      this.pdf,
      (page) => (this.lastInfo && this.lastInfo.job ? this.api.pageMap(this.lastInfo.job, page) : Promise.resolve(null)),
      () => this.selectionChanged()
    );
    this.localPanel = new LocalPanel(
      {
        summary: this.elements["selection-summary"],
        scopes: this.elements["selection-scopes"],
        form: this.elements["local-form"],
        list: this.elements["local-changes"],
        listTitle: this.elements["local-list-title"],
        clearAll: this.elements["clear-local"],
      },
      boot.local_schema,
      boot.fonts,
      {
        onFormat: (scope, values) => this.formatSelection(scope, values),
        onPick: (change) => this.selection.select(change.block, change.start, change.end),
        onRemove: (index) => this.store.setLocalChanges(this.store.localChanges.filter((_, position) => position !== index)),
        onRemoveAll: () => {
          if (window.confirm("Remove every local change? The book's settings stay as they are.")) this.store.setLocalChanges([]);
        },
      }
    );
    this.inspector = new AksharaInspector(
      { input: this.elements["akshara-text"], summary: this.elements["akshara-summary"], units: this.elements["akshara-units"] },
      this.api,
      () => this.store.get("shaping", "final_virama") || "separate"
    );
    // Retyping a paragraph where it stands in the preview.
    this.editor = new ParagraphEditor(this.elements.viewport, this.pdf, this.selection, {
      loadSource: (block) => this.api.paragraphSource(this.manuscript.markdown, this.store.snapshot(), block),
      onCommit: (block, text) => this.commitParagraph(block, text),
      onMessage: (message) => this.showError(message),
    });
    this.selection.onEdit = (block, page) => this.editor.edit(block, page);
    this.versions = new VersionsPanel(
      {
        status: this.elements["versions-status"],
        note: this.elements["version-note"],
        save: this.elements["save-version"],
        list: this.elements["versions-list"],
        diff: this.elements["version-diff"],
      },
      {
        onSave: (note) => this.saveVersion(note),
        onCompare: (version) => this.api.diffVersion(version.id, this.manuscript.markdown),
        onRestore: (version) => this.restoreVersion(version),
        onRename: (version, note) => this.renameVersion(version, note),
      }
    );
    this.history = new UndoHistory(() => this.showUndoState());
    this.saver = new DocumentSaver(this.api, this.workspace, {
      getState: () => this.state(),
      onStatus: (status, detail) => this.showSaveStatus(status, detail),
      onConflict: (state) => this.showConflict(state),
      onSaved: () => this.refreshVersions({ onlyIfOpen: true }),
    });

    this.schedulePreview = debounce(() => this.preview(), SETTINGS_DELAY);
    this.scheduleTypedPreview = debounce(() => this.preview(), TYPING_DELAY);
    this.store.subscribe((change) => {
      if (!change.key || change.key === "final_virama") this.inspector.update();
      if (this.applying) return;
      // Dragging one slider is one undo step, not one per pixel.
      this.documentChanged({ key: change.group && change.key ? `setting:${change.group}.${change.key}` : null });
    });

    this.bindTabs();
    this.bindToolbar();
    this.bindManuscript();
    this.bindStage();
    this.bindHistory();
    this.showManuscript();
    this.history.reset(this.state());
    // Edits found in the browser were taken over: they belong in the file now.
    if (adopted) this.saver.changed();
    this.inspector.setText(INSPECTOR_SAMPLE);
    if (boot.font_problems && boot.font_problems.length) this.showProblems(boot.font_problems, 0);
    await this.preview();
    // "?select=3:0-20" selects characters 0–20 of paragraph 3 on arrival
    // (a link to a place in the book; also used by automated page checks).
    const wanted = /^(\d+):(\d+)-(\d+)$/.exec(new URLSearchParams(window.location.search).get("select") || "");
    if (wanted) this.selection.select(Number(wanted[1]), Number(wanted[2]), Number(wanted[3]));
    // "&apply=paragraph:alignment=center" then formats that selection (automated checks only).
    const apply = /^(text|paragraph):(\w+)=(.+)$/.exec(new URLSearchParams(window.location.search).get("apply") || "");
    if (wanted && apply) {
      const raw = apply[3];
      const value = raw === "true" ? true : raw === "false" ? false : Number.isFinite(Number(raw)) ? Number(raw) : raw;
      await this.formatSelection(apply[1], { [apply[2]]: value });
    }
    await this.runUrlActions(new URLSearchParams(window.location.search));
  }

  /**
   * Further actions named in the address, for automated page checks:
   * "edit=4" opens the paragraph editor on paragraph 4, "type=…" then puts
   * that text in front of the paragraph and saves the edit, "undo=1" takes
   * the last change back, "tab=history" opens a tab.
   */
  async runUrlActions(query) {
    const settle = () => new Promise((resolve) => setTimeout(resolve, 400));
    if (/^\d+$/.test(query.get("edit") || "")) {
      await settle();
      await this.editor.edit(Number(query.get("edit")), Number(query.get("page") || 0));
      if (query.get("type") && this.editor.open) {
        this.editor.textarea.value = query.get("type") + this.editor.textarea.value;
        await this.editor.commit();
        await settle();
      }
    }
    if (query.get("undo")) {
      await settle();
      this.undo();
    }
    if (query.get("tab")) this.selectTab(query.get("tab"));
  }

  // ------------------------------------------------------------- the document

  /**
   * Decide which manuscript and settings to start with.  With a manuscript
   * file the file is what counts; without one, the copy this browser kept.
   * Returns true if edits kept by the browser replaced the file's text.
   */
  openWorkspace() {
    const remembered = ManuscriptMemory.load();
    if (!this.workspace) {
      this.manuscript = remembered || { ...this.sample };
      return false;
    }
    let markdown = this.workspace.markdown;
    let adopted = false;
    const kept = remembered && remembered.name === this.workspace.name ? remembered.markdown.replace(/\r\n?/g, "\n") : null;
    if (kept !== null && kept !== markdown) {
      // Edits from before files were saved automatically: ask once where they belong.
      adopted = window.confirm(
        `This browser holds edits to ${this.workspace.name} that are not in the file.\n\n` +
        "OK: use them (they are saved into the file; the file's present text is kept in History).\n" +
        "Cancel: use the file as it is and forget the browser's copy."
      );
      if (adopted) markdown = kept;
    }
    ManuscriptMemory.clear();
    this.manuscript = { name: this.workspace.name, markdown };
    if (this.workspace.settings) this.store.replace(this.workspace.settings);
    return adopted;
  }

  /**
   * The manuscript or the settings changed: remember it for undo, show it,
   * save it.
   *
   * @param {Object} [how]
   * @param {string|null} [how.key]   changes with the same key in quick succession are one undo step
   * @param {boolean} [how.typing]    wait a little longer before typesetting
   * @param {boolean} [how.now]       typeset and save at once
   */
  documentChanged({ key = null, typing = false, now = false } = {}) {
    this.history.record(this.state(), key);
    if (!this.saver.enabled) ManuscriptMemory.save(this.manuscript.name, this.manuscript.markdown);
    this.saver.changed();
    if (now) {
      this.schedulePreview.cancel();
      this.scheduleTypedPreview.cancel();
      this.preview();
      this.saver.save();
    } else if (typing) {
      this.scheduleTypedPreview();
    } else {
      this.schedulePreview();
    }
  }

  /**
   * Put a whole state in place (undo, redo, a restored version, a reloaded
   * file).  It is not recorded as a new undo step.
   *
   * @param {{markdown: string, settings: Object}} state
   * @param {Object} [options]
   * @param {boolean} [options.save]  write it into the file too (default true)
   */
  applyState(state, { save = true } = {}) {
    this.editor.cancel();
    this.applying = true;
    try {
      this.manuscript.markdown = state.markdown;
      this.showManuscript();
      this.store.replace(state.settings);
    } finally {
      this.applying = false;
    }
    if (!this.saver.enabled) ManuscriptMemory.save(this.manuscript.name, this.manuscript.markdown);
    this.schedulePreview.cancel();
    this.scheduleTypedPreview.cancel();
    this.preview();
    if (save) this.saver.changed();
  }

  /** Take the last change back. */
  undo() {
    const state = this.history.undo();
    if (state) this.applyState(state);
  }

  /** Bring back the change that was last undone. */
  redo() {
    const state = this.history.redo();
    if (state) this.applyState(state);
  }

  showUndoState() {
    this.elements.undo.disabled = !this.history.canUndo;
    this.elements.redo.disabled = !this.history.canRedo;
  }

  /** The paragraph editor kept an edit: rewrite that paragraph of the manuscript. */
  async commitParagraph(block, text) {
    const result = await this.api.replaceParagraph(this.manuscript.markdown, this.store.snapshot(), block, text);
    if (!result.changed) return;
    this.applying = true;
    try {
      this.manuscript.markdown = result.markdown;
      this.showManuscript();
      // Local formatting moved along with the text it belongs to.
      this.store.setLocalChanges(result.settings.local_changes || []);
    } finally {
      this.applying = false;
    }
    this.hideError();
    this.documentChanged({ now: true });
  }

  // ------------------------------------------------------ saving and versions

  /** Say in the top bar whether the manuscript is in its file. */
  showSaveStatus(status, detail) {
    const label = this.elements["save-status"];
    const name = detail.name || "the file";
    const texts = {
      off: this.workspace ? "Browser copy — not saved to a file" : "Not saved to a file",
      saved: `✓ Saved to ${name}`,
      unsaved: "Saving…",
      saving: "Saving…",
      conflict: "⚠ The file changed on disk",
      error: "⚠ Not saved",
    };
    label.textContent = texts[status] || "";
    label.className = `save-status ${status}`;
    label.title = status === "error" ? detail.message || ""
      : status === "off" ? "Start the application with --manuscript your_book.md to save edits into the file."
      : status === "saved" ? "Every change is written to the file as you make it. Earlier states are in the History tab."
      : "";
    if (status === "error") this.showError(`${name} could not be saved: ${detail.message}`);
  }

  /** Another program changed the file: let the user choose which text wins. */
  showConflict(state) {
    this.conflictState = state;
    this.elements["conflict-text"].textContent =
      `${this.saver.name} was changed by another program while you were working here.`;
    this.elements["conflict-bar"].hidden = false;
  }

  /** Conflict answer: take the file's text (mine stays reachable with Undo). */
  async reloadFromFile() {
    try {
      const state = this.conflictState || (await this.api.workspace());
      this.conflictState = null;
      this.elements["conflict-bar"].hidden = true;
      this.manuscript.name = state.name;
      this.saver.enabled = true;
      this.saver.name = state.name;
      this.applyState({ markdown: state.markdown, settings: state.settings || this.store.snapshot() }, { save: false });
      this.history.record(this.state());
      this.saver.adopt(state.revision);
      this.refreshVersions({ onlyIfOpen: true });
    } catch (error) {
      this.showError(error.message);
    }
  }

  /** Conflict answer: my text wins (the file's text is kept in the history). */
  async overwriteFile() {
    this.conflictState = null;
    this.elements["conflict-bar"].hidden = true;
    await this.saver.overwrite();
  }

  /** Fill the History panel. */
  async refreshVersions({ onlyIfOpen = false } = {}) {
    if (onlyIfOpen && this.view.get("tab", "settings") !== "history") return;
    if (!this.saver.enabled) {
      this.versions.showUnavailable(
        this.workspace
          ? "This manuscript is a copy held in the browser. Use “Reload file” in the Manuscript tab to return to the file and its history."
          : "Versions are kept for a manuscript file. Start the application with: python run.py --manuscript your_book.md"
      );
      return;
    }
    try {
      this.versions.show(await this.api.versions(), this.saver.name);
    } catch (error) {
      this.showError(error.message);
    }
  }

  /** Keep the present state as a version. */
  async saveVersion(note) {
    try {
      const { markdown, settings } = this.state();
      const result = await this.api.saveVersion(markdown, settings, note, this.saver.revision);
      this.saver.adopt(result.revision);
      await this.refreshVersions();
    } catch (error) {
      if (error.status === 409) this.showConflict(error.data ? error.data.state : null);
      else this.showError(error.message);
    }
  }

  /** Go back to an earlier version (the present state is saved first). */
  async restoreVersion(version) {
    const label = version.note ? `version ${version.id} (“${version.note}”)` : `version ${version.id}`;
    if (!window.confirm(`Go back to ${label}?\n\nThe present state is saved as a version first, and Undo brings it back.`)) return;
    try {
      const { markdown, settings } = this.state();
      const state = await this.api.restoreVersion(version.id, markdown, settings);
      this.applyState({ markdown: state.markdown, settings: state.settings || settings }, { save: false });
      this.history.record(this.state());
      this.saver.adopt(state.revision);
      this.versions.hideDiff();
      await this.refreshVersions();
    } catch (error) {
      this.showError(error.message);
    }
  }

  async renameVersion(version, note) {
    try {
      await this.api.setVersionNote(version.id, note);
      await this.refreshVersions();
    } catch (error) {
      this.showError(error.message);
    }
  }

  // ------------------------------------------------------------------ preview

  /** Typeset the current manuscript with the current settings and show the PDF. */
  async preview() {
    if (this.controller) this.controller.abort();
    const controller = new AbortController();
    this.controller = controller;
    const request = ++this.requests;
    const { busy, timing } = this.elements;
    busy.hidden = false;
    const started = performance.now();
    try {
      const { pdf, info } = await this.api.preview(this.manuscript.markdown, this.store.snapshot(), controller.signal);
      if (request !== this.requests) return;
      // The pages are about to change: page maps of the old preview are void.
      this.lastInfo = info;
      this.selection.reset();
      await this.pdf.show(pdf);
      if (request !== this.requests) return;
      this.refreshSelectionPanel();
      this.hideError();
      this.showInfo(info);
      const server = Object.values(info.timings_ms || {}).reduce((sum, value) => sum + value, 0);
      timing.textContent = `typeset ${Math.round(server)} ms · shown in ${Math.round(performance.now() - started)} ms`;
      document.body.dataset.preview = "ready";
    } catch (error) {
      if (error.name === "AbortError" || request !== this.requests) return;
      // The last good preview stays on screen; the banner says what is wrong.
      this.showError(error.message);
      document.body.dataset.preview = "error";
    } finally {
      if (request === this.requests) busy.hidden = true;
    }
  }

  /** Fill the status bar from the preview statistics. */
  showInfo(info) {
    const stats = info.stats || {};
    const { stats: bar } = this.elements;
    clear(bar);
    const add = (text, bad = false) => bar.append(h("span", { text, class: bad ? "bad" : null }));
    add(`${stats.pages ?? info.pages ?? 0} pages`);
    add(`${stats.lines ?? 0} lines`);
    add(`${stats.words ?? 0} words`);
    add(`${stats.aksharas ?? 0} aksharas`);
    if (stats.hyphenated_lines) add(`${stats.hyphenated_lines} divided words`);
    if (stats.loose_lines) add(`${stats.loose_lines} loose lines`);
    if (stats.overfull_lines) add(`${stats.overfull_lines} overfull lines`, true);
    add(`${Math.round((info.bytes || 0) / 1024)} KB`);
    this.elements["doc-name"].textContent = [info.title, info.author].filter(Boolean).join(" — ") || this.manuscript.name;
    this.showProblems(info.problems || [], info.more_problems || 0);
  }

  /** List the typesetter's warnings behind a button in the status bar. */
  showProblems(problems, more) {
    const { problems: box, "problems-toggle": toggle } = this.elements;
    clear(box);
    const count = problems.length + more;
    toggle.hidden = count === 0;
    toggle.textContent = `${count} ${count === 1 ? "note" : "notes"}`;
    if (count === 0) {
      box.hidden = true;
      return;
    }
    const list = h("ul", {}, problems.map((problem) => h("li", { text: problem })));
    if (more) list.append(h("li", { text: `… and ${more} more.` }));
    box.append(list);
  }

  showError(message) {
    const banner = this.elements["error-banner"];
    banner.textContent = message;
    banner.hidden = false;
  }

  hideError() {
    this.elements["error-banner"].hidden = true;
  }

  // ---------------------------------------------------------------- selection

  /** The user selected something in the preview (or cleared the selection). */
  selectionChanged() {
    if (this.selection.active) this.selectTab("selection");
    this.elements["edit-paragraph"].disabled = !this.selection.active;
    this.refreshSelectionPanel();
  }

  /** Ask the server what the selection looks like, and list the local changes. */
  async refreshSelectionPanel() {
    const round = (this.describes = (this.describes || 0) + 1);
    const markdown = this.manuscript.markdown;
    const settings = this.store.snapshot();
    try {
      const description = this.selection.active
        ? await this.api.describeSelection(markdown, settings, this.selection.ranges())
        : null;
      const listed = settings.local_changes && settings.local_changes.length
        ? (await this.api.localChanges(markdown, settings)).changes
        : [];
      if (round !== this.describes) return; // a newer request is on its way
      this.localPanel.show(description && description.paragraphs ? description : null);
      this.localPanel.showChanges(listed);
    } catch (error) {
      if (error.name !== "AbortError") this.showError(error.message);
    }
  }

  /** Apply (or clear, with null values) formatting to the selection only. */
  async formatSelection(scope, values) {
    if (!this.selection.active) return;
    try {
      const result = await this.api.formatSelection(
        this.manuscript.markdown, this.store.snapshot(), scope, this.selection.ranges(), values
      );
      // The store announces the change; that triggers the new preview.
      this.store.setLocalChanges(result.settings.local_changes || []);
    } catch (error) {
      this.showError(error.message);
    }
  }

  // ----------------------------------------------------------------- settings

  /** Switch to another publication size (the server knows the sizes). */
  async choosePreset(preset, options) {
    try {
      const result = await this.api.applyPreset(this.store.snapshot(), preset, options);
      this.store.merge(result.settings);
    } catch (error) {
      this.showError(error.message);
      this.panel.refresh();
    }
  }

  /** Download the settings as a JSON file. */
  saveSettings() {
    const text = JSON.stringify(this.store.snapshot(), null, 2);
    const base = (this.lastInfo && this.lastInfo.basename) || "book";
    downloadBlob(new Blob([text], { type: "application/json" }), `${base}.settings.json`);
  }

  /** Read settings from a JSON file chosen by the user. */
  async loadSettings(file) {
    try {
      this.store.replace(JSON.parse(await file.text()));
    } catch {
      this.showError(`${file.name} is not a settings file (it is not valid JSON).`);
    }
  }

  // --------------------------------------------------------------- manuscript

  /** Put the manuscript into the editor and the title bar. */
  showManuscript() {
    this.elements.manuscript.value = this.manuscript.markdown;
    this.elements["doc-name"].textContent = this.manuscript.name;
  }

  /**
   * Use a Markdown file chosen by the user.  The browser cannot write to a
   * file picked this way, so the manuscript becomes a copy held in the
   * browser: nothing is saved to disk until "Reload file" returns to the
   * file the application was started on.
   */
  async openManuscript(file) {
    this.editor.cancel();
    await this.saver.save();
    this.saver.detach();
    this.manuscript = { name: file.name, markdown: await file.text() };
    ManuscriptMemory.save(this.manuscript.name, this.manuscript.markdown);
    this.lastInfo = null;
    this.showManuscript();
    this.history.reset(this.state());
    this.refreshVersions({ onlyIfOpen: true });
    this.preview();
  }

  /** Read the manuscript again: from its file, or the sample when there is no file. */
  async revertManuscript() {
    if (this.workspace) {
      ManuscriptMemory.clear();
      this.conflictState = null;
      await this.reloadFromFile();
      return;
    }
    this.manuscript = { ...this.sample };
    ManuscriptMemory.clear();
    this.showManuscript();
    this.documentChanged({ now: true });
  }

  /** Download the manuscript as a Markdown file. */
  downloadManuscript() {
    const name = /\.(md|markdown|txt)$/i.test(this.manuscript.name) ? this.manuscript.name : `${this.manuscript.name || "manuscript"}.md`;
    downloadBlob(new Blob([this.manuscript.markdown], { type: "text/markdown;charset=utf-8" }), name);
  }

  // ------------------------------------------------------------------ exports

  /** Download the book in one of the export formats. */
  async exportFile(kind, button) {
    this.schedulePreview.cancel();
    button.disabled = true;
    try {
      const { blob, filename } = await this.api.exportFile(kind, this.manuscript.markdown, this.store.snapshot());
      downloadBlob(blob, filename);
      this.hideError();
    } catch (error) {
      this.showError(`Export failed: ${error.message}`);
    } finally {
      button.disabled = false;
    }
  }

  // ------------------------------------------------------------------ binding

  bindTabs() {
    const tabs = [...document.querySelectorAll(".tab")];
    const panels = [...document.querySelectorAll(".panel")];
    const select = (name) => {
      for (const tab of tabs) tab.classList.toggle("active", tab.dataset.tab === name);
      for (const panel of panels) panel.classList.toggle("active", panel.dataset.panel === name);
      this.view.set("tab", name);
    };
    for (const tab of tabs) tab.addEventListener("click", () => select(tab.dataset.tab));
    this.selectTab = (name) => {
      if (!tabs.some((tab) => tab.dataset.tab === name)) return;
      select(name);
      if (name === "history") this.refreshVersions();
    };
    for (const tab of tabs) tab.addEventListener("click", () => tab.dataset.tab === "history" && this.refreshVersions());
    this.selectTab(this.view.get("tab", "settings"));
  }

  /** Undo / redo buttons and keys, the conflict bar, leaving the page. */
  bindHistory() {
    const el = this.elements;
    el.undo.addEventListener("click", () => this.undo());
    el.redo.addEventListener("click", () => this.redo());
    document.addEventListener("keydown", (event) => {
      if (!(event.ctrlKey || event.metaKey) || event.altKey) return;
      const key = event.key.toLowerCase();
      const redo = key === "y" || (key === "z" && event.shiftKey);
      if (key !== "z" && !redo) return;
      // Inside a text box the browser's own undo takes back the typing.
      if (App.editsText(event.target)) return;
      event.preventDefault();
      if (redo) this.redo();
      else this.undo();
    });
    el["conflict-reload"].addEventListener("click", () => this.reloadFromFile());
    el["conflict-overwrite"].addEventListener("click", () => this.overwriteFile());
    el["edit-paragraph"].addEventListener("click", () => this.selection.editAtCaret());
    el["download-manuscript"].addEventListener("click", () => this.downloadManuscript());
    // Leaving with a change still on its way to the file: send it, and ask to wait.
    window.addEventListener("beforeunload", (event) => {
      if (!this.saver.enabled || !this.saver.dirty) return;
      this.saver.save();
      event.preventDefault();
      event.returnValue = "";
    });
    this.showUndoState();
  }

  /** True if `target` is a box whose typing the browser can undo by itself. */
  static editsText(target) {
    if (!target || !target.tagName) return false;
    if (target.isContentEditable || target.tagName === "TEXTAREA") return true;
    return target.tagName === "INPUT" && ["text", "search"].includes(target.type);
  }

  bindToolbar() {
    const el = this.elements;
    el["open-manuscript"].addEventListener("click", () => el["manuscript-file"].click());
    el["manuscript-file"].addEventListener("change", () => {
      const [file] = el["manuscript-file"].files;
      if (file) this.openManuscript(file);
      el["manuscript-file"].value = "";
    });
    el["save-settings"].addEventListener("click", () => this.saveSettings());
    el["load-settings"].addEventListener("click", () => el["settings-file"].click());
    el["settings-file"].addEventListener("change", () => {
      const [file] = el["settings-file"].files;
      if (file) this.loadSettings(file);
      el["settings-file"].value = "";
    });
    el["reset-settings"].addEventListener("click", () => {
      if (window.confirm("Put every setting back to its default? Local changes made to selections are removed too.")) this.store.reset();
    });
    for (const button of document.querySelectorAll("[data-export]")) {
      button.addEventListener("click", () => this.exportFile(button.dataset.export, button));
    }

    el["settings-filter"].addEventListener("input", () => this.panel.setFilter(el["settings-filter"].value));
    el["length-unit"].value = this.view.get("unit", "pt");
    el["length-unit"].addEventListener("change", () => {
      this.view.set("unit", el["length-unit"].value);
      this.panel.setUnit(el["length-unit"].value);
    });
    el["show-advanced"].checked = this.view.get("advanced", false);
    this.panel.setAdvanced(el["show-advanced"].checked);
    el["show-advanced"].addEventListener("change", () => {
      this.view.set("advanced", el["show-advanced"].checked);
      this.panel.setAdvanced(el["show-advanced"].checked);
    });
  }

  bindManuscript() {
    const el = this.elements;
    el.manuscript.addEventListener("input", () => {
      this.manuscript.markdown = el.manuscript.value;
      this.documentChanged({ key: "typing", typing: true });
    });
    if (this.workspace) {
      el["manuscript-hint"].textContent = "Markdown. The preview follows as you type, and so does the file.";
    } else {
      el["revert-manuscript"].textContent = "Reload sample";
      el["revert-manuscript"].title = "Throw away edits and reload the sample";
    }
    el["revert-manuscript"].addEventListener("click", () => {
      const question = this.workspace
        ? `Read ${this.workspace.name} from disk again? What is shown now can be brought back with Undo.`
        : "Throw away the edits and reload the sample manuscript?";
      if (window.confirm(question)) this.revertManuscript();
    });
  }

  bindStage() {
    const el = this.elements;
    const showZoom = () => {
      const value = String(this.pdf.zoom);
      if (![...el.zoom.options].some((option) => option.value === value)) {
        el.zoom.append(h("option", { value, text: `${Math.round(this.pdf.zoom * 100)}%` }));
      }
      el.zoom.value = value;
      this.view.set("zoom", value);
    };
    showZoom();
    el.zoom.addEventListener("change", () => {
      this.pdf.setZoom(this.parseZoom(el.zoom.value));
      showZoom();
    });
    el["zoom-in"].addEventListener("click", () => {
      this.pdf.setZoom(this.pdf.stepZoom(1));
      showZoom();
    });
    el["zoom-out"].addEventListener("click", () => {
      this.pdf.setZoom(this.pdf.stepZoom(-1));
      showZoom();
    });
    el["view-mode"].value = this.pdf.mode;
    el["view-mode"].addEventListener("change", () => {
      this.view.set("mode", el["view-mode"].value);
      this.pdf.setMode(el["view-mode"].value);
    });
    el["problems-toggle"].addEventListener("click", () => {
      el.problems.hidden = !el.problems.hidden;
    });
  }

  /** "fit-width" / "fit-page" stay words; anything else becomes a factor. */
  parseZoom(value) {
    if (value === "fit-width" || value === "fit-page") return value;
    const factor = Number(value);
    return Number.isFinite(factor) && factor > 0 ? factor : "fit-page";
  }
}

reportErrors();
const app = new App();
window.aksharaMudra = app; // handy in the browser console
app.start().catch((error) => {
  const box = document.getElementById("js-errors");
  box.hidden = false;
  box.textContent += `The application could not start: ${error.message}\n`;
});

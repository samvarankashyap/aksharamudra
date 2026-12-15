/**
 * Saving the manuscript into its file.
 *
 * When the application was started on a file, every change is written to it
 * a moment later — there is no Save button to forget.  `DocumentSaver`
 *
 *   - waits for a short pause in the changes, then saves;
 *   - never runs two saves at once (a change during a save triggers another);
 *   - sends the file revision it started from, so the server can refuse to
 *     overwrite changes another program made to the file (a *conflict*);
 *   - reports what is going on: "saving", "saved", "unsaved", "conflict",
 *     "error", or "off" when there is no file to save to.
 */

import { ApiError } from "./api.js";
import { debounce } from "./dom.js";

/** Pause after the last change before saving, in milliseconds. */
const SAVE_DELAY = 700;

export class DocumentSaver {
  /**
   * @param {ApiClient} api
   * @param {Object|null} workspace   the file's state from the server, or null
   * @param {Object} hooks
   * @param {() => {markdown: string, settings: Object}} hooks.getState
   * @param {(status: string, detail: Object) => void} hooks.onStatus
   * @param {(state: Object) => void} hooks.onConflict   the file changed on disk
   * @param {(result: Object) => void} [hooks.onSaved]
   */
  constructor(api, workspace, { getState, onStatus, onConflict, onSaved = () => {} }) {
    this.api = api;
    this.name = workspace ? workspace.name : "";
    this.revision = workspace ? workspace.revision : null;
    /** False when there is no file, or the user opened another manuscript in the browser. */
    this.enabled = Boolean(workspace);
    this.getState = getState;
    this.onStatus = onStatus;
    this.onConflict = onConflict;
    this.onSaved = onSaved;
    this.saving = false;
    this.dirty = false;
    this.blocked = false;
    this.schedule = debounce(() => this.save(), SAVE_DELAY);
    this.report(this.enabled ? "saved" : "off");
  }

  /** The document changed: save it soon. */
  changed() {
    if (!this.enabled) return;
    this.dirty = true;
    if (!this.blocked) this.report("unsaved");
    this.schedule();
  }

  /** Stop saving to the file (the manuscript is no longer that file). */
  detach() {
    this.enabled = false;
    this.schedule.cancel();
    this.report("off");
  }

  /** The file was loaded or restored: this is its revision now. */
  adopt(revision) {
    this.revision = revision;
    this.dirty = false;
    this.blocked = false;
    this.schedule.cancel();
    this.report("saved");
  }

  /** After a conflict: write over whatever is in the file. */
  overwrite() {
    this.blocked = false;
    this.revision = null;
    this.dirty = true;
    return this.save();
  }

  /** Save now.  Resolves when the file holds the latest state (or saving is impossible). */
  async save() {
    if (!this.enabled || this.blocked) return;
    this.schedule.cancel();
    if (this.saving) {
      this.dirty = true; // the running save will go round again
      return;
    }
    this.saving = true;
    try {
      while (this.dirty && this.enabled && !this.blocked) {
        this.dirty = false;
        this.report("saving");
        const { markdown, settings } = this.getState();
        const result = await this.api.saveWorkspace(markdown, settings, this.revision);
        this.revision = result.revision;
        this.onSaved(result);
      }
      if (this.enabled && !this.blocked) this.report("saved");
    } catch (error) {
      this.dirty = true;
      if (error instanceof ApiError && error.status === 409) {
        this.blocked = true;
        this.report("conflict", { message: error.message });
        this.onConflict(error.data ? error.data.state : null);
      } else {
        this.report("error", { message: error.message });
      }
    } finally {
      this.saving = false;
    }
  }

  // ---------------------------------------------------------------- internal

  report(status, detail = {}) {
    this.status = status;
    this.onStatus(status, { name: this.name, ...detail });
  }
}

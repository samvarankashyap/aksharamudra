/**
 * Undo and redo.
 *
 * The "document" the user works on is the manuscript text plus the settings
 * (which include the local formatting).  `UndoHistory` keeps earlier states
 * of that pair, so anything — a changed margin, bold on three words, a
 * retyped paragraph, a restored version — can be taken back with one key.
 *
 *   history.record(state)        after every change
 *   history.undo() / .redo()     return the state to show, or null
 *
 * Changes that arrive in a burst (dragging a slider, typing) carry the same
 * `key` and are folded into one step, so one undo takes back the whole
 * gesture and not a single key stroke.
 *
 * The history lives in memory and ends with the browser tab; the version
 * history on disk (the History tab) is the lasting record.
 */

/** Longest pause inside one burst, in milliseconds. */
const BURST_PAUSE = 1200;
/** Most steps kept. */
const MAX_STEPS = 300;
/** Most text kept in all steps together, in characters (states are stored whole). */
const MAX_CHARACTERS = 40_000_000;

export class UndoHistory {
  /**
   * @param {() => void} [onChange]  called whenever undo/redo availability may have changed
   * @param {() => number} [clock]   current time in milliseconds
   */
  constructor(onChange = () => {}, clock = () => Date.now()) {
    this.onChange = onChange;
    this.clock = clock;
    /** The states, oldest first, as JSON text; `index` is the one on screen. */
    this.steps = [];
    this.index = -1;
    this.burstKey = null;
    this.burstTime = 0;
  }

  /** True if there is an earlier state to go back to. */
  get canUndo() {
    return this.index > 0;
  }

  /** True if an undone state can be brought back. */
  get canRedo() {
    return this.index < this.steps.length - 1;
  }

  /** Forget everything and start from `state`. */
  reset(state) {
    this.steps = [JSON.stringify(state)];
    this.index = 0;
    this.burstKey = null;
    this.onChange();
  }

  /**
   * Remember a new state.
   *
   * @param {Object} state      `{markdown, settings}`
   * @param {string|null} [key] changes with the same key in quick succession form one step
   */
  record(state, key = null) {
    const text = JSON.stringify(state);
    if (this.index >= 0 && this.steps[this.index] === text) return;
    const now = this.clock();
    const sameBurst = key !== null && key === this.burstKey && now - this.burstTime < BURST_PAUSE && this.index > 0;
    // A new change makes the undone states unreachable, as in any editor.
    this.steps.length = this.index + 1;
    if (sameBurst) {
      this.steps[this.index] = text;
    } else {
      this.steps.push(text);
      this.index += 1;
    }
    this.burstKey = key;
    this.burstTime = now;
    this.trim();
    this.onChange();
  }

  /** Step back; returns the state to show, or null at the beginning. */
  undo() {
    if (!this.canUndo) return null;
    this.index -= 1;
    return this.moved();
  }

  /** Step forward again; returns the state to show, or null at the end. */
  redo() {
    if (!this.canRedo) return null;
    this.index += 1;
    return this.moved();
  }

  // ---------------------------------------------------------------- internal

  /** After undo/redo: the next change starts a new step. */
  moved() {
    this.burstKey = null;
    this.onChange();
    return JSON.parse(this.steps[this.index]);
  }

  /** Drop the oldest steps beyond the limits. */
  trim() {
    let size = this.steps.reduce((sum, step) => sum + step.length, 0);
    while (this.steps.length > 2 && (this.steps.length > MAX_STEPS || size > MAX_CHARACTERS)) {
      size -= this.steps.shift().length;
      this.index -= 1;
    }
  }
}

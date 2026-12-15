/**
 * The settings the user is editing, plus persistence in the browser.
 *
 * Settings are a two-level object, `{group: {field: value}}`, exactly as
 * the server's `Settings.to_dict()` produces them.  The store is the single
 * place that changes them; the form and the preview both listen to it.
 *
 * The browser remembers only the settings that differ from the defaults.
 * Remembering all of them would freeze every setting at the value it had
 * that day, and a better default in a later release would never arrive.
 * (The server keeps a manuscript's settings in the same way; see
 * `aksharamudra/settings_record.py`.)
 */

const SETTINGS_KEY = "aksharamudra.settings.v2";
/** Where earlier releases kept the settings, all of them. */
const OLD_SETTINGS_KEY = "aksharamudra.settings.v1";
const MANUSCRIPT_KEY = "aksharamudra.manuscript.v1";
const VIEW_KEY = "aksharamudra.view.v1";
/** Key of the per-selection formatting inside the settings object. */
const LOCAL_KEY = "local_changes";

/** Read a JSON value from localStorage; `fallback` if absent, unreadable or blocked. */
function load(key, fallback) {
  try {
    const raw = localStorage.getItem(key);
    return raw === null ? fallback : JSON.parse(raw);
  } catch {
    return fallback;
  }
}

/** Write a JSON value to localStorage, ignoring quota and privacy-mode errors. */
function save(key, value) {
  try {
    if (value === null) localStorage.removeItem(key);
    else localStorage.setItem(key, JSON.stringify(value));
  } catch {
    /* persistence is a convenience, not a requirement */
  }
}

/** Deep copy of a JSON-like value. */
function copy(value) {
  return JSON.parse(JSON.stringify(value));
}

/** Holds the current settings and tells listeners when they change. */
export class SettingsStore {
  /**
   * @param {Object} defaults  the server's default settings
   * @param {Object} [retired] former defaults, `{group: {field: [values]}}`
   */
  constructor(defaults, retired = {}) {
    this.defaults = copy(defaults);
    this.values = copy(defaults);
    this._listeners = new Set();
    this.merge(SettingsStore.remembered(retired), { silent: true });
  }

  /**
   * The settings this browser remembers.  Those kept by an earlier release
   * were complete; a value in them that equals a former default was never
   * chosen by the user, so it is left out and today's default applies.
   */
  static remembered(retired) {
    const kept = load(SETTINGS_KEY, null);
    if (kept !== null) return kept;
    const old = load(OLD_SETTINGS_KEY, null);
    if (!old || typeof old !== "object") return {};
    for (const [group, fields] of Object.entries(retired || {})) {
      if (!old[group] || typeof old[group] !== "object") continue;
      for (const [key, values] of Object.entries(fields)) {
        if (values.includes(old[group][key])) delete old[group][key];
      }
    }
    save(OLD_SETTINGS_KEY, null);
    return old;
  }

  /** Call `listener(change)` after every change; returns a function that unsubscribes. */
  subscribe(listener) {
    this._listeners.add(listener);
    return () => this._listeners.delete(listener);
  }

  /** Current value of one setting. */
  get(group, key) {
    return this.values[group] ? this.values[group][key] : undefined;
  }

  /** Default value of one setting. */
  defaultOf(group, key) {
    return this.defaults[group] ? this.defaults[group][key] : undefined;
  }

  /** True if the setting differs from its default. */
  isChanged(group, key) {
    return this.get(group, key) !== this.defaultOf(group, key);
  }

  /** Change one setting. */
  set(group, key, value) {
    if (!this.values[group] || this.values[group][key] === value) return;
    this.values[group][key] = value;
    this._changed({ group, key });
  }

  /** Put one setting, one group or everything back to the defaults. */
  reset(group = null, key = null) {
    if (group === null) this.values = copy(this.defaults);
    else if (key === null) this.values[group] = copy(this.defaults[group]);
    else this.values[group][key] = this.defaults[group][key];
    this._changed({ group, key, bulk: key === null });
  }

  /**
   * Overlay `data` on the current values.  Unknown groups and fields are
   * dropped; the server validates the values themselves.
   */
  merge(data, { silent = false } = {}) {
    if (!data || typeof data !== "object") return;
    if (Array.isArray(data[LOCAL_KEY])) this.values[LOCAL_KEY] = copy(data[LOCAL_KEY]);
    for (const [group, fields] of Object.entries(this.values)) {
      if (group === LOCAL_KEY) continue;
      const incoming = data[group];
      if (!incoming || typeof incoming !== "object") continue;
      for (const key of Object.keys(fields)) {
        if (key in incoming && typeof incoming[key] === typeof fields[key]) fields[key] = incoming[key];
      }
    }
    if (!silent) this._changed({ group: null, key: null, bulk: true });
  }

  /** Replace everything: defaults first, then `data` on top. */
  replace(data) {
    this.values = copy(this.defaults);
    this.merge(data);
  }

  /** The local (per-selection) changes: a list kept beside the settings groups. */
  get localChanges() {
    return this.values[LOCAL_KEY] || [];
  }

  /** Replace the list of local changes. */
  setLocalChanges(changes) {
    this.values[LOCAL_KEY] = copy(changes);
    this._changed({ group: LOCAL_KEY, key: null, bulk: true });
  }

  /** A copy of the settings, ready to send to the server. */
  snapshot() {
    return copy(this.values);
  }

  /** Only the settings that differ from the defaults, and the local changes. */
  changes() {
    const changed = {};
    for (const [group, fields] of Object.entries(this.values)) {
      if (group === LOCAL_KEY) {
        if (fields.length) changed[group] = copy(fields);
        continue;
      }
      const defaults = this.defaults[group] || {};
      for (const [key, value] of Object.entries(fields)) {
        if (JSON.stringify(value) === JSON.stringify(defaults[key])) continue;
        changed[group] = changed[group] || {};
        changed[group][key] = value;
      }
    }
    return changed;
  }

  _changed(change) {
    save(SETTINGS_KEY, this.changes());
    for (const listener of this._listeners) listener(change);
  }
}

/** Remembers an edited manuscript between visits. */
export class ManuscriptMemory {
  /** The stored `{name, markdown}`, or null if the user never edited one. */
  static load() {
    const stored = load(MANUSCRIPT_KEY, null);
    return stored && typeof stored.markdown === "string" ? stored : null;
  }

  /** Store an edited manuscript. */
  static save(name, markdown) {
    save(MANUSCRIPT_KEY, { name, markdown });
  }

  /** Forget the stored manuscript (the sample is used again). */
  static clear() {
    save(MANUSCRIPT_KEY, null);
  }
}

/** Remembers interface preferences: zoom, page arrangement, units, open groups. */
export class ViewMemory {
  constructor() {
    this.values = load(VIEW_KEY, {}) || {};
  }

  /** Stored preference, or `fallback`. */
  get(key, fallback) {
    return key in this.values ? this.values[key] : fallback;
  }

  /** Store a preference. */
  set(key, value) {
    this.values[key] = value;
    save(VIEW_KEY, this.values);
  }
}

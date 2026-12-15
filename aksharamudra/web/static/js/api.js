/**
 * Client for the server API (see aksharamudra/web/api.py for the routes).
 */

/** An error answer from the server, or a failed connection. */
export class ApiError extends Error {
  /**
   * @param {string} message  text for the user
   * @param {number} status   HTTP status (0 when the server was not reached)
   * @param {Object} [data]   the whole JSON answer, if there was one
   */
  constructor(message, status = 0, data = null) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.data = data;
  }
}

/** Talks to the typesetting server. */
export class ApiClient {
  /** @param {string} [root] URL prefix of the API, without trailing slash */
  constructor(root = "") {
    this.root = root;
  }

  /** Schema, defaults, presets, fonts and the sample manuscript. */
  async bootstrap() {
    const response = await this._fetch("/api/bootstrap");
    return response.json();
  }

  /**
   * Typeset a manuscript.
   *
   * @param {string} markdown
   * @param {Object} settings
   * @param {AbortSignal} [signal]  lets a newer request cancel this one
   * @returns {Promise<{pdf: ArrayBuffer, info: Object}>}
   */
  async preview(markdown, settings, signal) {
    const response = await this._post("/api/preview", { markdown, settings }, signal);
    let info = {};
    try {
      info = JSON.parse(response.headers.get("X-Typeset-Info") || "{}");
    } catch {
      info = {};
    }
    return { pdf: await response.arrayBuffer(), info };
  }

  /**
   * Fetch an export.
   *
   * @param {"pdf"|"idml"|"package"} kind
   * @returns {Promise<{blob: Blob, filename: string}>}
   */
  async exportFile(kind, markdown, settings) {
    const response = await this._post(`/api/export/${encodeURIComponent(kind)}`, { markdown, settings });
    const filename = ApiClient.filenameOf(response) || `book.${kind === "package" ? "zip" : kind}`;
    return { blob: await response.blob(), filename };
  }

  /** Settings switched to another page-size preset. */
  async applyPreset(settings, preset, { margins = true, typeSize = false } = {}) {
    const response = await this._post("/api/settings/preset", { settings, preset, margins, type_size: typeSize });
    return response.json();
  }

  /** Akshara segmentation of `text`. */
  async aksharas(text, finalVirama = "separate", signal) {
    const response = await this._post("/api/aksharas", { text, final_virama: finalVirama }, signal);
    return response.json();
  }

  /**
   * Where the text lies on one page of a previewed job (for selecting it).
   * Resolves to null if the server no longer has that preview.
   */
  async pageMap(job, page) {
    try {
      const response = await this._fetch(`/api/jobs/${encodeURIComponent(job)}/pages/${page}`);
      return await response.json();
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) return null;
      throw error;
    }
  }

  /** The formatting of a selection: `{paragraph: {values, local}, text: {values, local}, …}`. */
  async describeSelection(markdown, settings, ranges, signal) {
    const response = await this._post("/api/selection/describe", { markdown, settings, ranges }, signal);
    return response.json();
  }

  /**
   * Set (or, with null, clear) formatting for a selection only.
   *
   * @param {"text"|"paragraph"} scope
   * @param {Object[]} ranges  `[{block, start, end}]`
   * @param {Object} values    property → value or null
   * @returns {Promise<{settings: Object, problems: string[]}>}
   */
  async formatSelection(markdown, settings, scope, ranges, values) {
    const response = await this._post("/api/selection/format", { markdown, settings, scope, ranges, values });
    return response.json();
  }

  /** The local changes of `settings`, each with an excerpt of the text it applies to. */
  async localChanges(markdown, settings) {
    const response = await this._post("/api/local-changes", { markdown, settings });
    return response.json();
  }

  // --------------------------------------------------------------- paragraphs

  /** The Markdown of one paragraph: `{text, editable, reason, first_line, last_line}`. */
  async paragraphSource(markdown, settings, block) {
    const response = await this._post("/api/paragraph/source", { markdown, settings, block });
    return response.json();
  }

  /** Rewrite one paragraph; resolves to `{markdown, settings, block, changed}`. */
  async replaceParagraph(markdown, settings, block, text) {
    const response = await this._post("/api/paragraph/replace", { markdown, settings, block, text });
    return response.json();
  }

  // ------------------------------------------------------ the file and history

  /** The manuscript file as it is on disk: `{name, markdown, revision, settings, …}`. */
  async workspace() {
    const response = await this._fetch("/api/workspace");
    return response.json();
  }

  /**
   * Save the manuscript into its file.  `base` is the revision the editor
   * started from; a 409 answer (ApiError with `data.state`) means another
   * program changed the file meanwhile.
   */
  async saveWorkspace(markdown, settings, base) {
    const response = await this._send("PUT", "/api/workspace", { markdown, settings, base });
    return response.json();
  }

  /** The saved versions, newest first. */
  async versions() {
    const response = await this._fetch("/api/versions");
    return (await response.json()).versions;
  }

  /** Save the present state as a version to keep. */
  async saveVersion(markdown, settings, note, base) {
    const response = await this._post("/api/versions", { markdown, settings, note, base });
    return response.json();
  }

  /** Change the note of a version. */
  async setVersionNote(id, note) {
    const response = await this._send("PATCH", `/api/versions/${id}`, { note });
    return response.json();
  }

  /** How version `id` differs from `markdown`: `{added, removed, hunks}`. */
  async diffVersion(id, markdown) {
    const response = await this._post(`/api/versions/${id}/diff`, { markdown });
    return response.json();
  }

  /** Bring version `id` back; resolves to the file's new state. */
  async restoreVersion(id, markdown, settings) {
    const response = await this._post(`/api/versions/${id}/restore`, { markdown, settings });
    return response.json();
  }

  /** Read the file name from a Content-Disposition header (RFC 5987 form first). */
  static filenameOf(response) {
    const header = response.headers.get("Content-Disposition") || "";
    const extended = /filename\*\s*=\s*UTF-8''([^;]+)/i.exec(header);
    if (extended) {
      try {
        return decodeURIComponent(extended[1]);
      } catch {
        /* fall through to the plain form */
      }
    }
    const plain = /filename\s*=\s*"?([^";]+)"?/i.exec(header);
    return plain ? plain[1] : "";
  }

  // ---------------------------------------------------------------- internal

  _post(path, body, signal) {
    return this._send("POST", path, body, signal);
  }

  _send(method, path, body, signal) {
    return this._fetch(path, {
      method,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      signal,
    });
  }

  async _fetch(path, options = {}) {
    let response;
    try {
      response = await fetch(this.root + path, options);
    } catch (error) {
      if (error.name === "AbortError") throw error;
      throw new ApiError("The typesetting server cannot be reached. Is it still running?", 0);
    }
    if (!response.ok) {
      let message = `The server answered ${response.status}.`;
      let data = null;
      try {
        data = await response.json();
        if (data && data.error) message = data.error;
      } catch {
        /* keep the generic message */
      }
      throw new ApiError(message, response.status, data);
    }
    return response;
  }
}

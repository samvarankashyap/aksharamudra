/**
 * Small DOM helpers shared by the user-interface modules.
 *
 * All text reaches the page through `textContent`, never through
 * `innerHTML`, so manuscript text and file names cannot inject markup.
 */

/**
 * Create an element.
 *
 * @param {string} tag            element name, e.g. "div"
 * @param {Object} [props]        `class`, `text`, `dataset`, `on<event>` handlers;
 *                                anything else is set as an attribute (false/null/undefined are skipped)
 * @param {...(Node|string)} children
 * @returns {HTMLElement}
 */
export function h(tag, props = {}, ...children) {
  const element = document.createElement(tag);
  for (const [key, value] of Object.entries(props || {})) {
    if (value === null || value === undefined || value === false) continue;
    if (key === "class") element.className = value;
    else if (key === "text") element.textContent = value;
    else if (key === "dataset") Object.assign(element.dataset, value);
    else if (key.startsWith("on") && typeof value === "function") element.addEventListener(key.slice(2), value);
    else element.setAttribute(key, value === true ? "" : String(value));
  }
  for (const child of children.flat()) {
    if (child === null || child === undefined || child === false) continue;
    element.append(child);
  }
  return element;
}

/** Remove every child of `element`. */
export function clear(element) {
  while (element.firstChild) element.removeChild(element.firstChild);
}

/**
 * Return a function that calls `fn` once, `delay` ms after its last call.
 * The returned function has `cancel()` and `flush()`.
 */
export function debounce(fn, delay) {
  let timer = null;
  let pending = null;
  const debounced = (...args) => {
    pending = args;
    clearTimeout(timer);
    timer = setTimeout(() => {
      timer = null;
      const call = pending;
      pending = null;
      fn(...call);
    }, delay);
  };
  debounced.cancel = () => { clearTimeout(timer); timer = null; pending = null; };
  debounced.flush = () => {
    if (timer === null) return;
    clearTimeout(timer);
    timer = null;
    const call = pending;
    pending = null;
    fn(...call);
  };
  return debounced;
}

/** Offer `blob` to the user as a download named `filename`. */
export function downloadBlob(blob, filename) {
  const url = URL.createObjectURL(blob);
  const link = h("a", { href: url, download: filename, hidden: true });
  document.body.append(link);
  link.click();
  link.remove();
  // Give the browser time to start the download before the URL goes away.
  setTimeout(() => URL.revokeObjectURL(url), 30000);
}

/** Format a number with at most `digits` decimals and no trailing zeros. */
export function trimNumber(value, digits = 2) {
  return String(Number(Number(value).toFixed(digits)));
}

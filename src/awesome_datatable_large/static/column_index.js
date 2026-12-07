/*
 * The column index of the large table (awesome_datatable_large): a list of
 * every column's name and type, narrowed by a search, whose item scrolls the
 * table to that column on a single click while the index is "jumpable".
 *
 *   import { mountLargeTable } from "<STATIC_DIR's URL>/large_table.js";
 *   import { mountColumnIndex } from "<STATIC_DIR's URL>/column_index.js";
 *   const table = mountLargeTable(tableElement, { infoUrl, readUrl, cancelUrl });
 *   const index = mountColumnIndex(indexElement, table, { jumpable: true });
 *   index.setJumpable(false);
 *   index.setShown([1, 3, 5]); // only these columns; null for all
 *
 * It does not import large_table.js: it uses only the handle it is given
 * (`ready` for the columns, `scrollToColumn` for the jump), so an
 * application with a column list of its own need not load it.
 *
 * How the click of ddviz's column list (ribuka/ddviz#509) maps here
 * (docs/spec.md, "列の索引（2-4）"):
 *
 * - The only way in is a left click (single click) on an item; no context
 *   menu entry, no double click, no keys. Dragging and right clicks fire no
 *   `click`, so they do not jump.
 * - ddviz jumps only while its table fills the drawing area. That is the
 *   application's state, so the index has `setJumpable(on)` instead, and
 *   the application decides when it is on (default: on). While off, a click
 *   does nothing and nothing is sent to the server.
 * - While on, the list has `dt-large-index-jumpable` (a pointer cursor on
 *   the items) and each item's `title` ends with a line saying a click
 *   scrolls the table.
 * - The jump puts the column just right of the row numbers, leaves the
 *   vertical scroll, and highlights the header for 1.5 seconds
 *   (`scrollToColumn(position, { highlight: true })`). A later click wins:
 *   it moves the highlight and starts its time again.
 * - ddviz asks its server where a column is, since its list and its table
 *   are not in the same order, and drops a stale answer. Here the index is
 *   in the input's order and a column's position is its index in
 *   `TableInfo.columns`, so the jump is synchronous and asks nothing.
 *
 * What an application adds around it (docs/spec.md, "列の索引（2-4）"):
 *
 * - `setShown(positions)` narrows the list to a set of columns the
 *   application chose (such as the columns it added), together with the
 *   search; `options.describe(column, position)` adds a line to an item's
 *   `title` (such as an added column's expression).
 * - Each item and each header cell of the table has `data-column`, the
 *   column's position, which the application reads from the element of an
 *   event (a `contextmenu` for its own menu). The index makes no menu and
 *   leaves the default of `contextmenu` alone.
 */

const LOG_PREFIX = "awesome-datatable-large:";
// The last line of an item's title while the index is jumpable.
const JUMP_HINT = "Click to scroll the table to this column";

/**
 * Create an element with its classes and attributes.
 *
 * @param {string} tag Tag name.
 * @param {string} className Classes, separated by spaces.
 * @param {Record<string, string>} [attributes] Attributes to set.
 * @returns {HTMLElement} The element.
 */
function element(tag, className, attributes = {}) {
  const node = document.createElement(tag);
  node.className = className;
  for (const [name, value] of Object.entries(attributes)) {
    node.setAttribute(name, value);
  }
  return node;
}

// The characters Python's str.split() separates words at (those whose
// str.isspace() is true). JavaScript's \s differs: it lacks U+001C to U+001F
// and U+0085, and adds U+FEFF.
const PYTHON_WHITESPACE = /[\t\n\v\f\r\x1c-\x20\x85\xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]+/;

/**
 * Split a search into the lowercase words a column name must contain: the
 * rule of the htmx table's `search_terms` (words separated by Python's
 * whitespace, in lowercase, without repeats).
 *
 * @param {string} text Search typed into the box.
 * @returns {string[]} The words; empty for a blank search.
 */
function searchTerms(text) {
  return [...new Set(text.toLowerCase().split(PYTHON_WHITESPACE).filter((word) => word !== ""))];
}

/**
 * Show the column index of a large table in an element.
 *
 * @param {HTMLElement} root Empty element placed by the application; the
 *   index fills it, and it gets the classes `dt-root` and
 *   `dt-large-column-index`.
 * @param {{ready: Promise<object>, scrollToColumn: Function}} table Handle
 *   returned by `mountLargeTable`.
 * @param {{
 *   jumpable?: boolean,
 *   describe?: (column: {name: string, type: string}, position: number) => (string | null),
 * }} [options] `jumpable`: whether a click on an item scrolls the table at
 *   first (default `true`). `describe`: returns the text added to an item's
 *   `title` on the line after its name and type, or null (or an empty
 *   string) for none; called each time an item is drawn.
 * @returns {{
 *   setJumpable: (on: boolean) => void,
 *   jumpable: () => boolean,
 *   setShown: (positions: Iterable<number> | null) => void,
 *   destroy: () => void,
 * }} Handle of the index: `setJumpable` turns the jump on or off,
 *   `jumpable` returns whether it is on, `setShown` keeps only the columns
 *   at the given positions (indices of `TableInfo.columns`, an array or a
 *   Set; null for every column) together with the search, and `destroy`
 *   stops listening and empties `root`.
 */
export function mountColumnIndex(root, table, options = {}) {
  if (table === null || typeof table !== "object" || typeof table.scrollToColumn !== "function") {
    throw new TypeError("mountColumnIndex: table must be the handle of mountLargeTable");
  }
  let canJump = Boolean(options?.jumpable ?? true);
  const describe = options?.describe ?? null;
  if (describe !== null && typeof describe !== "function") {
    throw new TypeError("mountColumnIndex: options.describe must be a function");
  }
  // Positions the application keeps with `setShown`; null for every column.
  let allowed = null;

  const addedClasses = ["dt-root", "dt-large-column-index"].filter((name) => !root.classList.contains(name));
  root.classList.add(...addedClasses);

  const search = element("input", "dt-large-index-search", {
    type: "search",
    "aria-label": "Search columns",
    placeholder: "Search columns",
    autocomplete: "off",
    spellcheck: "false",
  });
  const count = element("div", "dt-large-index-count");
  const status = element("div", "dt-large-index-status", { role: "status" });
  const probe = element("div", "dt-large-index-probe", { "aria-hidden": "true" });
  const list = element("div", "dt-large-index-list", { role: "list" });
  const spacer = element("div", "dt-large-index-spacer");
  list.append(spacer);
  root.replaceChildren(search, count, status, probe, list);

  /** @type {{element: HTMLElement, name: HTMLElement, type: HTMLElement}[]} */
  const items = [];
  // The columns of `TableInfo` and their names in lowercase, once received.
  let columns = null;
  let lowerNames = [];
  // Positions of the columns `setShown` and the search keep, in the input's order.
  let shown = [];
  let itemHeight = 1;
  let needsMeasure = true;
  let frame = 0;
  let destroyed = false;

  /**
   * Return an item's title: its name and type, the application's description,
   * and the hint while jumpable, each on its own line.
   */
  function title(column, position) {
    const lines = [`${column.name} (${column.type})`];
    const description = describe === null ? null : describe(column, position);
    if (description !== null && description !== undefined && description !== "") {
      lines.push(String(description));
    }
    if (canJump) {
      lines.push(JUMP_HINT);
    }
    return lines.join("\n");
  }

  /** Read the height of an item from `--dt-large-row-height`. */
  function measure() {
    needsMeasure = false;
    itemHeight = Math.max(1, probe.getBoundingClientRect().height);
  }

  /** Draw the items in view of the list, reusing the elements drawn before. */
  function render() {
    if (columns === null || destroyed) {
      return;
    }
    if (needsMeasure) {
      measure();
    }
    spacer.style.height = `${shown.length * itemHeight}px`;
    const first = Math.min(Math.floor(list.scrollTop / itemHeight), shown.length);
    const end = Math.min(shown.length, first + Math.ceil(list.clientHeight / itemHeight) + 1);
    while (items.length < end - first) {
      const item = element("div", "dt-large-index-item", { role: "listitem" });
      const name = element("span", "dt-large-index-name");
      const type = element("span", "dt-large-index-type");
      item.append(name, " ", type);
      spacer.append(item);
      items.push({ element: item, name, type });
    }
    while (items.length > end - first) {
      items.pop().element.remove();
    }
    items.forEach((item, k) => {
      const position = shown[first + k];
      const column = columns[position];
      item.element.style.transform = `translateY(${(first + k) * itemHeight}px)`;
      item.element.dataset.column = String(position);
      item.element.title = title(column, position);
      item.name.textContent = column.name;
      item.type.textContent = column.type;
    });
  }

  /**
   * Keep the columns that `setShown` allows and whose names hold every word
   * of the search, and draw.
   */
  function filter() {
    if (columns === null) {
      return;
    }
    const terms = searchTerms(search.value);
    shown = [];
    lowerNames.forEach((name, position) => {
      if ((allowed === null || allowed.has(position)) && terms.every((term) => name.includes(term))) {
        shown.push(position);
      }
    });
    count.textContent = `${shown.length} of ${columns.length} columns`;
    list.scrollTop = 0;
    render();
  }

  /** Scroll the table to the column of a clicked item, while jumpable. */
  function onClick(event) {
    if (event.button !== 0 || !canJump || destroyed) {
      return;
    }
    const item = event.target instanceof Element ? event.target.closest(".dt-large-index-item") : null;
    if (item === null || !list.contains(item)) {
      return;
    }
    table.scrollToColumn(Number(item.dataset.column), { highlight: true });
  }

  /** Measure again in the next frame when the root's size changes. */
  const observer = new ResizeObserver(() => {
    needsMeasure = true;
    if (frame === 0 && !destroyed) {
      frame = requestAnimationFrame(() => {
        frame = 0;
        render();
      });
    }
  });

  search.addEventListener("input", filter);
  list.addEventListener("scroll", render, { passive: true });
  list.addEventListener("click", onClick);
  list.classList.toggle("dt-large-index-jumpable", canJump);
  observer.observe(root);

  Promise.resolve(table.ready)
    .then((data) => {
      if (destroyed) {
        return;
      }
      if (data === null || typeof data !== "object" || !Array.isArray(data.columns)) {
        throw new Error("the table information has no columns");
      }
      columns = data.columns;
      lowerNames = columns.map((column) => String(column.name).toLowerCase());
      filter();
    })
    .catch((error) => {
      if (destroyed || error?.name === "AbortError") {
        return;
      }
      console.error(LOG_PREFIX, "failed to load the columns", error);
      status.textContent = "Failed to load the columns.";
    });

  return {
    setJumpable(on) {
      canJump = Boolean(on);
      list.classList.toggle("dt-large-index-jumpable", canJump);
      for (const item of items) {
        const position = Number(item.element.dataset.column);
        item.element.title = title(columns[position], position);
      }
    },
    jumpable() {
      return canJump;
    },
    setShown(positions) {
      if (positions === null || positions === undefined) {
        allowed = null;
      } else if (typeof positions[Symbol.iterator] === "function" && typeof positions !== "string") {
        allowed = new Set(Array.from(positions, Number));
      } else {
        throw new TypeError("setShown: positions must be an array or a Set of positions, or null");
      }
      if (!destroyed) {
        filter();
      }
    },
    destroy() {
      if (destroyed) {
        return;
      }
      destroyed = true;
      if (frame !== 0) {
        cancelAnimationFrame(frame);
        frame = 0;
      }
      observer.disconnect();
      search.removeEventListener("input", filter);
      list.removeEventListener("scroll", render);
      list.removeEventListener("click", onClick);
      items.length = 0;
      root.replaceChildren();
      root.classList.remove(...addedClasses);
    },
  };
}

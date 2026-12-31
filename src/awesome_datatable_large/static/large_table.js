/*
 * The screen of the large table (awesome_datatable_large): a table of tens
 * of millions of rows and tens of thousands of columns, scrolled both ways,
 * that draws only the cells in view and reads them from the server as JSON.
 * It uses neither htmx nor any other library, and loads nothing but the
 * four URLs the application gives.
 *
 *   import { mountLargeTable } from "<STATIC_DIR's URL>/large_table.js";
 *   const table = mountLargeTable(element, { infoUrl, readUrl, statsUrl, cancelUrl, onError });
 *
 * The JSON it reads and writes (docs/spec.md, "読み出しの API"):
 *
 *   GET  infoUrl   -> {"total_rows": 100000000, "total_columns": 60,
 *                      "columns": [{"name": "f00", "type": "f64"}, ...]}
 *   POST readUrl   {"seq": 12, "rows": [1000, 3100], "columns": [20, 170]}
 *                  -> {"seq": 12, "total_rows": ..., "total_columns": ...,
 *                      "rows": [1000, 3100], "columns": [{"name", "type"}, ...],
 *                      "cells": [["0.12", null, ...], ...],   (by column)
 *                      "row_numbers": [1000, 1001, ...]}
 *                  or {"seq": 12, "cancelled": true}
 *   POST statsUrl  {"seq": 13, "column": 20}
 *                  -> {"seq": 13, "column": {"name", "type"}, "rows": 100000000,
 *                      "nulls": 0, "histogram": {"kind", "minimum", "maximum",
 *                      "bins": [{"lower", "upper", "count", "in_filter"}, ...]} | null,
 *                      "values": [{"value", "count", "in_filter"}, ...] | null,
 *                      "others": 0}
 *                  or {"seq": 13, "cancelled": true}
 *   POST cancelUrl {"seq": 12}  -> (not read)
 *
 * Rows and columns are half-open ranges [start, stop) of positions counted
 * from 0 in the input's order. The page asks for the range in view widened
 * by READ_AHEAD_ROWS rows above and below and READ_AHEAD_COLUMNS columns on
 * each side, keeps only the last range received, drops a response whose
 * seq is not the latest, and, before sending a new read while one is on its
 * way, aborts that fetch and posts its seq to cancelUrl.
 *
 * `scrollToColumn(position, { highlight: true })` (used by the column index,
 * column_index.js) also marks the column's header with `dt-large-jump` for
 * JUMP_HIGHLIGHT_MS; a later highlight moves it and starts the time again.
 *
 * Each column header has a button that opens the column's menu, a popover
 * (one open at a time) showing the column's summary over every row: rows,
 * missing values, and a histogram or the most frequent values. The page
 * asks statsUrl for a column's summary the first time its menu opens with
 * the filters in use and keeps it for the table's life (one per column and
 * filters); closing the menu before the summary arrives aborts the fetch
 * and posts its seq to cancelUrl. Reads and summaries take their seq from
 * one sequence, so a cancel names one request.
 *
 * The menu of a column that can be filtered (its "filter" in the table
 * information is not null) also sorts the table by the column and filters
 * it: the sort buttons apply at once, the filter is a draft (kept when the
 * menu closes) until Apply, and Clear filter removes the column's filter. The
 * state goes with each read and summary as "view" (docs/spec.md, "並べ替え
 * とフィルタ（2-6）"):
 *
 *   {"sort": {"column": "f00", "descending": true} | null,
 *    "filters": {"text": {"s00": "v1"}, "equals": {"b00": ["true"]},
 *                "ranges": {"f01": ["0.5", null]}, "nulls": {"i00": "is_null"},
 *                "expression": "(a > 1) | (b == \"x\")"}}
 *
 * and the read's answer adds "row_numbers", the input position of each row,
 * which the row number column shows. A change of the state reads again from
 * the top; when its first answer takes over SLOW_VIEW_MS, the status line
 * shows "Sorting…" or "Filtering…" and a Cancel button, which aborts the
 * read, posts its cancel, and puts the state back. A 400 answer (a state
 * the server rejects) puts the state back too.
 *
 * The expression filter ("expression") is set only by the application,
 * with `setExpressionFilter(text)` of the handle (the table has no field to
 * type it in); `expressionFilter()` returns the one in use. It filters with
 * the column filters (AND) and does not change the column summaries. When
 * the server rejects (400) the state that a `setExpressionFilter` call
 * made, the table goes back to the state before it without any expression,
 * and passes the "error" of the 400 answer to `options.onError` (without
 * it, the status line tells as for any rejected state).
 */

// Largest height or width of the spacer, in pixels. A table larger than
// this on an axis maps the scroll position to rows (columns) by ratio,
// because browsers cap the size of an element (at 17 to 33 million pixels).
const MAX_SCROLL_PX = 8_000_000;
// Rows read above and below, and columns read left and right, of the view
// (R3 in docs/spec.md).
const READ_AHEAD_ROWS = 1000;
const READ_AHEAD_COLUMNS = 50;
// No read-ahead (R0) while the table is sorted, for the first read of a new
// state, and while a filter keeps a smaller share of the rows than
// FILTER_READ_AHEAD_MIN_FRACTION, when the rows are read by their row numbers
// (docs/spec.md, "並べ替えた順の読み出し（2-6）").
const VIEW_READ_AHEAD_ROWS = 0;
const VIEW_READ_AHEAD_COLUMNS = 0;
// Share of the table's rows (the state's rows / the table's rows) from which
// a filter with no sort reads ahead as much as the table with no state (R3),
// after the first answer of the state (docs/spec.md, "フィルタだけの先読み").
const FILTER_READ_AHEAD_MIN_FRACTION = 0.01;
// How long the first answer after a change of the sort or filters may take
// before the status line shows that it is on its way, with a Cancel button.
const SLOW_VIEW_MS = 300;
// How long scrollToColumn(position, { highlight: true }) marks the header.
const JUMP_HIGHLIGHT_MS = 1500;
// Most frequent values drawn as bars in a column menu (TOP_VALUES of the
// htmx table); the rest are summed as "others".
const TOP_VALUES = 5;
// Height of the histogram's drawing units; the CSS sets its size.
const HISTOGRAM_HEIGHT = 32;
// Gap between a column menu and its button, and its margin to the window.
const MENU_GAP_PX = 4;
const MENU_MARGIN_PX = 8;
// A down chevron: the icon of the button that opens a column menu.
const MENU_ICON =
  '<svg viewBox="0 0 16 16" width="12" height="12" aria-hidden="true" focusable="false">' +
  '<path d="M4 6l4 4 4-4" fill="none" stroke="currentColor" stroke-width="1.8" ' +
  'stroke-linecap="round" stroke-linejoin="round"/></svg>';
// Up and down triangles: the mark of the column the table is sorted by.
const SORT_ICONS = {
  ascending:
    '<svg viewBox="0 0 16 16" width="10" height="10" aria-hidden="true" focusable="false">' +
    '<path d="M8 3l5 8H3z" fill="currentColor"/></svg>',
  descending:
    '<svg viewBox="0 0 16 16" width="10" height="10" aria-hidden="true" focusable="false">' +
    '<path d="M8 13l5-8H3z" fill="currentColor"/></svg>',
};
// Choices of a column's null filter: [value, label].
const NULL_CHOICES = [
  ["", "Any"],
  ["is_null", "Only null"],
  ["is_not_null", "No null"],
];
// The filters of each kind of column (the "filter" of the table information).
const FILTER_USES = {
  text: ["text", "choice"],
  equals: ["choice"],
  ranges: ["number", "datetime"],
};
const SVG_NS = "http://www.w3.org/2000/svg";
// The characters Python's str.split() separates words at, as in
// column_index.js: the words of a choice filter's search narrow its values
// as the server's search does.
const PYTHON_WHITESPACE = /[\t\n\v\f\r\x1c-\x20\x85\xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]+/;

const JSON_HEADERS = { "Content-Type": "application/json" };
const LOG_PREFIX = "awesome-datatable-large:";

// Tables mounted on the page, for the ids of their column menus.
let mounted = 0;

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

/**
 * Set an element's text only when it changes.
 *
 * @param {Node} node Element.
 * @param {string} text Its text.
 */
function setText(node, text) {
  if (node.textContent !== text) {
    node.textContent = text;
  }
}

/**
 * Set or remove an attribute only when it changes.
 *
 * @param {Element} node Element.
 * @param {string} name Attribute name.
 * @param {string | null} value Its value, or null to remove it.
 */
function setAttribute(node, name, value) {
  if (value === null) {
    node.removeAttribute(name);
  } else if (node.getAttribute(name) !== value) {
    node.setAttribute(name, value);
  }
}

/**
 * Return a number kept within a range.
 *
 * @param {number} value Number.
 * @param {number} low Smallest value.
 * @param {number} high Largest value (wins over low).
 * @returns {number} The number within [low, high].
 */
function clamp(value, low, high) {
  return Math.min(Math.max(value, low), high);
}

/**
 * Grow or shrink a list of pooled elements to a count.
 *
 * @template T
 * @param {T[]} pool Pooled items, in the parent's order.
 * @param {number} count Items wanted.
 * @param {() => T} make Make and append a new item.
 * @param {(item: T) => void} remove Remove an item from the page.
 */
function fit(pool, count, make, remove) {
  while (pool.length < count) {
    pool.push(make());
  }
  while (pool.length > count) {
    remove(pool.pop());
  }
}

/**
 * One axis of the table (rows or columns): its items, their size in
 * pixels, and how a scroll position maps to the first item in view.
 */
class Axis {
  /**
   * @param {"scrollTop" | "scrollLeft"} property Scroll property of the axis.
   */
  constructor(property) {
    this.property = property;
    this.count = 0; // rows or columns of the table
    this.size = 1; // pixels of a row or a column
    this.lead = 0; // pixels before the first item: the header or the row numbers
    this.viewport = 0; // pixels of the scroll box's inside (clientHeight / clientWidth)
    // First item set by scrollTo / the wheel on a scaled axis, and the scroll
    // position it was set at: a pixel spans several items there.
    this.pinned = null;
  }

  /** @returns {number} Pixels of the whole table on the axis. */
  total() {
    return this.lead + this.count * this.size;
  }

  /** @returns {boolean} Whether the axis maps the scroll position by ratio. */
  scaled() {
    return this.total() > MAX_SCROLL_PX;
  }

  /** @returns {number} Pixels of the spacer on the axis. */
  spacer() {
    return Math.min(this.total(), MAX_SCROLL_PX);
  }

  /** @returns {number} Pixels showing items (the box less the header or row numbers). */
  dataLength() {
    return Math.max(0, this.viewport - this.lead);
  }

  /** @returns {number} Items fully in view, at least 1. */
  fullyVisible() {
    return Math.max(1, Math.floor(this.dataLength() / this.size));
  }

  /** @returns {number} Largest first item: the last item ends at the box's end. */
  maxFirst() {
    return Math.max(0, this.count - this.fullyVisible());
  }

  /**
   * Return the first item in view and how far it is scrolled past.
   *
   * @param {number} scroll Scroll position of the box on the axis.
   * @returns {{first: number, offset: number}} First item and the pixels of
   *   it hidden before the box's start (always 0 on a scaled axis).
   */
  locate(scroll) {
    if (!this.scaled()) {
      const first = clamp(Math.floor(scroll / this.size), 0, Math.max(0, this.count - 1));
      return { first, offset: scroll - first * this.size };
    }
    if (this.pinned !== null && this.pinned.scroll === scroll) {
      return { first: clamp(this.pinned.first, 0, this.maxFirst()), offset: 0 };
    }
    this.pinned = null;
    const range = this.spacer() - this.viewport;
    const first = range > 0 ? Math.round((scroll / range) * this.maxFirst()) : 0;
    return { first: clamp(first, 0, this.maxFirst()), offset: 0 };
  }

  /**
   * Return the end of the items in view, partly visible ones included.
   *
   * @param {{first: number, offset: number}} place First item in view.
   * @returns {number} Item after the last one in view.
   */
  end(place) {
    return Math.min(this.count, place.first + Math.ceil((place.offset + this.dataLength()) / this.size));
  }

  /**
   * Scroll the box so that an item is the first in view.
   *
   * @param {HTMLElement} box Scroll box.
   * @param {number} first Item to show first.
   */
  scrollTo(box, first) {
    if (!this.scaled()) {
      this.pinned = null;
      box[this.property] = clamp(Math.floor(first), 0, Math.max(0, this.count - 1)) * this.size;
      return;
    }
    const target = clamp(Math.floor(first), 0, this.maxFirst());
    const range = this.spacer() - this.viewport;
    box[this.property] = this.maxFirst() > 0 ? (target / this.maxFirst()) * range : 0;
    this.pinned = { scroll: box[this.property], first: target };
  }
}

/**
 * Return whether a range of rows by columns holds another.
 *
 * @param {{rows: number[], columns: number[]} | null} outer Range held or asked for.
 * @param {{rows: number[], columns: number[]}} inner Range in view.
 * @returns {boolean} Whether `outer` holds every cell of `inner`.
 */
function covers(outer, inner) {
  return (
    outer !== null &&
    outer.rows[0] <= inner.rows[0] &&
    inner.rows[1] <= outer.rows[1] &&
    outer.columns[0] <= inner.columns[0] &&
    inner.columns[1] <= outer.columns[1]
  );
}

/**
 * Create an SVG element with its attributes.
 *
 * @param {string} tag Tag name.
 * @param {Record<string, string | number>} [attributes] Attributes to set.
 * @returns {SVGElement} The element.
 */
function svgElement(tag, attributes = {}) {
  const node = document.createElementNS(SVG_NS, tag);
  for (const [name, value] of Object.entries(attributes)) {
    node.setAttribute(name, String(value));
  }
  return node;
}

/**
 * Return a number of rows as text, as the htmx table writes it in a tooltip.
 *
 * @param {number} count Rows.
 * @returns {string} "1 row" or "<count> rows".
 */
function rowsText(count) {
  return `${count} ${count === 1 ? "row" : "rows"}`;
}

/**
 * Return the drawing of a histogram: bars of the bins, with the smallest and
 * largest value under them, as the htmx table draws it under a column name.
 *
 * @param {string} name Column name, for the label.
 * @param {{minimum: string, maximum: string,
 *   bins: {lower: string, upper: string, count: number, in_filter: boolean}[]}} histogram
 *   The histogram of the summary.
 * @returns {HTMLElement} The `.dt-large-histogram` element.
 */
function histogramElement(name, histogram) {
  const box = element("div", "dt-large-histogram");
  const bins = histogram.bins;
  const peak = Math.max(1, ...bins.map((bin) => bin.count));
  const svg = svgElement("svg", {
    class: "dt-large-bins",
    viewBox: `0 0 ${bins.length * 10} ${HISTOGRAM_HEIGHT}`,
    preserveAspectRatio: "none",
    role: "img",
    "aria-label": `Histogram of ${name}, ${histogram.minimum} to ${histogram.maximum}`,
  });
  bins.forEach((bin, index) => {
    // A bin with rows is at least one unit high, so it never looks empty.
    const bar = bin.count > 0 ? Math.max((bin.count / peak) * HISTOGRAM_HEIGHT, 1) : 0;
    const group = svgElement("g", { class: bin.in_filter === false ? "dt-large-bin dt-large-out" : "dt-large-bin" });
    const title = svgElement("title");
    const range = bin.upper === bin.lower ? bin.lower : `${bin.lower} – ${bin.upper}`;
    title.textContent = `${range}: ${rowsText(bin.count)}`;
    group.append(
      title,
      svgElement("rect", { class: "dt-large-bin-hit", x: index * 10, y: 0, width: 10, height: HISTOGRAM_HEIGHT }),
      svgElement("rect", {
        class: "dt-large-bin-bar",
        x: index * 10 + 1,
        y: (HISTOGRAM_HEIGHT - bar).toFixed(2),
        width: 8,
        height: bar.toFixed(2),
      }),
    );
    svg.append(group);
  });
  const ticks = element("div", "dt-large-ticks", { "aria-hidden": "true" });
  const minimum = element("span", "");
  const maximum = element("span", "");
  minimum.textContent = histogram.minimum;
  maximum.textContent = histogram.maximum;
  ticks.append(minimum, maximum);
  box.append(svg, ticks);
  return box;
}

/**
 * Return an unseen element as high as a histogram, which keeps its room in
 * the menu while the summary loads (the CSS sets the height of both parts,
 * whatever the smallest and largest values are).
 *
 * @returns {HTMLElement} The `.dt-large-histogram-room` element.
 */
function histogramRoom() {
  const box = element("div", "dt-large-histogram-room", { "aria-hidden": "true" });
  box.append(element("div", "dt-large-bins"), element("div", "dt-large-ticks"));
  return box;
}

/**
 * Return the bars of the most frequent values, TOP_VALUES at most, and the
 * rows of the other values.
 *
 * @param {string} name Column name, for the label.
 * @param {{value: string, count: number, in_filter: boolean}[]} values
 *   Values of the summary, the most frequent first.
 * @param {number} others Rows of the values not in `values`.
 * @returns {HTMLElement} The `.dt-large-top-values` list.
 */
function topValuesElement(name, values, others) {
  const list = element("ul", "dt-large-top-values", { "aria-label": `Most frequent values of ${name}` });
  const shown = values.slice(0, TOP_VALUES);
  const rest = others + values.slice(TOP_VALUES).reduce((sum, item) => sum + item.count, 0);
  const peak = Math.max(1, ...shown.map((item) => item.count));
  for (const item of shown) {
    const line = element("li", item.in_filter === false ? "dt-large-top-value dt-large-out" : "dt-large-top-value", {
      title: `${item.value}: ${rowsText(item.count)}`,
    });
    const bar = element("span", "dt-large-top-bar");
    bar.style.width = `${((item.count / peak) * 100).toFixed(1)}%`;
    const label = element("span", "dt-large-top-label");
    label.textContent = item.value;
    const count = element("span", "dt-large-count");
    count.textContent = String(item.count);
    line.append(bar, label, " ", count);
    list.append(line);
  }
  if (rest > 0) {
    const line = element("li", "dt-large-top-value dt-large-top-others", { title: `Other values: ${rowsText(rest)}` });
    line.textContent = `${rest} others`;
    list.append(line);
  }
  return list;
}

/**
 * Return a state with no sort and no filter.
 *
 * @returns {{sort: null, filters: {text: object, equals: object, ranges: object, nulls: object}, expression: null}}
 */
function emptyView() {
  return {
    sort: null,
    filters: { text: byName(), equals: byName(), ranges: byName(), nulls: byName() },
    expression: null,
  };
}

/**
 * Return a dictionary by column name, without a prototype, so that a column
 * named like a property of Object.prototype ("constructor", "__proto__")
 * finds only its own entry.
 *
 * @param {object} [entries] Entries to copy.
 * @returns {object} The dictionary.
 */
function byName(entries = {}) {
  return Object.assign(Object.create(null), entries);
}

/**
 * Return whether a state has any filter.
 *
 * @param {{filters: object, expression: string | null}} view State.
 * @returns {boolean} Whether it has an expression filter, or a column has a
 *   search, values, bounds, or a null filter.
 */
function hasFilters(view) {
  return view.expression !== null || Object.values(view.filters).some((entries) => Object.keys(entries).length > 0);
}

/**
 * Return whether a state sorts or filters.
 *
 * @param {{sort: object | null, filters: object, expression: string | null}} view State.
 * @returns {boolean} Whether reads need the state.
 */
function isActive(view) {
  return view.sort !== null || hasFilters(view);
}

/**
 * Return the JSON value of a state: the sort, the kinds of filters that
 * have entries, and the expression filter when there is one.
 *
 * @param {{sort: object | null, filters: object, expression: string | null}} view State.
 * @returns {{sort: object | null, filters: object}} The "view" of a request.
 */
function viewJson(view) {
  const filters = {};
  for (const [kind, entries] of Object.entries(view.filters)) {
    if (Object.keys(entries).length > 0) {
      filters[kind] = entries;
    }
  }
  if (view.expression !== null) {
    filters.expression = view.expression;
  }
  return { sort: view.sort, filters };
}

/**
 * Return the text of the "error" of a JSON answer, or null when it has none.
 *
 * @param {Response} response A failed answer.
 * @returns {Promise<string | null>} The error, such as why the server
 *   rejected a state.
 */
function errorOf(response) {
  return response.json().then(
    (data) => (typeof data?.error === "string" ? data.error : null),
    () => null,
  );
}

/**
 * Return the names of the columns that a state filters (the expression
 * filter names none).
 *
 * @param {{filters: object}} view State.
 * @returns {Set<string>} Column names.
 */
function filteredNames(view) {
  return new Set(Object.values(view.filters).flatMap((entries) => Object.keys(entries)));
}

/**
 * Return the words of a search, as the server splits them: the htmx table's
 * `search_terms` (words separated by Python's whitespace, in lowercase,
 * without repeats), as column_index.js splits them.
 *
 * @param {string} text Search.
 * @returns {string[]} Lower-case words.
 */
function searchWords(text) {
  return [...new Set(text.toLowerCase().split(PYTHON_WHITESPACE).filter((word) => word !== ""))];
}

/**
 * Return whether a JSON value is a column summary.
 *
 * @param {unknown} data JSON value of a response.
 * @returns {boolean} Whether it has the rows, the nulls, the histogram (or
 *   null), the values (or null), and the others.
 */
function isColumnStats(data) {
  return (
    data !== null &&
    typeof data === "object" &&
    Number.isInteger(data.rows) &&
    Number.isInteger(data.nulls) &&
    Number.isInteger(data.others) &&
    (data.histogram === null || Array.isArray(data.histogram?.bins)) &&
    (data.values === null || Array.isArray(data.values))
  );
}

/**
 * Show a large table in an element, reading its cells from the server.
 *
 * @param {HTMLElement} root Empty element placed by the application; the
 *   table fills it, and it gets the classes `dt-root` and `dt-large`.
 * @param {{
 *   infoUrl: string,
 *   readUrl: string,
 *   statsUrl: string,
 *   cancelUrl: string,
 *   onError?: (message: string) => void,
 * }} options
 *   URLs of the table information (GET), of the reads (POST), of the column
 *   summaries (POST), and of the cancels (POST), all required; and
 *   `onError`, called with the server's message when it rejects (400) the
 *   expression filter of a `setExpressionFilter` call.
 * @returns {{
 *   ready: Promise<object>,
 *   scrollToColumn: (position: number, options?: {highlight?: boolean}) => void,
 *   scrollToRow: (row: number) => void,
 *   setExpressionFilter: (text: string | null) => void,
 *   expressionFilter: () => string | null,
 *   cancel: () => void,
 *   destroy: () => void,
 * }} Handle of the table: `ready` resolves with the table information
 *   (rejects if it fails to load); `scrollToColumn` shows a column just
 *   right of the row numbers (with `highlight: true`, marking its header for
 *   1.5 seconds) and `scrollToRow` a row at the top; `setExpressionFilter`
 *   replaces the expression filter (null or a blank text removes it) and
 *   reads the table again from the top, and `expressionFilter` returns the
 *   one in use (null without one); `cancel` stops the read on its way;
 *   `destroy` cancels, closes the column menu (cancelling its summary on
 *   its way), and empties `root`.
 */
export function mountLargeTable(root, options) {
  const { infoUrl, readUrl, statsUrl, cancelUrl, onError = null } = options ?? {};
  for (const [name, url] of Object.entries({ infoUrl, readUrl, statsUrl, cancelUrl })) {
    if (typeof url !== "string" || url === "") {
      throw new TypeError(`mountLargeTable: options.${name} is required`);
    }
  }
  if (onError !== null && typeof onError !== "function") {
    throw new TypeError("mountLargeTable: options.onError must be a function");
  }

  const addedClasses = ["dt-root", "dt-large"].filter((name) => !root.classList.contains(name));
  root.classList.add(...addedClasses);

  const status = element("div", "dt-large-status", { role: "status" });
  const probe = element("div", "dt-large-probe", { "aria-hidden": "true" });
  probe.append(
    element("div", "dt-large-probe-row"),
    element("div", "dt-large-probe-column"),
    element("div", "dt-large-probe-index"),
  );
  const scroll = element("div", "dt-large-scroll", { tabindex: "0" });
  const spacer = element("div", "dt-large-spacer");
  const grid = element("div", "dt-large-grid", { role: "grid" });
  const head = element("div", "dt-large-row dt-large-head", { role: "row", "aria-rowindex": "1" });
  const corner = element("div", "dt-large-corner", { role: "columnheader", "aria-colindex": "1" });
  const cornerCount = element("span", "dt-large-name");
  const cornerUnit = element("span", "dt-large-type");
  cornerUnit.textContent = "rows";
  corner.append(cornerCount, " ", cornerUnit);
  head.append(corner);
  grid.append(head);
  spacer.append(grid);
  scroll.append(spacer);
  const menuId = `dt-large-menu-${++mounted}`;
  const menu = element("div", "dt-large-menu", { id: menuId, popover: "auto", role: "dialog" });
  root.replaceChildren(status, probe, scroll, menu);

  const rowsAxis = new Axis("scrollTop");
  const columnsAxis = new Axis("scrollLeft");
  /** @type {{element: HTMLElement, name: HTMLElement, type: HTMLElement, button: HTMLElement}[]} */
  const headCells = [];
  /** @type {{element: HTMLElement, index: HTMLElement, cells: HTMLElement[]}[]} */
  const bodyRows = [];

  let info = null;
  let destroyed = false;
  let needsMeasure = true;
  let frame = 0;
  // The last seq given; reads and column summaries share the sequence.
  let lastSeq = 0;
  // The seq of the latest read, and of the latest column summary asked for.
  let lastReadSeq = 0;
  let lastStatsSeq = 0;
  // The read on its way: {seq, rows, columns, controller}.
  let inflight = null;
  // The last range received: {rows, columns, cells} (cells by column).
  let held = null;
  // Wheel movement on a scaled axis not yet a whole row (column).
  let wheelRows = 0;
  let wheelColumns = 0;
  // The column whose header is highlighted after a jump, and its timer.
  // The headers are drawn again on every scroll, so the highlight is kept
  // as this position and put on the header each time it is drawn.
  let jumpColumn = null;
  let jumpTimer = 0;
  // The column whose menu is open (null when it is closed), the button it
  // is placed under, and the column whose button was pressed while its menu
  // was open (a press outside the menu closes it before the click).
  let menuColumn = null;
  let menuAnchor = null;
  let pressedOpen = null;
  // Where the button was and how large the window was as the menu was last
  // placed (null: place it anew): while both are the same, the menu stays.
  let menuPlaced = null;
  // Whether the open menu shows its column's whole name (when the name is
  // cut): kept while the menu is drawn again, put back to one line as a menu
  // opens.
  let menuNameExpanded = false;
  // Column summaries received, by statsKey (column and filters), kept for
  // the table's life.
  const stats = new Map();
  // The summary on its way: {seq, column, key, controller}; and the key whose
  // summary failed to load (shown until its menu asks again).
  let statsInflight = null;
  let statsFailed = null;
  // The sort and filters in use, and those of the rows held (the corner
  // counts the rows of the held state until a new state answers).
  let viewState = emptyView();
  let shownState = viewState;
  // A change of the state waiting for its first answer: the state, rows, and
  // first row in view to go back to, the timer of the slow message, and
  // whether setExpressionFilter made it.
  let change = null;
  // Filter drafts by column position, kept when the menu closes, until Apply
  // or Clear: {text, equals: Set, lower, upper, nulls}.
  const drafts = new Map();
  // What the status line shows: "" (nothing), "table", "rows", "view" (a
  // rejected state), or "slow" (a change on its way).
  let statusKind = "";

  /**
   * Show a message in the status line, or clear it with "".
   *
   * @param {string} text Message.
   * @param {string} [kind] What it is about (see statusKind).
   * @param {HTMLElement} [action] A button shown after the message.
   */
  function showStatus(text, kind = "", action = null) {
    statusKind = text === "" ? "" : kind;
    status.classList.toggle("dt-large-status-busy", statusKind === "slow");
    if (action === null) {
      if (status.childElementCount > 0) {
        status.replaceChildren();
      }
      setText(status, text);
    } else {
      const message = element("span", "dt-large-status-text");
      message.textContent = text;
      status.replaceChildren(message, " ", action);
    }
  }

  /** Mark the root busy while a read is on its way. */
  function setBusy() {
    setAttribute(root, "aria-busy", inflight === null ? null : "true");
  }

  /** Read the sizes from the CSS variables and size the spacer and the grid. */
  function measure() {
    needsMeasure = false;
    const [row, column, index] = probe.children;
    rowsAxis.size = Math.max(1, row.getBoundingClientRect().height);
    columnsAxis.size = Math.max(1, column.getBoundingClientRect().width);
    columnsAxis.lead = index.getBoundingClientRect().width;
    // The header holds two lines: the column name and its type.
    rowsAxis.lead = 2 * rowsAxis.size;
    head.style.height = `${rowsAxis.lead}px`;
    corner.style.width = `${columnsAxis.lead}px`;
    spacer.style.height = `${rowsAxis.spacer()}px`;
    spacer.style.width = `${columnsAxis.spacer()}px`;
    rowsAxis.viewport = scroll.clientHeight;
    columnsAxis.viewport = scroll.clientWidth;
    grid.style.height = `${Math.min(rowsAxis.viewport, rowsAxis.total())}px`;
    grid.style.width = `${Math.min(columnsAxis.viewport, columnsAxis.total())}px`;
  }

  /** Draw now instead of in the next frame, so the new place shows at once. */
  function updateNow() {
    if (frame !== 0) {
      cancelAnimationFrame(frame);
      frame = 0;
    }
    update();
  }

  /**
   * Highlight a column's header for JUMP_HIGHLIGHT_MS, ending the highlight
   * of an earlier jump.
   *
   * @param {number} position Column, already within the table.
   */
  function highlightColumn(position) {
    clearTimeout(jumpTimer);
    jumpColumn = position;
    jumpTimer = setTimeout(() => {
      jumpTimer = 0;
      jumpColumn = null;
      for (const item of headCells) {
        item.element.classList.remove("dt-large-jump");
      }
    }, JUMP_HIGHLIGHT_MS);
  }

  /** Run `update` once in the next frame. */
  function schedule() {
    if (frame === 0 && !destroyed) {
      frame = requestAnimationFrame(update);
    }
  }

  /** Draw the cells in view and read the range in view when it is missing. */
  function update() {
    frame = 0;
    if (info === null || destroyed) {
      return;
    }
    if (needsMeasure) {
      measure();
    }
    const rowPlace = rowsAxis.locate(scroll.scrollTop);
    const columnPlace = columnsAxis.locate(scroll.scrollLeft);
    const view = {
      rows: [rowPlace.first, rowsAxis.end(rowPlace)],
      columns: [columnPlace.first, columnsAxis.end(columnPlace)],
    };
    if (rowsAxis.count === 0) {
      view.rows = [0, 0];
    }
    if (columnsAxis.count === 0) {
      view.columns = [0, 0];
    }
    draw(view, rowPlace.offset, columnPlace.offset);
    read(view);
  }

  /**
   * Return the input position of a row of the state, as the row number
   * column shows it, or "" while it has not arrived.
   *
   * A row that has not arrived is blank even without a state: the server of
   * an application may filter the rows before it reads, so the position of
   * a row is not its number. A table without columns never reads, so it
   * shows the positions.
   *
   * @param {number} row Position in the sorted and filtered rows.
   * @returns {string} The row number.
   */
  function rowNumberText(row) {
    if (held !== null && row >= held.rows[0] && row < held.rows[1]) {
      return String(held.rowNumbers[row - held.rows[0]]);
    }
    return columnsAxis.count === 0 ? String(row) : "";
  }

  /** Write the rows of the state, and of the table when it is filtered, in the corner. */
  function drawCorner() {
    const total = info.total_rows;
    const text = hasFilters(shownState) ? `${rowsAxis.count} of ${total}` : String(total);
    setText(cornerCount, text);
    corner.title = `${text} rows`;
  }

  /**
   * Return the text of a cell held, `null` for a missing value, or
   * `undefined` when the cell is not held.
   */
  function cellText(row, column) {
    if (
      held === null ||
      row < held.rows[0] ||
      row >= held.rows[1] ||
      column < held.columns[0] ||
      column >= held.columns[1]
    ) {
      return undefined;
    }
    return held.cells[column - held.columns[0]][row - held.rows[0]];
  }

  /**
   * Draw the header cells and the rows of a range in view.
   *
   * @param {{rows: number[], columns: number[]}} view Range in view.
   * @param {number} rowOffset Pixels of the first row hidden above.
   * @param {number} columnOffset Pixels of the first column hidden on the left.
   */
  function draw(view, rowOffset, columnOffset) {
    const [r0, r1] = view.rows;
    const [c0, c1] = view.columns;
    const columnCount = c1 - c0;
    const left = (k) => `${columnsAxis.lead + k * columnsAxis.size - columnOffset}px`;

    fit(
      headCells,
      columnCount,
      () => {
        const cell = element("div", "dt-large-colhead", { role: "columnheader" });
        const line = element("div", "dt-large-colhead-name");
        const name = element("span", "dt-large-name");
        const button = element("button", "dt-large-menu-button", {
          type: "button",
          "aria-haspopup": "dialog",
          "aria-controls": menuId,
          "aria-expanded": "false",
        });
        button.innerHTML = MENU_ICON;
        const sort = element("span", "dt-large-sort-icon");
        line.append(name, sort, button);
        const type = element("span", "dt-large-type");
        cell.append(line, " ", type);
        head.append(cell);
        return { element: cell, name, sort, type, button, direction: "" };
      },
      (item) => item.element.remove(),
    );
    const filtered = filteredNames(viewState);
    headCells.forEach((item, k) => {
      const column = info.columns[c0 + k];
      const direction =
        viewState.sort?.column === column.name ? (viewState.sort.descending ? "descending" : "ascending") : "";
      item.element.style.left = left(k);
      setAttribute(item.element, "aria-colindex", String(c0 + k + 2));
      setAttribute(item.element, "data-column", String(c0 + k));
      setAttribute(item.element, "title", column.name);
      setAttribute(item.element, "aria-sort", direction === "" ? null : direction);
      item.element.classList.toggle("dt-large-jump", c0 + k === jumpColumn);
      item.element.classList.toggle("dt-large-filtered", filtered.has(column.name));
      if (item.direction !== direction) {
        item.direction = direction;
        item.sort.innerHTML = direction === "" ? "" : SORT_ICONS[direction];
      }
      setText(item.name, column.name);
      setText(item.type, column.type);
      item.button.dataset.column = String(c0 + k);
      setAttribute(item.button, "aria-label", `${column.name} menu`);
      setAttribute(item.button, "aria-expanded", String(c0 + k === menuColumn));
    });
    followMenu();

    fit(
      bodyRows,
      r1 - r0,
      () => {
        const row = element("div", "dt-large-row", { role: "row" });
        const index = element("div", "dt-large-index", { role: "rowheader", "aria-colindex": "1" });
        row.append(index);
        grid.append(row);
        return { element: row, index, cells: [] };
      },
      (item) => item.element.remove(),
    );
    bodyRows.forEach((item, i) => {
      const row = r0 + i;
      item.element.style.transform = `translateY(${rowsAxis.lead + i * rowsAxis.size - rowOffset}px)`;
      setAttribute(item.element, "aria-rowindex", String(row + 2));
      setText(item.index, rowNumberText(row));
      fit(
        item.cells,
        columnCount,
        () => {
          const cell = element("div", "dt-large-cell", { role: "gridcell" });
          item.element.append(cell);
          return cell;
        },
        (cell) => cell.remove(),
      );
      item.cells.forEach((cell, k) => {
        const text = cellText(row, c0 + k);
        cell.style.left = left(k);
        setAttribute(cell, "aria-colindex", String(c0 + k + 2));
        cell.classList.toggle("dt-large-pending", text === undefined);
        cell.classList.toggle("dt-large-null", text === null);
        setText(cell, typeof text === "string" ? text : "");
        setAttribute(cell, "title", typeof text === "string" ? text : null);
      });
    });
  }

  /**
   * Read the range in view, widened, unless it is held or on its way.
   *
   * @param {{rows: number[], columns: number[]}} view Range in view.
   */
  function read(view) {
    // A new state reads its first rows even when the rows of the last one
    // were none: the number of its rows comes with its first answer.
    const stale = shownState !== viewState;
    if (view.columns[0] >= view.columns[1] || (view.rows[0] >= view.rows[1] && !stale)) {
      return;
    }
    if (view.rows[0] >= view.rows[1]) {
      view = { rows: [0, rowsAxis.fullyVisible()], columns: view.columns };
    }
    if (covers(held, view) || covers(inflight, view)) {
      return;
    }
    if (inflight !== null) {
      stopInflight();
    }
    const active = isActive(viewState);
    const ahead = readsAhead(stale);
    const aheadRows = ahead ? READ_AHEAD_ROWS : VIEW_READ_AHEAD_ROWS;
    const aheadColumns = ahead ? READ_AHEAD_COLUMNS : VIEW_READ_AHEAD_COLUMNS;
    // The rows of a new state are not known yet; the server cuts the range.
    const lastRow = stale ? view.rows[1] + aheadRows : Math.min(rowsAxis.count, view.rows[1] + aheadRows);
    lastReadSeq = ++lastSeq;
    const request = {
      seq: lastReadSeq,
      rows: [Math.max(0, view.rows[0] - aheadRows), lastRow],
      columns: [
        Math.max(0, view.columns[0] - aheadColumns),
        Math.min(columnsAxis.count, view.columns[1] + aheadColumns),
      ],
      state: viewState,
      controller: new AbortController(),
    };
    inflight = request;
    setBusy();
    const body = { seq: request.seq, rows: request.rows, columns: request.columns };
    if (active) {
      body.view = viewJson(viewState);
    }
    fetch(readUrl, {
      method: "POST",
      headers: JSON_HEADERS,
      body: JSON.stringify(body),
      signal: request.controller.signal,
    })
      .then(async (response) => {
        if (!response.ok) {
          const error = new Error(`${readUrl} answered ${response.status} ${response.statusText}`);
          error.status = response.status;
          error.detail = response.status === 400 ? await errorOf(response) : null;
          throw error;
        }
        return response.json();
      })
      .then((data) => receive(request, data))
      .catch((error) => fail(request, error));
  }

  /**
   * Return whether a read of the current state reads ahead (R3) or reads only
   * the range in view (R0).
   *
   * @param {boolean} stale Whether the state has no answer yet, so that the
   *   number of its rows is not known.
   * @returns {boolean} True with no sort or filter, and with a filter but no
   *   sort that keeps at least FILTER_READ_AHEAD_MIN_FRACTION of the table's
   *   rows; false with a sort, for the first read of a state, and for a table
   *   without rows.
   */
  function readsAhead(stale) {
    if (!isActive(viewState)) {
      return true;
    }
    if (viewState.sort !== null || stale || info.total_rows === 0) {
      return false;
    }
    return rowsAxis.count / info.total_rows >= FILTER_READ_AHEAD_MIN_FRACTION;
  }

  /**
   * Keep the cells of a response to the latest read; drop any other.
   *
   * @param {{seq: number, columns: number[]}} request The read answered.
   * @param {object} data Its JSON response.
   */
  function receive(request, data) {
    if (inflight === request) {
      inflight = null;
      setBusy();
    }
    if (destroyed || data === null || typeof data !== "object" || data.seq !== lastReadSeq) {
      return;
    }
    if (data.cancelled === true) {
      return;
    }
    if (
      !Array.isArray(data.rows) ||
      !Array.isArray(data.columns) ||
      !Array.isArray(data.cells) ||
      !Array.isArray(data.row_numbers)
    ) {
      throw new Error(`${readUrl} answered no cells`);
    }
    const start = request.columns[0];
    held = {
      rows: data.rows,
      columns: [start, start + data.columns.length],
      cells: data.cells,
      rowNumbers: data.row_numbers,
    };
    shownState = request.state;
    if (Number.isInteger(data.total_rows) && data.total_rows !== rowsAxis.count) {
      setRowCount(data.total_rows);
    }
    drawCorner();
    if (change !== null) {
      clearTimeout(change.timer);
      change = null;
    }
    if (statusKind === "rows" || statusKind === "slow") {
      showStatus("");
    }
    schedule();
  }

  /**
   * Set the rows of the state: the size of the spacer and the ARIA count.
   *
   * @param {number} count Rows.
   */
  function setRowCount(count) {
    rowsAxis.count = count;
    grid.setAttribute("aria-rowcount", String(count + 1));
    measure();
  }

  /**
   * Report a read that failed, unless it was aborted or is not the latest.
   * The first read of a change that fails (a 400 for a state the server
   * rejects, or any other error) goes back to the state before the change;
   * a later read answered 400 only tells. A 400 for the state of a
   * setExpressionFilter call goes back without any expression filter and
   * passes the server's message to options.onError, when given.
   *
   * @param {{seq: number}} request The read.
   * @param {Error & {status?: number, detail?: string | null}} error Why it failed.
   */
  function fail(request, error) {
    if (inflight === request) {
      inflight = null;
      setBusy();
    }
    if (destroyed || error?.name === "AbortError" || request.seq !== lastReadSeq) {
      return;
    }
    const rejected = error?.status === 400 && isActive(request.state);
    if (change !== null) {
      console.error(LOG_PREFIX, rejected ? "failed to apply the sort or filter" : "failed to load rows", error);
      const byExpression = rejected && change.expression;
      goBack();
      if (byExpression && viewState.expression !== null) {
        applyView({ ...viewState, expression: null });
      }
      if (byExpression && onError !== null) {
        tellError(error.detail ?? error.message);
      } else {
        showStatus("Failed to apply the sort or filter.", "view");
      }
      return;
    }
    if (rejected) {
      console.error(LOG_PREFIX, "failed to apply the sort or filter", error);
      showStatus("Failed to apply the sort or filter.", "view");
      return;
    }
    console.error(LOG_PREFIX, "failed to load rows", error);
    showStatus("Failed to load rows.", "rows");
  }

  /**
   * Pass a message to options.onError, logging what it throws.
   *
   * @param {string} message The server's message.
   */
  function tellError(message) {
    try {
      onError(message);
    } catch (error) {
      console.error(LOG_PREFIX, "options.onError failed", error);
    }
  }

  /**
   * Apply a new sort and filters: read the table again from the top, at the
   * same column, with a new seq (aborting and cancelling the read on its
   * way), and ask again for the summary of the open menu.
   *
   * @param {{sort: object | null, filters: object, expression: string | null}} next The new state.
   * @param {boolean} [byExpression] Whether setExpressionFilter asks for it.
   */
  function applyView(next, byExpression = false) {
    if (info === null || destroyed || JSON.stringify(viewJson(next)) === JSON.stringify(viewJson(viewState))) {
      return;
    }
    const previous = change?.previous ?? {
      state: shownState,
      rows: rowsAxis.count,
      first: rowsAxis.locate(scroll.scrollTop).first,
    };
    if (change !== null) {
      clearTimeout(change.timer);
    }
    change = {
      previous,
      timer: setTimeout(showSlow, SLOW_VIEW_MS),
      expression: byExpression || (change?.expression ?? false),
    };
    if (statusKind !== "table") {
      showStatus("");
    }
    showState(next, 0);
    refreshMenu();
  }

  /**
   * Show a state from a row: drop the rows held, stop the read on its way,
   * and read again.
   *
   * @param {{sort: object | null, filters: object}} next The state.
   * @param {number} first Row to show at the top.
   */
  function showState(next, first) {
    viewState = next;
    if (inflight !== null) {
      stopInflight();
    }
    held = null;
    if (needsMeasure) {
      measure();
    }
    rowsAxis.scrollTo(scroll, first);
    updateNow();
  }

  /** Tell that the first answer of a change is on its way, with a Cancel button. */
  function showSlow() {
    if (change === null || destroyed) {
      return;
    }
    const button = element("button", "dt-large-status-cancel", { type: "button" });
    button.textContent = "Cancel";
    button.addEventListener("click", cancelChange);
    showStatus(viewState.sort !== null ? "Sorting…" : "Filtering…", "slow", button);
  }

  /** Put the state before a change back, with its rows and the row at the top. */
  function goBack() {
    const { previous } = change;
    clearTimeout(change.timer);
    change = null;
    setRowCount(previous.rows);
    shownState = previous.state;
    drawCorner();
    showState(previous.state, previous.first);
    refreshMenu();
  }

  /** Stop the change on its way: abort its read, post its cancel, and go back. */
  function cancelChange() {
    if (change === null) {
      return;
    }
    if (inflight !== null) {
      stopInflight();
    }
    showStatus("");
    goBack();
  }

  /** Post a cancel of a read or a column summary without waiting for its answer. */
  function postCancel(seq) {
    fetch(cancelUrl, {
      method: "POST",
      headers: JSON_HEADERS,
      body: JSON.stringify({ seq }),
      keepalive: true,
    }).then(
      (response) => {
        if (!response.ok) {
          console.error(LOG_PREFIX, `${cancelUrl} answered ${response.status} ${response.statusText}`);
        }
      },
      (error) => console.error(LOG_PREFIX, "failed to cancel a request", error),
    );
  }

  /** Abort the read on its way and ask the server to cancel it. */
  function stopInflight() {
    const request = inflight;
    inflight = null;
    setBusy();
    request.controller.abort();
    postCancel(request.seq);
  }

  /**
   * Put the column menu under its button, or above it when there is no room
   * below, and always inside the window (as the htmx table's menus).
   *
   * While the button and the window are as they were when the menu was last
   * placed, it stays: a summary that arrives must not move the buttons being
   * pressed. A menu that grows meanwhile ends at the window's margin and
   * scrolls inside.
   */
  function placeMenu() {
    if (menuAnchor === null || !menu.matches(":popover-open")) {
      return;
    }
    const anchor = menuAnchor.getBoundingClientRect();
    const width = document.documentElement.clientWidth;
    const height = document.documentElement.clientHeight;
    const placed = [anchor.left, anchor.top, anchor.bottom, width, height];
    if (menuPlaced !== null && placed.every((value, index) => value === menuPlaced[index])) {
      return;
    }
    menuPlaced = placed;
    moveMenu((box) => {
      const below = anchor.bottom + MENU_GAP_PX;
      const above = anchor.top - MENU_GAP_PX - box.height;
      const fitsBelow = below + box.height <= height - MENU_MARGIN_PX;
      return { left: anchor.left, top: fitsBelow || above < MENU_MARGIN_PX ? below : above };
    });
  }

  /**
   * Move the open menu to a place, or as near to it as the whole menu is
   * inside the window's margin, and keep it inside however it grows there.
   *
   * @param {(box: DOMRect) => {left: number, top: number}} choose Return the
   *   place wanted for the menu, given where it is and its whole size.
   */
  function moveMenu(choose) {
    const width = document.documentElement.clientWidth;
    const height = document.documentElement.clientHeight;
    // Measure the menu without the limits of its last place, keeping where it
    // is scrolled (a higher menu would pull it back).
    const scrolled = menu.scrollTop;
    menu.style.maxWidth = "";
    menu.style.maxHeight = "";
    fitMenuName();
    const box = menu.getBoundingClientRect();
    const wanted = choose(box);
    const left = Math.max(MENU_MARGIN_PX, Math.min(wanted.left, width - box.width - MENU_MARGIN_PX));
    const top = Math.max(MENU_MARGIN_PX, Math.min(wanted.top, height - box.height - MENU_MARGIN_PX));
    menu.style.left = `${left}px`;
    menu.style.top = `${top}px`;
    menu.style.maxWidth = `min(var(--dt-menu-max-width), ${width - MENU_MARGIN_PX - left}px)`;
    menu.style.maxHeight = `${height - MENU_MARGIN_PX - top}px`;
    menu.scrollTop = scrolled;
  }

  /**
   * Keep the open menu under its column's button when the header is drawn
   * again; while the column is out of view, the menu stays where it is (the
   * pooled header cells then show other columns).
   */
  function followMenu() {
    if (menuColumn === null) {
      return;
    }
    const item = headCells.find((cell) => cell.button.dataset.column === String(menuColumn));
    menuAnchor = item?.button ?? null;
    placeMenu();
  }

  /**
   * Return the key of a column's summary under the filters in use: the
   * summary marks the bins and values that the filters keep.
   *
   * @param {number} column Column position.
   * @returns {string} The key of `stats`.
   */
  function statsKey(column) {
    // The expression filter marks nothing, so it does not change the summary.
    const { filters } = viewJson({ sort: null, filters: viewState.filters, expression: null });
    return `${column} ${JSON.stringify(filters)}`;
  }

  /**
   * Return a column's filter draft, made from the filter in use the first
   * time it is asked for.
   *
   * @param {number} column Column position.
   * @returns {{text: string, equals: Set<string>, lower: string, upper: string, nulls: string}}
   */
  function draftOf(column) {
    let draft = drafts.get(column);
    if (draft === undefined) {
      const { name } = info.columns[column];
      const { text, equals, ranges, nulls } = viewState.filters;
      draft = {
        text: text[name] ?? "",
        equals: new Set(equals[name] ?? []),
        lower: ranges[name]?.[0] ?? "",
        upper: ranges[name]?.[1] ?? "",
        nulls: nulls[name] ?? "",
      };
      drafts.set(column, draft);
    }
    return draft;
  }

  /**
   * Return the state with a column's filters replaced.
   *
   * @param {number} column Column position.
   * @param {{text: string, equals: Set<string>, lower: string, upper: string, nulls: string} | null} draft
   *   The column's new filter, or null to remove it.
   * @returns {{sort: object | null, filters: object, expression: string | null}} The new state.
   */
  function withFilter(column, draft) {
    const { name, filter } = info.columns[column];
    const filters = {};
    for (const [kind, entries] of Object.entries(viewState.filters)) {
      filters[kind] = byName(entries);
      delete filters[kind][name];
    }
    if (draft !== null) {
      const text = draft.text.trim();
      if (FILTER_USES.text.includes(filter) && text !== "") {
        filters.text[name] = text;
      }
      if (FILTER_USES.equals.includes(filter) && draft.equals.size > 0) {
        filters.equals[name] = [...draft.equals];
      }
      const lower = draft.lower.trim();
      const upper = draft.upper.trim();
      if (FILTER_USES.ranges.includes(filter) && (lower !== "" || upper !== "")) {
        filters.ranges[name] = [lower === "" ? null : lower, upper === "" ? null : upper];
      }
      if (draft.nulls !== "") {
        filters.nulls[name] = draft.nulls;
      }
    }
    return { sort: viewState.sort, filters, expression: viewState.expression };
  }

  /**
   * Return the sort buttons of a column's menu: `▲ Asc` and `▼ Desc` in one
   * row. The pressed one clears the sort when pressed again.
   *
   * @param {{name: string}} column The column.
   * @returns {HTMLElement} The `.dt-large-menu-sort` section.
   */
  function sortSection(column) {
    const section = element("div", "dt-large-menu-section dt-large-menu-sort", {
      role: "group",
      "aria-label": "Sort",
    });
    const sorted = viewState.sort?.column === column.name;
    const choices = [
      ["▲", "Asc", false],
      ["▼", "Desc", true],
    ];
    for (const [mark, label, descending] of choices) {
      const pressed = sorted && viewState.sort.descending === descending;
      const button = element("button", "dt-large-menu-item", { type: "button" });
      const icon = element("span", "", { "aria-hidden": "true" });
      icon.textContent = mark;
      button.append(icon, ` ${label}`);
      setAttribute(button, "aria-pressed", String(pressed));
      if (pressed) {
        button.title = "Click again to clear the sort";
      }
      const sort = pressed ? null : { column: column.name, descending };
      button.addEventListener("click", () =>
        applyView({ sort, filters: viewState.filters, expression: viewState.expression }),
      );
      section.append(button);
    }
    return section;
  }

  /**
   * Return a labelled input of a column's filter.
   *
   * @param {string} labelText Visible label.
   * @param {Record<string, string>} attributes Attributes of the input.
   * @param {string} value Its value.
   * @param {(value: string) => void} onInput Keep the value in the draft.
   * @returns {HTMLElement} The `.dt-large-filter-field` label.
   */
  function field(labelText, attributes, value, onInput) {
    const label = element("label", "dt-large-filter-field");
    const text = element("span", "dt-large-filter-label");
    text.textContent = labelText;
    const input = element("input", "dt-large-filter-input", attributes);
    input.value = value;
    input.addEventListener("input", () => onInput(input.value));
    label.append(text, input);
    return label;
  }

  /**
   * Fill the checkboxes of a choice filter: the values of the column's
   * summary with their rows, narrowed by the words of its search.
   *
   * @param {HTMLElement} list The `.dt-large-choices` list.
   * @param {number} column Column position.
   */
  function renderChoices(list, column) {
    const summary = stats.get(statsKey(column));
    const draft = draftOf(column);
    const words = searchWords(draft.text);
    const values = (summary?.values ?? []).filter((item) =>
      words.every((word) => item.value.toLowerCase().includes(word)),
    );
    const items = values.map((item) => {
      const line = element("li", "dt-large-choice");
      const label = element("label", "dt-large-choice-label");
      const box = element("input", "dt-large-choice-box", { type: "checkbox", value: item.value });
      box.checked = draft.equals.has(item.value);
      box.addEventListener("change", () => {
        if (box.checked) {
          draft.equals.add(item.value);
        } else {
          draft.equals.delete(item.value);
        }
      });
      const text = element("span", "dt-large-choice-value");
      text.textContent = item.value;
      const count = element("span", "dt-large-count");
      count.textContent = String(item.count);
      label.append(box, " ", text, " ", count);
      line.append(label);
      return line;
    });
    list.replaceChildren(...items);
  }

  /**
   * Return the filter of a column's menu: the inputs of its kind, the null
   * filter, and Apply and Clear filter.
   *
   * @param {number} position Column position.
   * @param {{name: string, filter: string}} column The column.
   * @returns {HTMLElement} The `.dt-large-filter` form.
   */
  function filterSection(position, column) {
    const draft = draftOf(position);
    const form = element("form", "dt-large-menu-section dt-large-filter", { "aria-label": `Filter ${column.name}` });
    if (FILTER_USES.text.includes(column.filter)) {
      let list = null;
      form.append(
        field("Search", { type: "search", "aria-label": `Search ${column.name}`, autocomplete: "off" }, draft.text, (value) => {
          draft.text = value;
          if (list !== null) {
            renderChoices(list, position);
          }
        }),
      );
      if (column.filter === "choice") {
        list = element("ul", "dt-large-choices", { "aria-label": `Values of ${column.name}` });
        renderChoices(list, position);
        form.append(list);
      }
    }
    if (FILTER_USES.ranges.includes(column.filter)) {
      const attributes =
        column.filter === "number"
          ? { type: "text", inputmode: "decimal", autocomplete: "off" }
          : { type: "datetime-local", step: "1" };
      form.append(
        field("Min", { ...attributes, "aria-label": `Minimum of ${column.name}` }, draft.lower, (value) => {
          draft.lower = value;
        }),
        field("Max", { ...attributes, "aria-label": `Maximum of ${column.name}` }, draft.upper, (value) => {
          draft.upper = value;
        }),
      );
    }
    const nulls = element("fieldset", "dt-large-filter-nulls");
    const legend = element("legend", "dt-large-filter-label");
    legend.textContent = "Null";
    nulls.append(legend);
    for (const [value, labelText] of NULL_CHOICES) {
      const label = element("label", "dt-large-filter-null");
      const radio = element("input", "", { type: "radio", name: `${menuId}-nulls`, value });
      radio.checked = draft.nulls === value;
      radio.addEventListener("change", () => {
        if (radio.checked) {
          draft.nulls = value;
        }
      });
      label.append(radio, " ", labelText);
      nulls.append(label);
    }
    const buttons = element("div", "dt-large-filter-buttons");
    const apply = element("button", "dt-large-filter-apply", { type: "submit" });
    apply.textContent = "Apply";
    const clear = element("button", "dt-large-filter-clear", { type: "button" });
    clear.textContent = "Clear filter";
    clear.addEventListener("click", () => {
      drafts.delete(position);
      applyView(withFilter(position, null));
      renderMenu();
    });
    buttons.append(apply, clear);
    form.append(nulls, buttons);
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      applyView(withFilter(position, draft));
    });
    return form;
  }

  /**
   * Fill the summary part of the menu with its column's summary under the
   * filters in use (or its state), and the values of a choice filter.
   */
  function renderStats() {
    if (menuColumn === null || info === null) {
      return;
    }
    const column = info.columns[menuColumn];
    const body = menu.querySelector(".dt-large-stats");
    if (body === null) {
      return;
    }
    const key = statsKey(menuColumn);
    const summary = stats.get(key);
    const parts = [];
    if (summary !== undefined) {
      const counts = element("div", "dt-large-stats-counts");
      const rows = element("span", "dt-large-stats-rows");
      rows.textContent = `${summary.rows} rows`;
      const nulls = element("span", "dt-large-stats-nulls");
      nulls.textContent = `${summary.nulls} null`;
      counts.append(rows, " ", nulls);
      parts.push(counts);
      if (summary.histogram !== null) {
        parts.push(histogramElement(column.name, summary.histogram));
      } else if (summary.values !== null && (summary.values.length > 0 || summary.others > 0)) {
        parts.push(topValuesElement(column.name, summary.values, summary.others));
      }
    } else if (statsFailed === key) {
      const failed = element("div", "dt-large-stats-error", { role: "alert" });
      failed.textContent = "Failed to load the column summary.";
      parts.push(failed);
    } else {
      const loading = element("div", "dt-large-stats-loading", { role: "status" });
      loading.textContent = "Loading…";
      parts.push(loading, histogramRoom());
    }
    body.replaceChildren(...parts);
    const list = menu.querySelector(".dt-large-choices");
    if (list !== null) {
      renderChoices(list, menuColumn);
    }
    fitMenuName();
    placeMenu();
  }

  /**
   * Make the open menu's column name a button showing the whole name when it
   * is cut on one line, or plain text when it fits. Measured on the shown
   * menu: a hidden one has no size.
   */
  function fitMenuName() {
    const name = menu.querySelector(".dt-large-menu-name");
    if (name === null || !menu.matches(":popover-open")) {
      return;
    }
    // Measure the name on one line, keeping where the menu is scrolled (a
    // shorter menu would pull it back).
    const scrolled = menu.scrollTop;
    name.removeAttribute("aria-expanded");
    const cut = name.scrollWidth > name.clientWidth;
    setAttribute(name, "role", cut ? "button" : null);
    setAttribute(name, "tabindex", cut ? "0" : null);
    setAttribute(name, "title", cut ? name.textContent : null);
    setAttribute(name, "aria-expanded", cut ? String(menuNameExpanded) : null);
    menu.scrollTop = scrolled;
  }

  /**
   * Show the menu's whole column name, or put it back on one line, and place
   * the menu again for its new height.
   *
   * @param {HTMLElement} name The column name of the menu.
   */
  function toggleMenuName(name) {
    menuNameExpanded = !menuNameExpanded;
    setAttribute(name, "aria-expanded", String(menuNameExpanded));
    menuPlaced = null;
    placeMenu();
  }

  /**
   * Return whether text inside an element is selected: a click that ends
   * selecting the name to copy it does not fold the name.
   *
   * @param {Node} node Element.
   * @returns {boolean} Whether the selection is not empty and inside it.
   */
  function selectedInside(node) {
    const selection = document.getSelection();
    return (
      selection !== null &&
      !selection.isCollapsed &&
      node.contains(selection.anchorNode) &&
      node.contains(selection.focusNode)
    );
  }

  /**
   * Fill the menu with its column's name and type, its sort and filter (a
   * column whose filter is null has neither), and its summary.
   */
  function renderMenu() {
    if (menuColumn === null || info === null) {
      return;
    }
    const column = info.columns[menuColumn];
    setAttribute(menu, "aria-label", `${column.name} menu`);
    const title = element("div", "dt-large-menu-section dt-large-menu-title");
    const name = element("span", "dt-large-menu-name");
    name.textContent = column.name;
    // The name answers only while it is cut (fitMenuName makes it a button).
    name.addEventListener("click", () => {
      if (name.hasAttribute("role") && !selectedInside(name)) {
        toggleMenuName(name);
      }
    });
    name.addEventListener("keydown", (event) => {
      if (name.hasAttribute("role") && (event.key === "Enter" || event.key === " ")) {
        // Space would scroll the menu.
        event.preventDefault();
        toggleMenuName(name);
      }
    });
    const type = element("span", "dt-large-type");
    type.textContent = column.type;
    title.append(name, " ", type);
    const sections = [title];
    if (column.filter !== null && column.filter !== undefined) {
      sections.push(sortSection(column), filterSection(menuColumn, column));
    }
    sections.push(element("div", "dt-large-menu-section dt-large-stats"));
    menu.replaceChildren(...sections);
    renderStats();
  }

  /**
   * Draw the open menu again for a new state and ask for its column's
   * summary under the new filters unless it is held.
   */
  function refreshMenu() {
    if (menuColumn === null || !menu.matches(":popover-open")) {
      return;
    }
    renderMenu();
    if (!stats.has(statsKey(menuColumn))) {
      requestStats(menuColumn);
    }
  }

  /** Mark the button of the column whose menu is open as expanded. */
  function markExpanded() {
    for (const item of headCells) {
      setAttribute(item.button, "aria-expanded", String(item.button.dataset.column === String(menuColumn)));
    }
  }

  /**
   * Open a column's menu under a button, closing the menu open, and ask for
   * the column's summary unless it is held.
   *
   * @param {number} column Column position.
   * @param {HTMLElement} button The button opening the menu.
   */
  function openMenu(column, button) {
    if (menu.matches(":popover-open")) {
      menu.hidePopover();
    }
    menuColumn = column;
    menuAnchor = button;
    menuNameExpanded = false;
    menuPlaced = null;
    if (statsFailed === statsKey(column)) {
      statsFailed = null;
    }
    renderMenu();
    menu.showPopover();
    placeMenu();
    markExpanded();
    if (!stats.has(statsKey(column))) {
      requestStats(column);
    }
  }

  /**
   * Ask for a column's summary under the filters in use.
   *
   * @param {number} column Column position.
   */
  function requestStats(column) {
    stopStats();
    lastStatsSeq = ++lastSeq;
    const request = { seq: lastStatsSeq, column, key: statsKey(column), controller: new AbortController() };
    statsInflight = request;
    const body = { seq: request.seq, column };
    if (isActive(viewState)) {
      body.view = viewJson(viewState);
    }
    fetch(statsUrl, {
      method: "POST",
      headers: JSON_HEADERS,
      body: JSON.stringify(body),
      signal: request.controller.signal,
    })
      .then((response) => {
        if (!response.ok) {
          throw new Error(`${statsUrl} answered ${response.status} ${response.statusText}`);
        }
        return response.json();
      })
      .then((data) => receiveStats(request, data))
      .catch((error) => failStats(request, error));
  }

  /**
   * Keep the summary of the latest request and show it in its open menu;
   * drop a response of an older seq and a cancelled one.
   *
   * @param {{seq: number, column: number, key: string}} request The request answered.
   * @param {object} data Its JSON response.
   */
  function receiveStats(request, data) {
    if (statsInflight === request) {
      statsInflight = null;
    }
    if (destroyed || data === null || typeof data !== "object" || data.seq !== lastStatsSeq) {
      return;
    }
    if (data.cancelled === true) {
      return;
    }
    if (!isColumnStats(data)) {
      throw new Error(`${statsUrl} answered no column summary`);
    }
    stats.set(request.key, data);
    if (menuColumn === request.column && statsKey(menuColumn) === request.key) {
      renderStats();
    }
  }

  /**
   * Report a summary that failed in its menu, unless it was aborted or is
   * not the latest.
   *
   * @param {{seq: number, column: number, key: string}} request The request.
   * @param {Error} error Why it failed.
   */
  function failStats(request, error) {
    if (statsInflight === request) {
      statsInflight = null;
    }
    if (destroyed || error?.name === "AbortError" || request.seq !== lastStatsSeq) {
      return;
    }
    console.error(LOG_PREFIX, "failed to load the column summary", error);
    statsFailed = request.key;
    if (menuColumn === request.column && statsKey(menuColumn) === request.key) {
      renderStats();
    }
  }

  /** Abort the summary on its way, if any, and ask the server to cancel it. */
  function stopStats() {
    const request = statsInflight;
    if (request === null) {
      return;
    }
    statsInflight = null;
    request.controller.abort();
    postCancel(request.seq);
  }

  /** Remember whether a menu button is pressed while its own menu is open. */
  function onHeadPointerDown(event) {
    const button = event.target.closest?.(".dt-large-menu-button");
    pressedOpen =
      button && menu.matches(":popover-open") && button.dataset.column === String(menuColumn)
        ? menuColumn
        : null;
  }

  /** Open a column's menu by its button, or close it when it is open. */
  function onHeadClick(event) {
    const button = event.target.closest?.(".dt-large-menu-button");
    if (!button || info === null || destroyed) {
      return;
    }
    const column = Number(button.dataset.column);
    const wasOpen = pressedOpen === column || (menu.matches(":popover-open") && menuColumn === column);
    pressedOpen = null;
    if (wasOpen) {
      if (menu.matches(":popover-open")) {
        menu.hidePopover();
      }
      return;
    }
    openMenu(column, button);
  }

  /** Forget the menu's column and cancel its summary as it closes. */
  function onMenuBeforeToggle(event) {
    if (event.newState !== "closed") {
      return;
    }
    stopStats();
    menuColumn = null;
    menuAnchor = null;
    markExpanded();
  }

  /** Keep the open menu under its button when the page scrolls. */
  function onWindowMove() {
    placeMenu();
  }

  /**
   * Check again whether the open menu's column name is cut, and keep the
   * menu under its button and inside the window, when the window resizes.
   */
  function onWindowResize() {
    if (!menu.matches(":popover-open")) {
      return;
    }
    menuPlaced = null;
    if (menuAnchor === null) {
      // The column is out of view: the menu stays, moved only as far as the
      // new window needs.
      moveMenu((box) => box);
    } else {
      placeMenu();
    }
  }

  /**
   * Move the first row and column in view on scaled axes by the wheel,
   * whole rows (columns) at a time; elsewhere the box scrolls by itself.
   */
  function onWheel(event) {
    if (info === null || event.ctrlKey || (!rowsAxis.scaled() && !columnsAxis.scaled())) {
      return;
    }
    const unit = (axis) => [1, axis.size, axis.dataLength()][event.deltaMode] ?? 1;
    // Where the table is: the scroll position and the first row and column.
    // On a scaled axis a row (column) can move while the position stays,
    // when the browser rounds the position to the same pixel.
    const place = () => [
      scroll.scrollTop,
      scroll.scrollLeft,
      rowsAxis.locate(scroll.scrollTop).first,
      columnsAxis.locate(scroll.scrollLeft).first,
    ];
    const before = place();
    if (rowsAxis.scaled()) {
      wheelRows += (event.deltaY * unit(rowsAxis)) / rowsAxis.size;
      const steps = Math.trunc(wheelRows);
      wheelRows -= steps;
      if (steps !== 0) {
        rowsAxis.scrollTo(scroll, rowsAxis.locate(scroll.scrollTop).first + steps);
      }
    } else {
      scroll.scrollTop += event.deltaY * unit(rowsAxis);
    }
    if (columnsAxis.scaled()) {
      wheelColumns += (event.deltaX * unit(columnsAxis)) / columnsAxis.size;
      const steps = Math.trunc(wheelColumns);
      wheelColumns -= steps;
      if (steps !== 0) {
        columnsAxis.scrollTo(scroll, columnsAxis.locate(scroll.scrollLeft).first + steps);
      }
    } else {
      scroll.scrollLeft += event.deltaX * unit(columnsAxis);
    }
    // Let the page scroll when the table cannot move that way any more.
    const moved = place().some((value, i) => value !== before[i]);
    if (moved || wheelRows !== 0 || wheelColumns !== 0) {
      event.preventDefault();
    }
    schedule();
  }

  /** Move by one row (column) or one page with the keys on scaled axes. */
  function onKeyDown(event) {
    if (info === null || event.target !== scroll || event.altKey || event.ctrlKey || event.metaKey) {
      return;
    }
    const moves = {
      ArrowDown: [rowsAxis, 1],
      ArrowUp: [rowsAxis, -1],
      PageDown: [rowsAxis, rowsAxis.fullyVisible()],
      PageUp: [rowsAxis, -rowsAxis.fullyVisible()],
      ArrowRight: [columnsAxis, 1],
      ArrowLeft: [columnsAxis, -1],
    };
    const move = moves[event.key];
    if (move === undefined || !move[0].scaled()) {
      return;
    }
    const [axis, steps] = move;
    event.preventDefault();
    axis.scrollTo(scroll, axis.locate(scroll[axis.property]).first + steps);
    schedule();
  }

  /** Measure again and redraw when the root's size changes. */
  const observer = new ResizeObserver(() => {
    needsMeasure = true;
    schedule();
  });

  scroll.addEventListener("scroll", schedule, { passive: true });
  scroll.addEventListener("wheel", onWheel, { passive: false });
  scroll.addEventListener("keydown", onKeyDown);
  head.addEventListener("pointerdown", onHeadPointerDown);
  head.addEventListener("click", onHeadClick);
  menu.addEventListener("beforetoggle", onMenuBeforeToggle);
  window.addEventListener("scroll", onWindowMove, { capture: true, passive: true });
  window.addEventListener("resize", onWindowResize, { passive: true });
  observer.observe(root);

  const infoController = new AbortController();
  const ready = fetch(infoUrl, { signal: infoController.signal })
    .then((response) => {
      if (!response.ok) {
        throw new Error(`${infoUrl} answered ${response.status} ${response.statusText}`);
      }
      return response.json();
    })
    .then((data) => {
      if (
        data === null ||
        typeof data !== "object" ||
        !Number.isInteger(data.total_rows) ||
        !Array.isArray(data.columns)
      ) {
        throw new Error(`${infoUrl} answered no table information`);
      }
      if (destroyed) {
        return data;
      }
      info = data;
      rowsAxis.count = data.total_rows;
      columnsAxis.count = data.columns.length;
      grid.setAttribute("aria-rowcount", String(data.total_rows + 1));
      grid.setAttribute("aria-colcount", String(data.columns.length + 1));
      drawCorner();
      measure();
      update();
      return data;
    });
  ready.catch((error) => {
    if (destroyed || error?.name === "AbortError") {
      return;
    }
    console.error(LOG_PREFIX, "failed to load the table", error);
    showStatus("Failed to load the table.", "table");
  });

  /**
   * Replace the expression filter and read the table again from the top.
   * Before the table information arrives, it waits for it.
   *
   * @param {string | null} text Expression for the server's
   *   compile_expression, kept without its surrounding whitespace; null or
   *   a blank text removes the expression filter.
   */
  function setExpressionFilter(text) {
    if (text !== null && typeof text !== "string") {
      throw new TypeError("setExpressionFilter: text must be a string or null");
    }
    if (destroyed) {
      return;
    }
    if (info === null) {
      ready.then(
        () => setExpressionFilter(text),
        () => {},
      );
      return;
    }
    const expression = text === null || text.trim() === "" ? null : text.trim();
    applyView({ sort: viewState.sort, filters: viewState.filters, expression }, expression !== null);
  }

  /**
   * Stop the read on its way, if any: abort its fetch and post its cancel.
   */
  function cancel() {
    if (inflight !== null) {
      stopInflight();
    }
  }

  return {
    ready,
    scrollToColumn(position, { highlight = false } = {}) {
      if (info === null || destroyed) {
        return;
      }
      if (needsMeasure) {
        measure();
      }
      columnsAxis.scrollTo(scroll, Number(position));
      if (highlight && columnsAxis.count > 0) {
        highlightColumn(clamp(Math.floor(Number(position)), 0, columnsAxis.count - 1));
      }
      updateNow();
    },
    scrollToRow(row) {
      if (info === null || destroyed) {
        return;
      }
      if (needsMeasure) {
        measure();
      }
      rowsAxis.scrollTo(scroll, Number(row));
      updateNow();
    },
    setExpressionFilter,
    expressionFilter() {
      return viewState.expression;
    },
    cancel,
    destroy() {
      if (destroyed) {
        return;
      }
      cancel();
      if (menu.matches(":popover-open")) {
        menu.hidePopover();
      }
      stopStats();
      destroyed = true;
      infoController.abort();
      clearTimeout(jumpTimer);
      if (change !== null) {
        clearTimeout(change.timer);
        change = null;
      }
      if (frame !== 0) {
        cancelAnimationFrame(frame);
        frame = 0;
      }
      observer.disconnect();
      scroll.removeEventListener("scroll", schedule);
      scroll.removeEventListener("wheel", onWheel);
      scroll.removeEventListener("keydown", onKeyDown);
      head.removeEventListener("pointerdown", onHeadPointerDown);
      head.removeEventListener("click", onHeadClick);
      menu.removeEventListener("beforetoggle", onMenuBeforeToggle);
      window.removeEventListener("scroll", onWindowMove, { capture: true });
      window.removeEventListener("resize", onWindowResize);
      root.replaceChildren();
      root.removeAttribute("aria-busy");
      root.classList.remove(...addedClasses);
    },
  };
}

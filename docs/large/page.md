# Page

How to mount the large table on a page, what it does there, its handle, its elements and classes, and its CSS variables.

Serve `STATIC_DIR` with the web framework's own means (as
`awesome_datatable.STATIC_DIR`), load the stylesheet, and mount the table
on an empty element of the page with the script, an ES module:

```python
from awesome_datatable_large import STATIC_DIR

app.mount("/static/large", StaticFiles(directory=STATIC_DIR), name="large")
```

```html
<link rel="stylesheet" href="/static/large/large_table.css">
<div id="table"></div>
<script type="module">
  import { mountLargeTable } from "/static/large/large_table.js";

  const table = mountLargeTable(document.getElementById("table"), {
    infoUrl: "/large/info",     // GET  -> TableInfo
    readUrl: "/large/read",     // POST ReadRequest -> ReadResponse or CancelledResponse
    statsUrl: "/large/stats",   // POST ColumnStatsRequest -> ColumnStatsResponse or CancelledResponse
    cancelUrl: "/large/cancel", // POST CancelRequest (its response is not read)
    onError: (message) => {},   // optional: the message of a rejected expression filter
  });
</script>
```

- The four URLs are required; the application decides the routes (see
  [Routes of an application](requests.md#routes-of-an-application)). The `POST`s send
  `Content-Type: application/json`.
- The element gets the classes `dt-root` and `dt-large`, so the `--dt-*`
  variables set on `.dt-root` change it as they change the htmx table
  (whose script only looks at `[data-datatable]`).
- The table reads `infoUrl` once, then shows every row and column by
  scrolling both ways, drawing only the cells in view. The header (column
  names and types) stays at the top, the row numbers (input positions from
  0, `row_numbers` of the reads; blank until the values of the row arrive,
  and the positions in a table without columns) at the left, and the corner
  shows the number of rows: `<rows> rows`, or `<rows of the view> of <rows> rows`
  while a filter is in use.
- It reads the rows and columns in view widened by 1,000 rows above and
  below and 50 columns on each side, cut at the table's ends, unless the
  range in view is held already or on its way. It keeps only the last
  range received. Before sending a new read while one is on its way, it
  aborts that `fetch` and posts its `seq` to `cancelUrl`.
- It reads only the range in view, with no read-ahead, while a sort is in
  use, for the first read after the sort or filters change (the number of
  rows of the new state is not known yet), and while a filter with no sort
  keeps less than 1% of the table's rows (`FILTER_READ_AHEAD_MIN_FRACTION`
  in `large_table.js`: the state's rows over the table's rows). A filter
  with no sort that keeps 1% of the rows or more reads ahead as above once
  its first answer has arrived. Reading rows of a state by their row
  numbers is slow when they are scattered over the file, so the share was
  chosen by measurement ([docs/spec.md](../spec.md), "フィルタだけの先読み").
- A response whose `seq` is not the latest is dropped, and so is
  `{"cancelled": true}`. A read that fails (a status other than 2xx, a
  network error, or a body that is not JSON) is logged with
  `console.error` and shows `Failed to load rows.` until a read succeeds;
  the next scroll reads again. `Failed to load the table.` shows when
  `infoUrl` fails.
- A table higher or wider than 8,000,000 pixels maps the scroll position
  to rows (columns) by ratio, since browsers cap the size of an element;
  scrolling to the end still shows the last row (column). On such an axis
  the wheel and the arrow and page keys move by whole rows (columns).
- A table without rows shows its header only; one without columns shows
  its row numbers only. Neither reads.
- Each column header has a button right of the column name (a down
  chevron, `aria-haspopup="dialog"`, `aria-label="<name> menu"`,
  `aria-expanded`) that opens the column's menu, a popover (the Popover
  API, as the htmx table's menus) placed under the button. One menu is
  open at a time: a click on another column's button moves it there, and
  the open column's button, a click outside, or Esc closes it. The menu
  follows its column as the table scrolls, and stays where it is while the
  column is out of view. While its button and the window do not move, the
  menu does not either: a summary that arrives (or fails) leaves its top
  left corner, and so the sort buttons, in place. A menu that grows then
  ends 8px from the edges of the window and scrolls inside.
- The menu shows the column's name and type, `<rows> rows`, `<nulls> null`,
  and the histogram (bars, with the smallest and largest value under them)
  or the bars of the 5 most frequent values, followed by `<n> others` when
  more values have rows (the rows of the values listed after the fifth and
  of `others`). A string column shows only the counts.
- The menu of a column whose `filter` is not `null` also has:
  - `▲ Asc` and `▼ Desc` buttons side by side in one row (a group named
    `Sort`), which apply at once; pressing the pressed one again clears the
    sort (its tooltip says so), and the menu stays open. The table is
    sorted by one column at a time: sorting by another column drops the
    sort of the first. The sorted column's header shows an up or down
    triangle (inline SVG) and `aria-sort`.
  - The filter of its kind: a search box (`text` and `choice`); for
    `choice`, checkboxes of the summary's values with their rows,
    narrowed by the words of the search box; `Min` and `Max` (`number`:
    text boxes with `inputmode="decimal"`; `datetime`: `datetime-local`
    with `step="1"`); and the null filter (`Any`, `Only null`, `No null`
    radio buttons). It is a draft, kept when the menu closes, until
    `Apply`; `Clear filter` removes the column's filter. A filtered column's name
    is in `--dt-accent`.
- A change of the sort or filters reads the table again from the top, at
  the same columns, with a new `seq` and the `view` (aborting and
  cancelling the read on its way), and asks again for the summary of the
  open menu under the new filters. When the first answer takes over 300ms,
  the status line shows `Sorting…` (with a sort) or `Filtering…` and a
  `Cancel` button, which aborts the read, posts its cancel, and puts the
  previous state back, read again where it was. When the first read of a
  change fails (answered 400, another error status, or a network error), the
  page shows `Failed to apply the sort or filter.` (until the next change)
  and puts the previous state back.
- The first time a column's menu opens under the filters in use, the page
  posts its `ColumnStatsRequest` (with the `view`) to `statsUrl` and shows
  `Loading…`, with the room of a histogram, until the summary arrives; it
  keeps the summary by column and filters for the table's life and does not
  ask again. Closing the menu before the summary arrives aborts the
  `fetch` and posts its `seq` to `cancelUrl`. A response whose `seq` is not
  the latest summary's, and `{"cancelled": true}`, are dropped. A summary
  that fails is logged with `console.error` and shows
  `Failed to load the column summary.` in the menu; opening the menu again
  asks again.

The handle that `mountLargeTable` returns:

| Member | Use |
| --- | --- |
| `ready` | A `Promise` resolved with the `TableInfo` JSON once it is received; rejected when `infoUrl` fails. |
| `scrollToColumn(position, { highlight })` | Shows the column just right of the row numbers; the rows in view stay. With `highlight: true`, its header gets `dt-large-jump` for 1.5 seconds; a later highlight moves it and starts the time again. |
| `scrollToRow(row)` | Shows the row at the top; the columns in view stay. |
| `setExpressionFilter(text)` | Replaces the expression filter (`null` or a blank text removes it) and reads again from the top; see [Expression filter](filters.md#expression-filter). |
| `expressionFilter()` | The expression filter in use, or `null`. |
| `cancel()` | Aborts the read on its way, if any, and posts its cancel. |
| `destroy()` | Cancels, closes the column menu (cancelling the summary on its way), stops listening (events and `ResizeObserver`), and empties the element. |

Elements and classes of the large table:

| Selector | Element |
| --- | --- |
| `.dt-root.dt-large` | The element the application gave; `aria-busy="true"` while a read is on its way. |
| `.dt-large-status` | `role="status"`: `Failed to load rows.`, `Failed to load the table.`, or `Failed to apply the sort or filter.`; with `.dt-large-status-busy`, `Sorting…` or `Filtering…` and its `.dt-large-status-cancel` button; empty otherwise. |
| `.dt-large-scroll` | Scroll box (as high as `--dt-max-height` at most, focusable). |
| `.dt-large-spacer` | Size of the whole table (at most 8,000,000 pixels each way). |
| `.dt-large-grid` | The cells in view (`role="grid"`, `aria-rowcount` = rows + 1, `aria-colcount` = columns + 1), held in the box while it scrolls. |
| `.dt-large-row` | A line (`role="row"`, `aria-rowindex`: 1 for the header, the row's position + 2 for a row). |
| `.dt-large-head`, `.dt-large-corner`, `.dt-large-colhead` | Header line, its corner with the number of rows, and a column's header (`role="columnheader"`, `aria-colindex`: 1 for the corner, the column's position + 2; `data-column`: the column's position). |
| `.dt-large-name`, `.dt-large-type` | Column name and type in a header (the number and `rows` in the corner). |
| `.dt-large-index` | Row number (`role="rowheader"`, `aria-colindex="1"`). |
| `.dt-large-cell` | A value (`role="gridcell"`, `aria-colindex`), on one line with an ellipsis and its whole text in `title`. |
| `.dt-large-null`, `.dt-large-pending` | An empty cell of a missing value, and of a value not received yet. |
| `.dt-large-colhead.dt-large-jump` | The header of the column scrolled to with `highlight: true`, for 1.5 seconds (background `--dt-accent-soft`, a line of `--dt-accent` at its bottom). |
| `.dt-large-probe` | Hidden elements sized by the variables, which the script measures. |
| `.dt-large-colhead-name`, `.dt-large-menu-button` | The first line of a column's header: its name and the button opening its menu. |
| `.dt-large-menu` | The column menu (`popover`, `role="dialog"`, `aria-label="<name> menu"`), one per table. |
| `.dt-large-menu-section`, `.dt-large-menu-title`, `.dt-large-menu-name` | The menu's parts, the first with the column's name and type. The name is on one line, cut with `…`; a cut name is a button (`role="button"`, `title` of the whole name) that shows the whole name wrapped and folds it again (`aria-expanded`), by a click, Enter, or Space. |
| `.dt-large-stats-counts`, `.dt-large-stats-rows`, `.dt-large-stats-nulls` | `<rows> rows` and `<nulls> null`. |
| `.dt-large-stats-loading`, `.dt-large-stats-error` | `Loading…` (`role="status"`) and `Failed to load the column summary.` (`role="alert"`). |
| `.dt-large-histogram`, `.dt-large-bins`, `.dt-large-bin`, `.dt-large-bin-bar`, `.dt-large-ticks` | The histogram: an inline SVG (`role="img"`) of the bins, each with a `<title>` of its values and rows, and the smallest and largest value under it. |
| `.dt-large-histogram-room` | An unseen element (`aria-hidden="true"`) as high as a histogram, under `Loading…`. |
| `.dt-large-top-values`, `.dt-large-top-value`, `.dt-large-top-bar`, `.dt-large-top-label`, `.dt-large-count`, `.dt-large-top-others` | The most frequent values: a list of bars with the value and its rows, and the line of the others. |
| `.dt-large-out` | A bin or a value outside the filters (faded). |
| `.dt-large-colhead.dt-large-filtered` | The header of a filtered column (its name in `--dt-accent`). |
| `.dt-large-sort-icon` | The triangle of the sorted column, after its name. |
| `.dt-large-menu-sort`, `.dt-large-menu-item` | The sort group of a menu and its `▲ Asc` and `▼ Desc` buttons, joined in one row (`aria-pressed` on the sort in use). |
| `.dt-large-filter`, `.dt-large-filter-field`, `.dt-large-filter-label`, `.dt-large-filter-input` | The filter of a menu (a form) and its labelled inputs. |
| `.dt-large-choices`, `.dt-large-choice`, `.dt-large-choice-label`, `.dt-large-choice-value` | The values of a choice filter, each a checkbox with its rows (`.dt-large-count`). |
| `.dt-large-filter-nulls`, `.dt-large-filter-null` | The null filter's radio buttons. |
| `.dt-large-filter-buttons`, `.dt-large-filter-apply`, `.dt-large-filter-clear` | `Apply` and `Clear`. |

The large table looks like the htmx table through the same variables
(see [CSS variables](../styling.md#css-variables)):

- It uses the variables of that section for the same parts: `--dt-fg` and
  `--dt-muted` (values; the header, row numbers, the number of rows, and the
  texts of the column index), `--dt-border` (lines and box borders),
  `--dt-bg` (the scroll box and the search box), `--dt-header-bg` and
  `--dt-row-hover-bg`, `--dt-accent` and `--dt-accent-soft` (the header of
  the column scrolled to, the hovered bin, and the menu button),
  `--dt-danger` (errors), `--dt-radius`, `--dt-font`, `--dt-font-size`,
  `--dt-cell-padding`, `--dt-mono-font` (types), `--dt-col-width` (width of
  each column), `--dt-max-height` (height of the scroll box and of the
  column index's list), `--dt-menu-bg`, `--dt-menu-shadow`, and
  `--dt-menu-max-width` (the column menu), and `--dt-histogram-width`,
  `--dt-histogram-height`, `--dt-histogram-fg`, and
  `--dt-histogram-out-opacity` (the bars in the menu).
- `large_table.css` holds the defaults of these variables itself, with the
  values and selectors of `datatable.css` (light, dark by
  `prefers-color-scheme`, and `data-dt-theme`), so it needs no
  `datatable.css`, and the two files may come in either order.
  `tests/test_large_css.py` checks that the defaults match, and that colors
  are written only as `var(--dt-*)` outside the defaults.
- A page sets the variables on `.dt-root` itself (a rule such as
  `.dt-root { --dt-header-bg: ... }`), which changes both tables alike. A
  variable set on an ancestor does not reach them, since the defaults are
  declared on `.dt-root`. `data-dt-theme="light"` or `"dark"` works on the
  table's element or an ancestor and fixes the scheme.
- A page that is light only stays readable when the system is dark, as with
  the htmx table: while the dark scheme comes from `prefers-color-scheme` (no
  `data-dt-theme`), the texts outside the boxes (the table's status line, and
  the column index's count and error) take the page's own text color instead
  of `--dt-muted` and `--dt-danger`, and the placeholder of the index's search
  box takes `--dt-muted`.

Two variables are its own, with defaults on `:where(.dt-large,
.dt-large-column-index)`:

| Variable | Use |
| --- | --- |
| `--dt-large-row-height` | Height of a row (default `1.75rem`, about a row of the htmx table); the header is two rows high. A larger `--dt-cell-padding` or font needs a larger row. |
| `--dt-large-index-width` | Width of the row number column (default `7rem`). |

The script reads them in pixels before drawing and again when the
element's size changes.

# Browser behavior and events

What the table does in the browser: its controls, reloads, selection, what it remembers, and its events.

- Above the table, by the settings: the filter chips (`filter_chips`) on
  top, then a line (`.dt-toolbar`) with the search box, which fills the
  width left, and at its right end the `Columns`, `Pin columns`, and
  `Export` buttons (`.dt-toolbar-actions`).
  - `search`: a search box (`Search…`, named `Search`). Typing reloads the
    first page after 300 ms; the box keeps its text, focus, and caret across
    reloads (`hx-preserve`).
  - `column_chooser`: a `Columns` button opening a menu (a popover like the
    column menus) with a checkbox per column. Unchecking one hides its
    header and cells; the first column, which names the rows, is always
    shown. The hidden columns are kept in `localStorage` under
    `datatable:hidden-columns:<table_id>` (per browser and table id) and
    hidden again after every reload, before the rows are drawn, by a style
    sheet in the document head. Hidden columns still sort, filter, and are
    searched; the footer counts the shown columns. Without storage (a
    private window, for example) the choice lasts until the page is left.
  - `pin_toggle`: a `Pin columns` toggle button (`aria-pressed`, drawn as a
    switch) that pins the first column at the left, next to the checkbox
    column, while the table scrolls sideways (`position: sticky`,
    `.dt-pinned`); the header stays on top of them. The checkbox column of a
    selectable table stays at the left with or without the toggle. Pinning
    the first column is off until the toggle turns it on. Click, or Space /
    Enter on the focused button, switches it; it has no shortcut key of its
    own. The choice is kept in `localStorage` under
    `datatable:pinned-columns:<table_id>` (`true` or `false`; with
    `pin_preference`, under that table id instead, so that the table shares
    the choice of that table, and switching it updates every table in the page
    sharing the choice) and shown again
    after every reload (`data-dt-pinned` on the container, which the reloads
    keep, so the table does not jump). Without storage it lasts until the
    page is left, like the hidden columns. A table without the toggle pins
    only the checkbox column. Which columns are pinned is not configurable:
    the first column is the one naming the rows (such as the file name).
  - `filter_chips`: a chip per column filter in use, in column order:
    `name ~ "words"`, `lot ∈ {A, B}`, `temp ≥ 20` / `temp ≤ 30` /
    `20 ≤ temp ≤ 30` (both bounds are one chip), `lot is_null` /
    `lot is_not_null`. The column is named by its header. Its × button
    (named `Remove filter <chip>`) empties the search or bounds, unchecks the
    values, or sets the null filter back to Any, and reloads the first page.
    The search of the whole table has its box and no chip.
  - `export_url`: an `Export` button opening a menu (a popover like the
    column menus) with a `CSV` and a `Parquet` button for `Filtered rows`
    (every row matching the filters and the search, on all pages) and, in a
    selectable table, for `Selected rows` (every selected row, also those the
    filters hide), each with its row count; the buttons of rows without any
    are disabled, and the selected count follows the selection. A button
    posts the table's applied query (sort, search, and filters; not a draft
    in a column menu), the format, the rows, and the
    selection input's JSON array (one field, so the size of the selection is
    not bound by the limit on form fields) to `export_url` with `fetch`,
    and saves the answer under the name its `Content-Disposition` gives,
    then closes the menu. A failure shows `Export failed: <status>
    <reason>` (the JSON `detail` of the answer) in the menu, which stays
    open. The file holds the shown columns (`TableConfig.columns`, in display
    order, under their frame names; also those hidden by `Columns`, but not
    `title_column` or other frame columns) of those rows, in the table's sort
    order: a CSV in UTF-8 with a byte order mark (which Excel needs to read
    it as UTF-8), dates and datetimes in ISO 8601, and null as an empty
    field; or a Parquet file keeping the column types. It is named
    `<export_name>_<YYYYmmdd-HHMMSS>.csv` (or `.parquet`). Leave
    `export_url` unset where the rows need no export, such as a dialog
    choosing a few rows.
- Column widths (every table): the table has a fixed layout
  (`table-layout: fixed`), so the widths do not follow the values. Every
  column but the checkbox column (`--dt-check-width`) starts at
  `--dt-col-width`. A value (or a column name) wider than its column ends in
  `…`; with the pointer on it, its tooltip (`title`) shows it whole, except
  where the cell has the tooltip of `title_column`.
  - A thin line in the row lines' color (`--dt-border`) always separates
    the columns, in the header and the body; the last shown column has none
    (the table's box is its edge), and it is not doubled at the checkbox
    column or the pinned columns.
  - The right edge of each header is a handle (`[data-dt-resize]`, a
    focusable `separator` named `Resize column <label>`): on hover it shows
    the `col-resize` cursor; the column's line stays as it is on hover, on
    focus, and while dragged. Dragging it resizes the
    column, live while dragging; double-clicking it fits the column to its
    header (name and marks, type, histogram) and the values of the rows shown
    on the page; ←/→ while it is focused narrow or widen the column by 10 px.
    None of these opens the column menu, sorts, or selects a row.
  - A column is never narrower than `--dt-col-min-width` (by default the
    histogram's width plus the cell's left and right padding), and the
    handle never makes it narrower than `--dt-histogram-width` plus the
    cell's padding whatever the variable says, so the histogram and the
    column name's button (with its marks) stay in view; a narrow column
    shortens the name with `…`. The histograms keep their width
    (`--dt-histogram-width`) whatever the column's.
  - The widths set are kept in `localStorage` under
    `datatable:column-widths:<table_id>` (a JSON object of pixels by column
    name) and applied again after every reload (paging, filtering, sorting)
    before the rows are drawn, by a style sheet in the document head, like
    the hidden columns; without storage they last until the page is left.
  - `column_chooser` adds `Reset column widths` at the bottom of the
    `Columns` menu: it returns every column to `--dt-col-width` and forgets
    the widths. It is disabled while no column has a width of its own.
  - A resized pinned column stays pinned in place: the first column still
    starts after the checkbox column, and the columns right of it move with
    its width.
- Each header shows the column name, the sort mark (▲ / ▼), a funnel mark
  while a filter (values, bounds, search, or null filter) uses the column,
  and the column type under the name (`dtype_label`: polars' short names such
  as `str`, `cat`, `i64`, `f64`, `datetime[μs]`).
- `histograms`: under the type, the distribution of the column over every
  row of the frame (`count_histograms`), counted on the server and drawn
  without a script, so its shape stays the same while the filters change
  and reads as a base. Turn it off when every row of the frame is not a
  meaningful base (a table of rows the user chose, for example).
  - Integer (up to 64 bits), float, date, and datetime columns: an inline
    SVG histogram with the smallest and largest value under it. Integers,
    dates, and datetimes are binned by their integer value (a datetime in its
    time unit): one bin per value when the range has at most 20 values,
    otherwise at most 20 bins of `ceil(values / 20)` values. Floats get 20
    bins of equal width, half open but the last (one bin when every value is
    the same); NaN and infinite values are not counted. Bins that do not
    overlap the lower and upper bounds in use are faded (`dt-out`). Each bin's
    tooltip gives its first and last value and rows (`2 – 3: 4 rows`).
  - Categorical, enum, and boolean columns: the five most frequent values
    (ties by value) with bars as long as their rows relative to the first,
    and `Others` with the rows of the other values. Values not checked in
    the column's filter are faded. The search of a `"choice"` column fades
    nothing.
  - Nulls are not counted (the null filter shows them); a column without a
    non-null value, or of another type (text, for example), has none.
- Clicking the column name (or Enter / Space on it) opens the column menu,
  a popover (`popover`, `popovertarget`) holding the column's controls:
  sort (Asc, Desc, and, for a numeric column, an `Abs` checkbox), the filter (search, search above values
  with their counts, or lower and upper bounds), the null filter (a
  segmented control of the Any, Is null, and Is not null buttons, the chosen
  one `aria-pressed="true"`, with the null count; the choice is kept in the
  hidden query input `null__<column>`), "Copy column name" (the frame's
  column name), and under a column with filters the icon buttons `Apply` (a
  blue ✓, named `Apply filters`), `Cancel` (a gray ×), and `Clear` (a red
  trash can, named `Clear the filters of this column`), without a border or
  a background, each named by its `aria-label` and `title`. The buttons of a
  menu are a tenth lower than the page's. A click outside or Escape closes it and returns
  the focus to the column name; Tab moves from the name into the menu. The
  popover is in the top layer, so neither the scroll box nor a `<dialog>`
  clips it; `datatable.js` places it under the column name (above it, or
  shifted, when there is no room) and keeps it there while the page
  scrolls.
- The filters of a column menu (search, values, bounds, null filter) are a
  draft until applied: changing them reloads nothing.
  - While the draft differs from the applied filters, `Apply` is enabled
    (`data-dt-dirty` on the menu) and the menu shows `Unapplied changes`
    (a `status`) beside the buttons; otherwise `Apply` is disabled. A
    disabled button is faded.
  - `Apply`, or Enter in the search or a bound, reloads the first page once
    with the draft and closes the menu.
  - `Cancel`, Escape, a click outside, or opening another menu drops the
    draft and closes the menu; reopened, it shows the applied filters.
  - `Clear` removes every filter of the column (values, bounds, search, and
    null filter), reloads the first page, and closes the menu. It is
    disabled while the column has no filter applied.
  - A reload while a menu holds a draft (the search box or a page button
    reached with Tab, or a trigger of the page) sends the applied filters;
    the menu stays open with its draft, the focus (and caret) where they
    were. The header checkbox and the export use the applied filters too;
    a chip's × (reached with Tab) closes the menu, dropping the draft, and
    removes the applied filter.
- Sorting (Asc, Desc) and copying the name take effect at once
  and close the menu; Asc and Desc show the new sort mark and the pressed
  button before the rows arrive. There is no button back to the default
  order. While `Abs` is checked, Asc and Desc sort by the absolute values
  (`abs`); the box shows whether the column is sorted so. Checking or
  unchecking it on the sorted column sorts it again in the same direction
  and closes the menu; on another column it waits for Asc or Desc. The
  paging, the reloads, and the export keep the absolute sort, like the
  sort and its order. Outside the column menus, the search box of the whole
  table (after 300 ms), a chip's ×, and the `Columns` menu also take effect
  without Apply. Sorting or filtering returns to the first page. Reloads trigger
  `dt-reload` on the container.
- A reload of the table's own (`dt-reload`: sorting, filtering, paging, the
  search box, a chip, the rows per page) swaps only the parts of the fragment
  that change, marked `data-dt-part` (the rows, the footer, the matching
  keys, the sort and filter marks, the histograms, the sort buttons and
  `Clear` of the menus, the filtered count of `Export`, the chips, the limit
  notice, and the hidden sort / order / abs / page inputs), and the `aria-sort` of
  the headers. `datatable.js` swaps them itself from the response, so htmx
  neither cleans up nor processes the old and new rows, and the toolbar, the
  menus (an open one keeps its draft and focus), and the header cells stay.
  A focused control of a swapped part (a page button, for example) is
  focused again in the new part. The new rows show from the top of the
  scroll box (the sideways scroll stays); after a change of the rows per
  page, the row that began the page shown is at the top, under the header.
  These reloads ask for the parts only (`parts=1`), so the toolbar and the
  column menus (with every value of the `"choice"` filters) are neither
  drawn on the server nor sent and parsed again. A response whose parts do
  not fit the table (columns changed since) loads the whole fragment instead
  (`dt-refresh` on the container). A reload triggered by the page
  (`triggers`, such as a catalog update) swaps the whole fragment with htmx.
- The applied query (sort, order, absolute sort, page, rows per page, search,
  and filters) is kept in `sessionStorage` under
  `datatable:query:<path>#<table_id>` (per tab, page path, and table id)
  after each request of the table succeeds, with the columns of
  `TableConfig.query_columns` (`data-dt-query-columns`). A table shows the
  kept query again when the page is opened anew in that tab: a container
  that loads its first fragment (`load`, `intersect once`) asks for it at
  once, and a table drawn with the page loads it with `dt-refresh` (on
  `DOMContentLoaded`, before the page's scripts run on `pageshow`, or on
  `htmx:load` for a table put in the page later), or, while it sits in a
  `[hidden]` element, with its first whole load. While the columns differ
  from the kept ones, only the rows per page and the search are asked for. A
  failed request of the kept query forgets it and loads the table again
  with its applied query. Without storage the query lasts until the page is
  left.
- A table drawn with the page (the container called with its first
  fragment) gets the remembered hidden columns, pinning, and column widths
  and shows the selection as soon as `datatable.js` runs, and one that htmx
  puts in the page later on its `htmx:load`, as a whole swap does.
- While a reload is pending, the container has `aria-busy="true"` (set
  already in the click or key that reloads it) and `htmx-request`: after 0.1 s the rows fade and a spinner turns over the
  table, which keeps its height. Before the first fragment arrives, the
  spinner turns beside the container's "Loading…" (`.dt-loading`) instead.
  Both end with the request, also when it fails or is aborted.
  The spinner makes one turn in `--dt-spin-duration` (0.8 s); with
  `prefers-reduced-motion: reduce` it turns more slowly (1.6 s) instead of
  stopping, since a still spinner looks like a hung page.
- The values of a choice filter sit in a `<div>` (`.dt-choice-list`)
  inside the menu's `<fieldset class="dt-choices">`, not directly in it:
  Chrome parses a `<fieldset>` with many children in time quadratic in
  their number (20,000 values took 11 s; in a `<div>`, 0.1 s).
- Under the table, the footer shows "N rows, M columns" (the rows matching
  the filters and the shown columns), for a selectable table the selection
  count ("k selected", or "k / max selected" with `max_selected`) and Clear
  (which clears the whole selection, on every page and filter), "a–b of N",
  and with several pages the page controls: first, previous, next, and last
  page buttons around a page number input. Enter or leaving the input goes
  to the typed page (kept between 1 and the last page); a blank or invalid
  value puts the current page back. The number of rows per page is
  `page_size`; with `page_sizes`, `Rows per page` (a `select`) after the page
  controls chooses it among `page_size_choices` and reloads the page holding
  the first row shown. The choice is kept with the query (see above).
- The selection of a selectable table spans pages and filters. It is a JSON
  array in the hidden input `#<table_id>-selection` (named `selection_name`),
  outside the reloaded fragment, so a form or `hx-include` can send it as one
  field. Keys are the key column cast to polars `String` (`key_text`) for the
  row checkboxes, the header checkbox, and the selection alike, so keys of any
  type match; give the initial selection in the same form. A table without
  selection does not cast its keys (`data-dt-key` is `str()` of the value).
  A table without selection may leave out `key`; its rows then have no
  `data-dt-key`.
  The header checkbox selects or clears every row matching the applied
  filters (not a draft in a column menu) and shows all / some / none. A
  click anywhere in its cell toggles it once; while it is disabled (past the
  limit, or a locked table) a click in the cell does nothing.
- A click anywhere on a row toggles its checkbox, once (a click on the
  checkbox itself is not counted twice). Clicks on a link or another control
  in the row (`a`, `button`, `input`, `select`, `textarea`, `label`,
  `summary`, `[contenteditable]`, `[tabindex]`) and the end of a drag that
  selects text change nothing, and neither does a click on a row whose
  checkbox is disabled (every row of a locked table, and the unselected
  rows at the limit). A row that a click changes shows a pointer cursor; a
  selected row has its own background.
- Shift + click on a row or on its checkbox selects (or clears, following
  the clicked row's new state) every row shown from the row clicked before
  to this one. The range counts the rows of the current page in their shown
  order; when the row clicked before is not on it (after paging or
  filtering), only the clicked row changes. Shift + click does not select
  the text between the clicks.
- `max_selected` (a positive integer, on a selectable table only) limits the
  selection. When it is reached, the checkboxes of the unselected rows are
  disabled (selected rows can still be cleared) and the notice
  `[data-dt-limit]` above the table says so; both hold after paging,
  filtering, and sorting. The header checkbox is disabled while selecting
  every matching row would pass the limit; when they all fit, or when they
  are all selected (to clear them), it works as without a limit. A Shift +
  click range that would pass the limit changes nothing, and the row clicked
  before stays the start of the next range. An initial selection past the
  limit is kept and can only be reduced. One function in `datatable.js`
  (`canChange`) decides whether a change of the selection is allowed (row,
  range, header checkbox, and Clear), for a locked table too.
- Each change of the selection dispatches `datatable:selection-change` on the
  container. It bubbles; `event.detail.keys` holds the selected keys and
  `event.detail.max` the limit (`null` without one). The footer already
  shows the count, so a page needs the event only to act on the selection.
- A page that sets the selection input itself dispatches
  `datatable:selection-sync` on the container, and the checkboxes show the
  selection again.

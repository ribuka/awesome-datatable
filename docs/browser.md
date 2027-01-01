# Browser behavior and events

What the table does in the browser: its controls, reloads, selection, what it remembers, and its events.

## Toolbar

- Each control below shows by its setting of `TableConfig`.
- The filter chips are on top, above the line (`.dt-toolbar`) of the other controls.
- The search box fills the width left in that line.
- The `Columns`, `Pin columns`, and `Export` buttons (`.dt-toolbar-actions`) are at its right end.

### Search box

- Setting: `search`.
- The box shows `Search…` and is named `Search`.
- Typing reloads the first page after 300 ms.
- The box keeps its text, focus, and caret across reloads (`hx-preserve`).

### Columns menu

- Setting: `column_chooser`.
- The `Columns` button opens a menu (a popover like the column menus) with a checkbox per column.
- Unchecking a column hides its header and cells.
- The first column, which names the rows, is always shown.
- Hidden columns still sort, filter, and are searched.
- The footer counts the shown columns.
- `Reset column widths`, at the bottom of the menu, forgets the widths set and returns every column to its starting width (see [Column widths](#column-widths)).
- `Reset column widths` is disabled while no column has a width of its own.

### Pin columns

- Setting: `pin_toggle`.
- The `Pin columns` toggle button (`aria-pressed`) is drawn as a switch.
- It pins the first column at the left, next to the checkbox column, while the table scrolls sideways (`position: sticky`, `.dt-pinned`).
- The header stays on top of the pinned cells.
- Click, or Space / Enter on the focused button, switches it.
- The toggle has no shortcut key of its own.
- The checkbox column of a selectable table stays at the left with or without the toggle.
- A table without the toggle pins only the checkbox column.
- Which columns are pinned is not configurable: the first column is the one naming the rows (such as the file name).
- With `pin_preference`, the table shares the choice of the table with that id.
  - Switching it updates every table in the page sharing the choice.

### Filter chips

- Setting: `filter_chips`.
- There is a chip per column filter in use, in column order.
- A chip names the column by its header and shows the filter:
  - Search: `name ~ "words"`.
  - Values: `lot ∈ {A, B}`.
  - Bounds: `temp ≥ 20`, `temp ≤ 30`, or `20 ≤ temp ≤ 30` (both bounds are one chip).
  - Null filter: `lot is_null` or `lot is_not_null`.
- The × button of a chip (named `Remove filter <chip>`) removes the filter and reloads the first page.
  - It empties the search or bounds, unchecks the values, or sets the null filter back to Any.
- The search of the whole table has its box and no chip.

### Export

- Setting: `export_url`.
- The `Export` button opens a menu (a popover like the column menus).
- Leave `export_url` unset where the rows need no export, such as a dialog choosing a few rows.
- The menu has a `CSV` and a `Parquet` button for each group of rows, with the row count of the group:
  - `Filtered rows`: every row matching the filters and the search, on all pages.
  - `Selected rows` (in a selectable table): every selected row, also those the filters hide.
- The buttons of a group without rows are disabled.
- The selected count follows the selection.
- A button posts these to `export_url` with `fetch`:
  - the table's applied query (sort, search, and filters; not a draft in a column menu);
  - the format and the rows;
  - the selection input's JSON array: one field, so the limit on form fields does not bound the size of the selection.
- The answer is saved under the name its `Content-Disposition` gives, and the menu closes.
- A failure shows `Export failed: <status> <reason>` (the JSON `detail` of the answer) in the menu, which stays open.
- The file holds the rows in the table's sort order.
- Its columns are `TableConfig.columns`, in display order, under their frame names.
  - Columns hidden by `Columns` are included.
  - `title_column` and other frame columns are not.
- CSV: UTF-8 with a byte order mark (which Excel needs to read it as UTF-8).
  - Dates and datetimes are in ISO 8601.
  - Null is an empty field.
- Parquet: keeps the column types.
- The file is named `<export_name>_<YYYYmmdd-HHMMSS>.csv` (or `.parquet`).

## Column widths

- Every table has a fixed layout (`table-layout: fixed`), so the widths do not follow the values.
- The checkbox column is always `--dt-check-width` wide.
- Every other column starts at `--dt-col-width`, or at `--dt-col-min-width` when that is larger.
- A value or a column name wider than its column ends in `…`.
  - With the pointer on it, its tooltip (`title`) shows it whole, except where the cell has the tooltip of `title_column`.
- A thin line in the row lines' color (`--dt-border`) always separates the columns, in the header and the body.
  - The last shown column has none: the table's box is its edge.
  - The line is not doubled at the checkbox column or the pinned columns.
- The right edge of each header is a handle (`[data-dt-resize]`), a focusable `separator` named `Resize column <label>`:
  - Dragging it resizes the column, live while dragging.
  - Double-clicking it fits the column to its header (name and marks, type, histogram) and the values of the rows shown on the page.
  - ←/→ while it is focused narrow or widen the column by 10 px.
  - None of these opens the column menu, sorts, or selects a row.
  - On hover it shows the `col-resize` cursor.
  - The column's line stays as it is on hover, on focus, and while dragged.
- A column other than the checkbox column is never narrower than `--dt-col-min-width`, by default the histogram's width plus the cell's left and right padding.
- Whatever that variable says, the handle never makes a column narrower than `--dt-histogram-width` plus the cell's padding.
  - So the histogram and the column name's button (with its marks) stay in view.
- A narrow column shortens the name with `…`.
- The histograms keep their width (`--dt-histogram-width`) whatever the column's.
- A resized pinned column stays pinned in place.
  - The first column still starts after the checkbox column, and the columns right of it move with its width.

## Column headers

- Each header shows:
  - the column name;
  - the sort mark (▲ / ▼);
  - a funnel mark while a filter (values, bounds, search, or null filter) uses the column;
  - the column type under the name (`dtype_label`: polars' short names such as `str`, `cat`, `i64`, `f64`, `datetime[μs]`).

### Histograms

- Setting: `histograms`.
- The distribution of the column over every row of the frame (`count_histograms`) is under the type.
- Its shape stays the same while the filters change, so it reads as a base.
- Turn it off when every row of the frame is not a meaningful base (a table of rows the user chose, for example).
- Integer (up to 64 bits), float, date, and datetime columns: a histogram with the smallest and largest value under it.
  - Integers, dates, and datetimes are binned by their integer value (a datetime in its time unit).
  - They get one bin per value when the range has at most 20 values, otherwise at most 20 bins of `ceil(values / 20)` values.
  - Floats get 20 bins of equal width, half open but the last (one bin when every value is the same).
  - NaN and infinite values are not counted.
  - Bins that do not overlap the lower and upper bounds in use are faded (`dt-out`).
  - Each bin's tooltip gives its first and last value and rows (`2 – 3: 4 rows`).
- Categorical, enum, and boolean columns: the five most frequent values (ties by value), and `Others` with the rows of the other values.
  - The bars are as long as their rows relative to the first.
  - Values not checked in the column's filter are faded.
  - The search of a `"choice"` column fades nothing.
- Nulls are not counted (the null filter shows them).
- A column without a non-null value, or of another type (text, for example), has none.

## Column menu

- Clicking the column name (or Enter / Space on it) opens the column menu, a popover (`popover`, `popovertarget`).
- A click outside or Escape closes it and returns the focus to the column name.
- Tab moves from the name into the menu.
- The menu is under the column name (above it, or shifted, when there is no room) and stays there while the page scrolls.
- It holds the column's controls:
  - The sort: Asc, Desc, and, for a numeric column, an `Abs` checkbox.
  - The filter: a search, a search above values with their counts, or lower and upper bounds.
  - The null filter: a segmented control of the Any, Is null, and Is not null buttons, with the null count.
  - "Copy column name": copies the frame's column name.
  - `Apply`, `Cancel`, and `Clear`, under a column with filters.
- The chosen button of the null filter has `aria-pressed="true"`.
- `Apply` (a blue ✓, named `Apply filters`), `Cancel` (a gray ×), and `Clear` (a red trash can) are icon buttons.
  - `Clear` is named `Clear the filters of this column`.
  - They have no border or background.
  - Each is named by its `aria-label` and `title`.
- The buttons of a menu are a tenth lower than the page's.

### Draft filters

- The filters of a column menu (search, values, bounds, null filter) are a draft until applied: changing them reloads nothing.
- While the draft differs from the applied filters, `Apply` is enabled (`data-dt-dirty` on the menu).
  - The menu then shows `Unapplied changes` (a `status`) beside the buttons.
- Otherwise `Apply` is disabled.
- A disabled button is faded.
- `Apply`, or Enter in the search or a bound, reloads the first page once with the draft and closes the menu.
- `Cancel`, Escape, a click outside, or opening another menu drops the draft and closes the menu.
  - Reopened, the menu shows the applied filters.
- `Clear` removes every filter of the column (values, bounds, search, and null filter), reloads the first page, and closes the menu.
  - It is disabled while the column has no filter applied.
- A reload while a menu holds a draft sends the applied filters.
  - Such a reload comes from the search box or a page button reached with Tab, or from a trigger of the page.
  - The menu stays open with its draft, the focus (and caret) where they were.
- The header checkbox and the export use the applied filters too.
- A chip's × (reached with Tab) closes the menu, dropping the draft, and removes the applied filter.

### Sorting

- Asc, Desc, and copying the name take effect at once and close the menu.
- Asc and Desc show the new sort mark and the pressed button before the rows arrive.
- There is no button back to the default order.
- While `Abs` is checked, Asc and Desc sort by the absolute values (`abs`).
  - The box shows whether the column is sorted so.
  - Checking or unchecking it on the sorted column sorts it again in the same direction and closes the menu.
  - On another column it waits for Asc or Desc.
  - The paging, the reloads, and the export keep the absolute sort, like the sort and its order.

## Reloads

- Sorting or filtering returns to the first page.
- Outside the column menus, the search box of the whole table, a chip's ×, and the `Columns` menu also take effect without Apply.
- A reload of the table's own swaps only the parts that change: the toolbar, the menus, and the header cells stay.
  - These reloads are sorting, filtering, paging, the search box, a chip, and the rows per page.
  - An open menu keeps its draft and focus.
  - A focused control of a swapped part (a page button, for example) is focused again in the new part.
  - The new rows show from the top of the scroll box (the sideways scroll stays).
  - After a change of the rows per page, the row that began the page shown is at the top, under the header.
- A reload triggered by the page (`triggers`, such as a catalog update) swaps the whole fragment with htmx.
- While a reload is pending, the container has `aria-busy="true"` and `htmx-request`.
  - `aria-busy` is set already in the click or key that reloads it.
  - After 0.1 s the rows fade and a spinner turns over the table, which keeps its height.
  - Before the first fragment arrives, the spinner turns beside the container's "Loading…" (`.dt-loading`) instead.
  - Both end with the request, also when it fails or is aborted.
- The spinner makes one turn in `--dt-spin-duration` (0.8 s).
  - With `prefers-reduced-motion: reduce` it turns more slowly (1.6 s) instead of stopping, since a still spinner looks like a hung page.
- A table shows its kept query again when the page is opened anew in the same tab.
  - While the columns differ from the kept ones, only the rows per page and the search are asked for.
  - A failed request of the kept query forgets it and loads the table again with its applied query.

## Footer and paging

- The footer, under the table, shows "N rows, M columns": the rows matching the filters and the shown columns.
- For a selectable table it shows the selection count ("k selected", or "k / max selected" with `max_selected`) and Clear.
  - Clear clears the whole selection, on every page and filter.
- It shows "a–b of N".
- With several pages it shows the page controls: first, previous, next, and last page buttons around a page number input.
  - Enter or leaving the input goes to the typed page (kept between 1 and the last page).
  - A blank or invalid value puts the current page back.
- The number of rows per page is `page_size`.
- With `page_sizes`, `Rows per page` (a `select`) after the page controls chooses it among `page_size_choices`.
  - It reloads the page holding the first row shown.
  - The choice is kept with the query (see [What the browser remembers](#what-the-browser-remembers)).

## Selection

- The selection of a selectable table spans pages and filters.
- It is a JSON array in the hidden input `#<table_id>-selection` (named `selection_name`).
  - The input is outside the reloaded fragment, so a form or `hx-include` can send it as one field.
- Keys are the key column cast to polars `String` (`key_text`).
  - The row checkboxes, the header checkbox, and the selection all use them, so keys of any type match.
  - Give the initial selection in the same form.
- A table without selection does not cast its keys (`data-dt-key` is `str()` of the value).
  - It may leave out `key`; its rows then have no `data-dt-key`.
- The header checkbox selects or clears every row matching the applied filters (not a draft in a column menu).
  - It shows all / some / none.
  - A click anywhere in its cell toggles it once.
  - While it is disabled (past the limit, or a locked table) a click in the cell does nothing.
- A click anywhere on a row toggles its checkbox, once (a click on the checkbox itself is not counted twice).
- These clicks change nothing:
  - on a link or another control in the row: `a`, `button`, `input`, `select`, `textarea`, `label`, `summary`, `[contenteditable]`, `[tabindex]`;
  - the end of a drag that selects text;
  - on a row whose checkbox is disabled (every row of a locked table, and the unselected rows at the limit).
- A row that a click changes shows a pointer cursor.
- A selected row has its own background.
- Shift + click on a row or on its checkbox selects every row shown from the row clicked before to this one.
  - It clears them instead when the clicked row's new state is cleared.
  - The range counts the rows of the current page in their shown order.
  - When the row clicked before is not on the page (after paging or filtering), only the clicked row changes.
  - Shift + click does not select the text between the clicks.
- `max_selected` (a positive integer, on a selectable table only) limits the selection.
  - At the limit, the checkboxes of the unselected rows are disabled (selected rows can still be cleared).
  - At the limit, the notice `[data-dt-limit]` above the table says so.
  - Both hold after paging, filtering, and sorting.
  - The header checkbox is disabled while selecting every matching row would pass the limit.
  - When they all fit, or when they are all selected (to clear them), the header checkbox works as without a limit.
  - A Shift + click range that would pass the limit changes nothing, and the row clicked before stays the start of the next range.
  - An initial selection past the limit is kept and can only be reduced.

## What the browser remembers

| What | Storage | Key | With nothing kept yet | Without storage |
| --- | --- | --- | --- | --- |
| Hidden columns (`column_chooser`) | `localStorage`: per browser and table id | `datatable:hidden-columns:<table_id>` | Every column is shown | Lasts until the page is left (in a private window, for example) |
| Pinning of the first column (`pin_toggle`), `true` or `false` | `localStorage`: per browser and table id | `datatable:pinned-columns:<table_id>`; with `pin_preference`, under that table id instead | Off, until the toggle turns it on | Lasts until the page is left |
| Column widths, a JSON object of pixels by column name | `localStorage`: per browser and table id | `datatable:column-widths:<table_id>` | The starting widths (see [Column widths](#column-widths)) | Last until the page is left |
| Applied query: sort, order, absolute sort, page, rows per page, search, and filters | `sessionStorage`: per tab, page path, and table id | `datatable:query:<path>#<table_id>` | The query the table is first drawn with | Lasts until the page is left |

- The hidden columns and the widths are applied again after every reload (paging, filtering, sorting), before the rows are drawn.
- The pinning stays across the reloads.

## Events

| Event | Dispatched by | Meaning |
| --- | --- | --- |
| `datatable:selection-change` | The table, on the container; it bubbles | The selection changed. `event.detail.keys` holds the selected keys and `event.detail.max` the limit (`null` without one). |
| `datatable:selection-sync` | The page, on the container (bubbling), after it sets the selection input itself | The checkboxes show the selection again. |
| `datatable:refresh` | The page, on the container (bubbling), after it changes the inputs of `extra_inputs` | The table loads its rows again; see step 6 of [Use](usage.md#use). |

- The container is the element of the table whose `id` is `table_id`.
- The footer already shows the selection count, so a page needs `datatable:selection-change` only to act on the selection.

## Implementation notes

- The hidden columns and the column widths are applied by a style sheet in the document head.
- The pinning is `data-dt-pinned` on the container, which the reloads keep, so the table does not jump.
- The histograms are counted on the server and drawn without a script, as inline SVG for the binned columns.
- The choice of the null filter is kept in the hidden query input `null__<column>`.
- A menu is in the top layer, so neither the scroll box nor a `<dialog>` clips it.
- `datatable.js` places the menus.
- The values of a choice filter sit in a `<div>` (`.dt-choice-list`) inside the menu's `<fieldset class="dt-choices">`, not directly in it.
  - Chrome parses a `<fieldset>` with many children in time quadratic in their number.
  - 20,000 values took 11 s; in a `<div>`, 0.1 s.
- A reload of the table's own triggers `dt-reload` on the container and swaps the parts marked `data-dt-part`:
  - the rows, the footer, the matching keys, the chips, and the limit notice;
  - the sort and filter marks and the histograms;
  - the sort buttons and `Clear` of the menus, and the filtered count of `Export`;
  - the hidden sort / order / abs / page inputs.
- It also updates the `aria-sort` of the headers.
- `datatable.js` swaps the parts itself from the response, so htmx neither cleans up nor processes the old and new rows.
- These reloads ask for the parts only (`parts=1`).
  - So the toolbar and the column menus (with every value of the `"choice"` filters) are neither drawn on the server nor sent and parsed again.
- A response whose parts do not fit the table (columns changed since) loads the whole fragment instead (`dt-refresh` on the container).
- The applied query is kept after each request of the table succeeds, with the columns of `TableConfig.query_columns` (`data-dt-query-columns`).
- How a table asks for its kept query:
  - A container that loads its first fragment (`load`, `intersect once`) asks for it at once.
  - A table drawn with the page loads it with `dt-refresh`, on `DOMContentLoaded`, before the page's scripts run on `pageshow`.
  - A table put in the page later loads it with `dt-refresh` on `htmx:load`.
  - A table drawn with the page or put in it later that sits in a `[hidden]` element loads it with its first whole load instead.
- On its first `htmx:load`, a table already holding a fragment gets the remembered hidden columns, pinning, and column widths, and shows the selection.
  - For a table drawn with the page (the container called with its first fragment), htmx sends the event once the page is loaded.
  - For one that htmx puts in the page later, htmx sends it then.
  - A container still loading its first fragment gets them when that fragment is swapped in, as with any whole swap.
- One function in `datatable.js` (`canChange`) decides whether a change of the selection is allowed.
  - It covers a row, a range, the header checkbox, and Clear, for a locked table too.

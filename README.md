<img src="assets/logo.png" width="96" height="96" alt="awesome-datatable logo">

# awesome-datatable

A table of a polars `DataFrame` / `LazyFrame` that is filtered, sorted, and
paged on the server and shown with htmx.

- The package (`awesome_datatable`) imports only the standard library,
  polars, and Jinja2 (`tests/test_table_imports.py` checks this). It does not
  depend on a web framework, so any application that renders Jinja2
  templates can use it.
- In the browser it needs htmx (any 2.x) and `datatable.js` / `datatable.css`
  (the `assets` macro loads them).
- It loads no external resource: no script, stylesheet, font, icon, or image
  from a CDN or any other URL, so the tables work without a network. Its
  icons are inline SVG in the templates (drawn in `currentColor`); an icon or
  file added later is inline SVG or a file shipped in `static/`
  (`tests/test_no_external_resources.py` checks the `src` / `href`
  attributes, CSS `url(...)` and `@import`, and JS `import` and `fetch`).
- The examples below use FastAPI; any framework that serves static files
  and renders Jinja2 templates works the same way.
- The same distribution also holds `awesome_datatable_large`, a separate
  component for tables of tens of millions of rows and tens of thousands of
  columns, read in ranges as JSON (see [Large tables](#large-tables)).

Update this document whenever the component gains a feature.

## Install

```sh
uv add "awesome-datatable @ git+https://github.com/ribuka/awesome-datatable.git"
```

## Development

```sh
uv sync
uv run -m ruff check .
uv run -m ty check
uv run -m pytest
uv run -m pytest -m e2e -n logical   # browser tests (needs Chrome)
```

CI runs all of them on every pull request to `main`; the browser tests run in
a job of their own (`e2e`).

Besides its default rules, ruff checks import order (`I`), pyupgrade (`UP`),
bugbear (`B`), NumPy-style docstrings (`D`), type hints (`ANN`), the
complexity of functions (`C901`, `PLR0912`, `PLR0915`: a complexity of 10, 12
branches, 50 statements), stale `noqa` marks (`RUF100`), unused arguments
(`ARG`, not in tests), and the `SIM`, `C4`, `RET`, and `PIE` rules, as set in
`[tool.ruff.lint]` of `pyproject.toml` (`tests/test_lint_config.py`). Functions
that were over the complexity limits before they were checked carry
`# noqa: <codes>` on their `def` line.

ty checks the types with every rule on by default except the ones turned off
in `[tool.ty.rules]` of `pyproject.toml`, and in `[[tool.ty.overrides]]` for
`benchmarks/`. A warning fails the check too.

The template tests render the macros with a bare Jinja2 environment (the
`render` and `fragment` fixtures of `tests/conftest.py`) and read the HTML
as an element tree built with the standard library's `html.parser`
(`tests/html_tree.py`), picking elements with simple CSS selectors such as
`div[data-dt-menu="group"] input[data-dt-null-value]` instead of matching
the markup with regular expressions. The tree also fails a test whose HTML
leaves an element open or closes the wrong one.

The browser tests (`tests/e2e/`, marked `e2e`, left out of a plain
`uv run -m pytest`) drive the installed Chrome with Playwright through
`datatable.js` and `datatable.css`. They use a demo app only for the tests
(`tests/e2e/demo_app.py`, Starlette): one page with a table of three files
and seven columns, its fragment and export routes, and htmx bundled in
`tests/e2e/demo_static/`. A test changes fields of the table's settings with
the `table_config` marker, such as
`@pytest.mark.table_config(page_size=2, max_selected=2)`. The development
dependencies (Starlette, uvicorn, Playwright, pytest-playwright,
pytest-xdist) are not dependencies of the package. Without Chrome installed,
run `uv run -m playwright install chrome` first.

## Layout

The paths are under `src/awesome_datatable/`.

| Path | Contents |
| --- | --- |
| `config.py` | `TableConfig` and `ColumnConfig`: what the application decides; `TableConfig.parameter` and `TableConfig.parameter_names` name the table's query parameters (`<table_id>.<name>`); `TableConfig.choice_columns` names the columns with a `"choice"` filter. |
| `state.py` | `TableState` and `parse_state`: query parameters → table state; `parse_bound` (the text of a range bound → an `int`, `float`, or `datetime`, keeping integers exact), which reads bounds without `ColumnConfig`. |
| `query.py` | `apply_state`: table state + frame (+ its `TableSummary`) → `TableView` (rows of one page, the page and its size, matching keys, choices, counts, column types, filter chips, histograms); `matching_rows` (the filtered and sorted rows that the view and the export share), `filter_expression`, `search_columns`, and `search_terms`; `filter_condition`, the filters of `filter_expression` with the searched columns given instead of `TableConfig`, so that a table without `TableConfig` filters with the same meaning. A `LazyFrame` is collected only for the page's rows and for the matching keys (or their count). |
| `summary.py` | `TableSummary` and `summarize_table`: what the table shows over every row of the frame, whatever the state (column types, choices taken from the counts, counts, histograms), made once per frame; the frame is collected once for the counts and, with histograms, twice more. |
| `export.py` | `parse_export`: form fields → `ExportRequest`; `export_file`: the filtered or selected rows as an `ExportFile` (CSV or Parquet, its name and download headers); `export_rows`, `file_content`, `export_filename`, `parse_selection`. |
| `bounds.py` | `bound_condition`: a column compared with a lower or upper bound, exactly for integers. |
| `dtypes.py` | The tables of the polars types, in one place: `INTEGER_BITS` and `integer_range` (the width and range of each integer type, for `bounds.py`), `UNSIGNED_TYPES` (the unsigned type of each signed one, for the absolute sort in `query.py`), `SHORT_TYPE_NAMES` (the type names under the column names, for `formatting.py`), and `physical_type` (the integer type of a date or datetime, for `histograms.py`). |
| `histograms.py` | `count_histograms`: the distribution of each column under its name (`Histogram` of bins, or `TopValues`) over every row; `count_column_histograms`: the same for the columns named by a list (the body of `count_histograms`, which the large table's reader calls for one column); `mark_histograms`: the bins and values a state's filters keep (`in_filter`); `integer_bins` and `float_bins`. |
| `chips.py` | `FilterChip` and `filter_chips`: the column filters in use as chips above the table. |
| `counts.py` | `ColumnCounts` and `count_values`: rows of each choice value and null values per filtered column, for the column menus; `value_counts` and `counts_by_value`: the rows of each value of a column as text, which `count_histograms` also uses for its top values. |
| `pagination.py` | `Page` and `paginate`: the page among the rows. |
| `formatting.py` | `format_value`: the cell text (`dt_cell` filter); `dtype_label`: the column type under each column name. |
| `parameter_names.py` | The query parameter names and column filter prefixes (`sort`, `q__`, and the others) and `PARAMETER_NAMES`, the one place that names them for the parsers, the templates (`dt_parameters`), and `datatable.js` (`data-dt-parameters`). |
| `parameters.py` | `parameter_lists`: request parameters (an object with `getlist`, or a mapping from each name to its values) → every value of each name as text, for `parse_state` and `parse_export`. |
| `environment.py` | `configure_environment`: registers the templates, the filter, and the versioned URLs of the static files (`dt_static_file_url`, under `static_url`), and the query parameter names (`dt_parameters`) with a Jinja2 environment; `STATIC_DIR`. |
| `templates/datatable/macros.html` | The `assets`, `container`, `fragment`, and `export_button` macros. |
| `static/datatable.js`, `static/datatable.css` | Browser behavior and look. `datatable.js` listens on the document once per event type and runs the handlers registered for that type in their order: `on` for an element in a table, found by its selector from the event's target, and `onTarget` for the event's own element, such as the container of an htmx event. |

The large table's paths are under `src/awesome_datatable_large/`.

| Path | Contents | polars |
| --- | --- | --- |
| `__init__.py` | Re-exports `STATIC_DIR` and the names of `messages.py` (`__all__`). | Not imported |
| `assets.py` | `STATIC_DIR`: the directory of `large_table.js`, `column_index.js`, and `large_table.css`. | Not imported |
| `static/large_table.js`, `static/large_table.css` | The page of the table: `mountLargeTable` (an ES module) draws the cells in view with virtual scrolling both ways, reads the range in view widened, drops stale responses, and cancels reads no longer needed; opens a column's menu with its summary, asked for once per column; the look of the table, its column menus, and the column index (every class starts with `dt-large`). | Not imported |
| `static/column_index.js` | The column index: `mountColumnIndex` (an ES module that does not import `large_table.js`) lists every column with a search, drawing only the items in view, and scrolls the table to a column on a click through the table's handle. | Not imported |
| `messages.py` | The requests and responses and their JSON values: `ReadRequest`, `ReadResponse`, `ColumnInfo`, `TableInfo`, `ColumnStatsRequest`, `ColumnStatsResponse` (with `StatsHistogram`, `StatsBin`, `StatsValue`), `CancelRequest`, `CancelledResponse`, and `CopyState` (the state of the copy of the table). | Not imported |
| `reader.py` | `LargeTableReader`: reads a range of rows by a range of columns of a `LazyFrame` or of Parquet files, counts a column's summary once and keeps it, and cancels a running read or summary. Not re-exported by `__init__.py`. | Imported |

## Use

The public API is what the package itself exports (`__all__` of
`__init__.py`): the settings, the parsers, `apply_state`,
`summarize_table`, the export functions, `configure_environment`,
`STATIC_DIR`, `MEDIA_TYPES`, `format_value`, and the types of their
arguments, results, and of the fields of `TableView`. Import them from the
package (`from awesome_datatable import ...`); the submodules are
internal and may change without notice, and only the package's own unit
tests import them.

1. Serve `STATIC_DIR` (with the web framework's own means) and configure
   the Jinja2 environment once with the URL it is served at, `static_url`
   (keyword-only and required, with or without a trailing `/`; a positional
   or missing one is a `TypeError`, so the URL never silently differs from
   the mount):

   ```python
   from awesome_datatable import STATIC_DIR, configure_environment

   app.mount("/datatable", StaticFiles(directory=STATIC_DIR), name="datatable")
   configure_environment(templates.env, static_url="/datatable")  # adds datatable/*.html and dt_cell
   ```

   Then load the stylesheet and the script in the page's `<head>` with the
   `assets` macro, before the page's own stylesheets (which may then set the
   `--dt-*` variables) and after htmx:

   ```jinja
   {% from "datatable/macros.html" import assets %}
   {{ assets() }}
   ```

   It writes a `<link rel="stylesheet">` and a `<script defer>`, each URL
   ending in `?v=` and the file's modification time, so a browser does not
   keep an older copy once the package is updated (installing it again
   changes the time). The application needs to know neither the names nor
   the number of the files. Being deferred, the script runs after the
   scripts in `<head>` that are not (htmx) and before deferred scripts and
   modules after it.

2. Describe the table. Every `TableConfig` argument and every
   `ColumnConfig` argument but `name` is keyword-only (a positional one is a
   `TypeError`), so that adding a setting never shifts the others:

   ```python
   config = TableConfig(
       table_id="files",              # container id, parameter prefix "files."
       key="stem",                    # row key; selections hold it as text (needed only with selectable=True)
       columns=(
           ColumnConfig("stem", label="file", filter="text", frame_order=True,
                        title_column="path"),
           ColumnConfig("lot", filter="choice"),
           ColumnConfig("yield_pct", filter="number"),
           ColumnConfig("date", filter="datetime"),
           ColumnConfig("n_rows", label="rows"),   # sortable, no filter
       ),
       url="/catalog/files",          # returns the fragment
       method="get",                  # "post" sends the fields as a form body
       extra_inputs=(),               # ids of inputs outside the container sent too
       page_size=100,                 # rows per page at first
       page_sizes=(50, 200, 500),     # "Rows per page" choice; () for none
       selectable=True,
       selection_name="stems",        # name of the hidden selection input
       selection_form=None,           # its form attribute, if any
       select_all_label="Select all filtered files",
       default_sort="stem",
       max_selected=None,             # most selected rows; None for no limit
       search=True,                   # search box of the whole table
       filter_chips=True,             # chips of the filters in use
       column_chooser=True,           # "Columns" menu showing or hiding columns
       pin_toggle=True,               # "Pin columns" toggle pinning the left columns
       pin_preference=None,           # table id sharing its "Pin columns" choice
       histograms=True,               # distribution of each column in its header
       export_url="/catalog/files/export",  # "Export" menu; None for none
       export_name="catalog",         # exported files: catalog_<time>.csv
   )
   ```

3. Put the container in the page; it loads the fragment from `url`:

   ```jinja
   {% from "datatable/macros.html" import container %}
   {{ container(config, selected=selected, locked=false, triggers="catalog-updated from:body") }}
   ```

   `triggers` adds htmx triggers that reload the table. `locked` shows the
   selection with every checkbox disabled (the filters and pages still work).
   `selection_attributes` adds attributes to the hidden selection input, such
   as `{"data-changes": "..."}` for the form it joins (`selection_form`).
   To show the table without a second request, call the container with the
   first fragment (the view of `parse_state({}, config)`) as its block; it
   then does not load it again:

   ```jinja
   {% call container(config, selected=selected) %}{{ fragment(config, view, selected=selected) }}{% endcall %}
   ```

   Jinja2 macros cannot make their arguments keyword-only, so the macros
   keep this rule instead: a new argument is added at the end, and the order
   of the existing ones never changes. Callers pass every argument after
   the first by keyword (`selected=`, `locked=`, ...), except the `view` of
   `fragment`.

4. Answer the fragment request with a thin route:

   ```python
   try:
       state = parse_state(request.query_params, config)   # ValueError -> 400
   except ValueError as error:
       raise HTTPException(status_code=400, detail=str(error)) from error
   view = apply_state(frame, state, config, summary)  # frame: DataFrame or LazyFrame
   ```

   ```jinja
   {% from "datatable/macros.html" import fragment %}
   {{ fragment(config, view, selected=selected) }}
   ```

   `parse_state` and `parse_export` take the request's parameters as they
   are: any object whose `getlist` gives every value of a name, read through
   it first (Starlette's `QueryParams` and `FormData`, werkzeug's
   `MultiDict`; no web framework is imported), or a mapping from each name to
   its values (`parse_state({}, config)` for the first view, or tests). Each
   value is read as `str`.

   The frame is every row in its default order. `summary` is
   `summarize_table(frame, config, options)`: the column types, the choices
   of the `"choice"` filters (`options`, or without it the sorted distinct
   values of the frame), the counts beside them, the null counts, and the
   histograms, always over every row of the frame (not only the filtered
   ones); a given choice missing from the frame counts 0. None of it depends
   on the state, so keep the summary while the frame does not change, and
   only filtering, sorting, and paging run per request (for example, keep a
   frame and its summary in a cache until the data behind it changes).
   Without `summary`, `apply_state` makes it from the frame.

5. With `export_url`, answer the export (a form POST) with another thin route:

   ```python
   form = await request.form()
   try:
       export = parse_export(form, config)  # ValueError -> 400
   except ValueError as error:
       raise HTTPException(status_code=400, detail=str(error)) from error
   file = export_file(frame, export, config, datetime.now().astimezone())
   return Response(file.content, media_type=file.media_type, headers=file.headers)
   ```

   The fields are the table's query parameters (as for the fragment; `page`
   is ignored), `<table_id>.export_format` (`csv` or `parquet`),
   `<table_id>.export_rows` (`filtered` or `selected`), the selection
   input (`selection_name`, one JSON array), and the `extra_inputs`.
   `datatable.js` sends them.

6. To show other rows of the frame, such as the rows of keys chosen
   elsewhere in the page, keep what chooses them in inputs outside the
   container and name their ids in `extra_inputs`: every fragment request
   and the export send their names and values besides the table's query,
   and the routes read them and narrow the frame before `apply_state` and
   `export_file`. With `method="post"` the fragment requests are posts
   (`hx-post`), whose form body has no length limit (read the fields from
   `await request.form()`). After changing the inputs, dispatch
   `datatable:refresh` (bubbling) on the container: the whole fragment is
   loaded again from the first page with the applied query, so that the
   column menus show the values of the new rows.

7. A menu also works outside a table, such as an "Export" menu of the
   application's own. Put the button opening it and the menu in an element
   of class `dt-root` without `data-datatable` (which gives them the
   `--dt-*` variables and the look of the tables' buttons and menus), and
   open it with the `export_button` macro, or with any button whose
   `popovertarget` is the menu's `id`:

   ```jinja
   {% from "datatable/macros.html" import export_button %}
   <div class="dt-root">
     {{ export_button("run-export-menu") }}
     <div popover id="run-export-menu" class="dt-menu" role="dialog" aria-label="Export" data-dt-menu>
       <div class="dt-menu-section">...</div>
     </div>
   </div>
   ```

   - The menu is an element with `popover`, an `id`, and `data-dt-menu`
     (empty), of class `dt-menu`; the button opening it has
     `popovertarget` = that `id`. `export_button(menu_id)` draws the
     `Export` button of the tables (`.dt-export-button`: the download icon
     and `Export`, `aria-haspopup="dialog"`).
   - `datatable.js` places it as a column menu: under the button opening it,
     at its left edge, or above the button when there is no room below, and
     always at least 8 px inside the window; it follows the button while the
     page scrolls or the window resizes. It stays invisible until placed
     (`data-dt-placed`).
   - The browser closes it on a click outside it, and on Escape, after
     which the focus returns to its button; opening another menu closes it.
     The application closes it itself, when it is done, with
     `hidePopover()`.
   - Its contents are the application's: `.dt-menu-section` and the other
     menu classes give them the tables' look, and the application's own
     script handles its controls. Leave out the attributes that
     `datatable.js` handles inside a table (`data-dt-query`,
     `data-dt-export`, `data-dt-apply`, and the others of
     [Elements and classes](#elements-and-classes)).

## Columns

| `ColumnConfig` field | Meaning |
| --- | --- |
| `name` | Frame column. |
| `label` | Header text (default: `name`). |
| `filter` | `"text"` (a search: every whitespace-separated word as plain text, in any order and case), `"choice"` (the same search, above a list of values with their counts to check; a row must have any of the checked values), `"number"` / `"datetime"` (inclusive lower and upper bounds), or `None`. A column with a filter also has a null filter. Filters combine with AND. |
| `filter_label` | Accessible name of a text filter or of the value list of a choice filter (default: `Filter by <label>`). The search of a choice filter is named `Search <label>`; bounds are named `<label> lower` / `<label> upper`. |
| `sortable` | Whether the column menu sorts (default: `True`). Sorting puts nulls last and keeps the frame's order among ties. |
| `frame_order` | The frame's order is the column's ascending order (for example a key in natural order); sorting by it keeps or reverses the frame. |
| `title_column` | Frame column shown as the cell's tooltip. |

## Query parameters

Every parameter of a table is named `<table_id>.<name>`
(`TableConfig.parameter(name)`; `TableConfig.parameter_names` lists them all);
other parameters are ignored, so several tables can share a query string.
The names below are defined once in `parameter_names.py`, which the parsers,
the templates (`dt_parameters`), and `datatable.js` (`data-dt-parameters`)
share. `eq__<column>` is
repeated once per value; any other repeated parameter uses its last value.
Blank values are ignored. An unknown `<table_id>.*` parameter, a filter that
does not fit its column, or an unparsable value is a `ValueError`.

| Name | Value |
| --- | --- |
| `sort` | A sortable column (default: `default_sort`, or the frame's order). An empty value is the default. |
| `order` | `asc` (default) or `desc`. |
| `abs` | `1` sorts by the absolute values of the sort column (`TableState.absolute`), with null values last as in the plain sort; empty (default) sorts by the values. Only the columns of `absolute_sortable` (sortable, of a numeric type, not `frame_order`) use it; others ignore it. |
| `page` | 1-based page number; a page past the last shows the last. |
| `page_size` | Rows per page, one of `page_size_choices` (`page_sizes` and `page_size`; only with `page_sizes`); default `page_size`. |
| `parts` | `1` asks for only the parts that `datatable.js` swaps (`TableState.parts`): `fragment` then draws the `data-dt-part` elements and the headers' `aria-sort`, without the toolbar and the column menus. `datatable.js` sends it with its own reloads (`dt-reload`). |
| `search` | Search of the whole table (only with `search=True`): every whitespace-separated word, in any order, ignoring case, as plain text, must be in some shown `pl.String` column of the row (`search_columns`; each word in any of them). Other types, `title_column`, and columns of the frame that are not shown are not searched; nulls hold no word. |
| `q__<column>` | Search of a `"text"` or `"choice"` column: the value must contain every whitespace-separated word, in any order, ignoring case, as plain text (not a regular expression). `b01 lotA` matches `LotA_B01_run3`. |
| `eq__<column>` | A value of a `"choice"` column, repeated for several (`?t.eq__lot=A&t.eq__lot=B`); a row matches any of them (`is_in`). |
| `min__<column>`, `max__<column>` | Bounds of a `"number"` (an integer stays an `int` and is compared exactly with an integer column when it fits 64 bits; otherwise it is compared as a float, `±inf` past the float range) or `"datetime"` (ISO 8601, as `datetime-local` sends) column. |
| `null__<column>` | `is_null` (only the null values) or `is_not_null` (no null values) for any column with a filter. |

Null values never match a search, a value, or a bound, so setting one of
those already drops the nulls of the column: with `is_null` too, no row
matches, and `is_not_null` adds nothing. `is_null` alone lists the rows
without a value; `is_not_null` alone drops them.

The fragment carries these as inputs marked `data-dt-query` inside the
container; `datatable.js` puts their applied values in each request of the
container on `htmx:configRequest` (not htmx's `hx-include`, whose time grows
with the square of the inputs, and a column menu can hold thousands of
values). The table view, the
header checkbox's matching keys, the export, and anything else built on
`apply_state` filter and sort through the one `matching_rows`
(`filter_expression`, the search of the whole table included, and
`sort_frame`).

## Browser behavior and events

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

## Elements and classes

Every class starts with `dt-`; ids and data attributes are scoped by the
container, so several tables can share a page.

| Selector | Element |
| --- | --- |
| `.dt-root[data-datatable]` | Container (`id` = `table_id`, `hx-get` or `hx-post` = `url`); `data-dt-extra-inputs` with the ids of `extra_inputs`; `data-dt-locked` when locked; `data-dt-pinned` while the left columns are pinned; `data-dt-max-selected` with the limit; `data-dt-export-url` with `export_url`; `data-dt-pin-preference` with `pin_preference`; `data-dt-query-columns` with `query_columns`; `data-dt-parameters` with `parameter_names` (a JSON object of the query parameter names, by which `datatable.js` finds and sends them); `aria-busy` and `htmx-request` while reloading. |
| `[data-dt-part]` | A part of the fragment swapped after the table's own reloads (`state`, `rows`, `footer`, `matching`, `chips`, `limit`, `export-filtered`, and per column `sort-<n>`, `filtered-<n>`, `histogram-<n>`, `sorts-<n>`, `clear-<n>`). |
| `.dt-state`, `.dt-chips-slot`, `.dt-filter-state` | Holders of the hidden sort / order / abs / page inputs, of the chips, and of a column's filter mark (no box of their own). |
| `.dt-scroll` / `.dt-table` | Scroll box with a fixed header / the table (`table-layout: fixed`). |
| `.dt-head`, `.dt-column[data-dt-column]`, `.dt-label` | Header line and the column name button opening the menu. |
| `.dt-resizer[data-dt-resize]` | Handle on the right edge of a header resizing its column (`role="separator"`, named `Resize column <label>`, `aria-valuenow` the width in pixels); `data-dt-resizing` while dragged, also on the container. |
| `[data-dt-reset-widths]` | `Reset column widths` button of the `Columns` menu. |
| `.dt-measure` | Copy of a cell's contents measured to fit its column (removed at once). |
| `.dt-sort-mark`, `.dt-menu-mark`, `.dt-filter-mark[data-dt-filtered]` | ▲ / ▼, the menu's ⋯, and the funnel of a filtered column. |
| `.dt-type` | Column type under the name. |
| `.dt-histogram[data-dt-histogram]`, `.dt-bins`, `.dt-bin`, `.dt-bin-bar`, `.dt-bin-hit`, `.dt-ticks` | A column's histogram: the SVG (`role="img"`, named `Histogram of <label>, <min> to <max>`), a bin (`<g>` with its `<title>`), its bar and its full-height hover area, and the smallest and largest value. |
| `.dt-top-values[data-dt-top-values]`, `.dt-top-value`, `.dt-top-bar`, `.dt-top-label`, `.dt-top-others` | Most frequent values (a list named `Most frequent values of <label>`), a value with its bar, text, and `.dt-count`, and the `Others` line. |
| `.dt-out` | A bin outside the bounds in use, or a value not checked, shown faded. |
| `.dt-toolbar`, `.dt-toolbar-actions` | Line above the table (under the chips) holding the search box, and the group of the `Columns`, `Pin columns`, and `Export` buttons at its right end. |
| `.dt-search` | Search box of the whole table (`id` `<table_id>-search`). |
| `.dt-columns-button`, `.dt-menu[data-dt-columns-menu]`, `[data-dt-show-column]` | `Columns` button, its menu (`id` `<table_id>-columns-menu`, named `Columns`), and the checkbox of each column. |
| `.dt-pin-button[data-dt-pin-toggle]`, `.dt-switch` | `Pin columns` toggle (`aria-pressed`) and its switch. |
| `.dt-export-button`, `.dt-menu[data-dt-export-menu]`, `.dt-export-rows`, `.dt-export-label`, `[data-dt-export][data-dt-export-rows]`, `[data-dt-export-selected-count]`, `.dt-export-error[data-dt-export-error]` | `Export` button (`export_button`: the download icon and `Export`), its menu (`id` `<table_id>-export-menu`, named `Export`), a group of rows (named `Filtered rows` / `Selected rows`) with its label and count, a download button (`csv` or `parquet`, `filtered` or `selected`, named `Export <rows> as <format>`), the selected count, and the failure notice (`role="alert"`). |
| `.dt-chips`, `.dt-chip`, `.dt-chip-label`, `[data-dt-remove-filter]` | List of the filters in use (named `Filters in use`), a chip, its text, and its × button (a JSON array of the parameter names it clears). |
| `.dt-menu[popover][data-dt-menu]` | A menu: a column's (`id` `<table_id>-menu-<n>`, `role="dialog"`, named `<label> menu`, `data-dt-menu` = the column name), the `Columns` or `Export` menu, or a menu outside a table (empty `data-dt-menu`; see [Use](#use) 7); `data-dt-placed` once placed. |
| `.dt-menu-section`, `.dt-sorts`, `.dt-filter`, `.dt-choices`, `.dt-choice-list`, `.dt-choice`, `.dt-count` | Menu parts: sort buttons (`[data-dt-sort][data-dt-order]`, `aria-pressed`) and the `Abs` checkbox (`.dt-sort-absolute`, `[data-dt-sort-absolute]` = the column name), the filter, the value list (its fieldset and the `<div>` holding the values), a value, and counts. |
| `.dt-nulls`, `.dt-nulls-label`, `[data-dt-null-value]`, `.dt-segmented`, `[data-dt-null]` | The null filter: its label with the null count, the hidden query input holding the choice, and the segmented control (`role="group"`) of its buttons (`aria-pressed`; `data-dt-null` is the value: empty, `is_null`, or `is_not_null`). |
| `.dt-filter-actions`, `.dt-draft-status[data-dt-draft-status]`, `.dt-icon-button`, `.dt-apply[data-dt-apply]`, `.dt-cancel[data-dt-cancel]`, `.dt-clear-filter[data-dt-clear-filter]` | Under the filters of a column menu: the notice of unapplied changes and the `Apply filters`, `Cancel`, and `Clear the filters of this column` icon buttons. |
| `[data-dt-copy]` | "Copy column name" button. |
| `.dt-check`, `[data-dt-check-all]`, `[data-dt-row-check]` | Selection checkboxes. |
| `.dt-pinned` | Cells of the checkbox column and the first column; the checkbox column (`.dt-check`) is always pinned at the left, the first column while the container has `data-dt-pinned`. |
| `.dt-limit[data-dt-limit]` | Notice that the selection limit is reached (`hidden` below it). |
| `tr[data-dt-key]` | Row with its key (only when `key` is set). |
| `.dt-footer` | Footer under the table. |
| `.dt-shape[data-dt-shape]`, `[data-dt-column-count]` | "N rows, M columns", and M (the shown columns). |
| `.dt-selection-state`, `.dt-selected-count[data-dt-selected-count]`, `[data-dt-clear]` | Selection count and the Clear button (selectable tables). |
| `.dt-pager`, `[data-dt-page-range][data-dt-start]`, `[data-dt-page]`, `.dt-page-jump`, `.dt-page-input[data-dt-page-input][data-dt-page-current]` | "a–b of N" (`data-dt-start` = a), the first / previous / next / last page buttons (named `First page` and so on), and the page number input. |
| `.dt-page-size`, `[data-dt-page-size]` | `Rows per page` and its `select` (with `page_sizes`). |

## CSS variables

Set them on `.dt-root` itself to change the look: a rule such as
`.dt-root { --dt-header-bg: ... }`, or `#files { ... }` with the id of the
table's container. A variable set on an ancestor (such as `body`) does not
reach the table, since the defaults are declared on `.dt-root`. The defaults
follow `prefers-color-scheme`; `data-dt-theme="light"` or `"dark"` on the
container or an ancestor fixes the scheme.

A page that is light only stays readable when the system is dark: while the
dark scheme comes from `prefers-color-scheme` (no `data-dt-theme`), every body
cell has the `--dt-bg` background, and the texts around the table (the footer,
the limit notice, and `Loading…`) take the page's own text color instead of
`--dt-fg` and `--dt-muted`.

| Variable | Use |
| --- | --- |
| `--dt-fg`, `--dt-muted` | Text, and headers / the footer texts / locked rows / the limit notice. |
| `--dt-border` | Lines between rows and between columns, and box borders. |
| `--dt-bg` | Background of the pinned cells, which cover the cells scrolled under them, and of every body cell in the dark scheme taken from the system. |
| `--dt-header-bg`, `--dt-row-hover-bg`, `--dt-row-selected-bg` | Header, hovered row, and selected row backgrounds. |
| `--dt-accent`, `--dt-accent-soft` | Sort and filter marks, the chosen sort and null filter in a menu, the `Apply` icon, and the `Pin columns` switch while on; the background of the chosen null filter. |
| `--dt-danger` | The `Clear` icon of a column menu. |
| `--dt-radius` | Box corner radius. |
| `--dt-font`, `--dt-font-size` | Font family and table font size. |
| `--dt-cell-padding` | Cell padding. |
| `--dt-check-width` | Width of the checkbox column, where the pinned first column starts. |
| `--dt-col-width` | Width of every other column until it is resized (default `12rem`). |
| `--dt-col-min-width` | Narrowest width of a column (default `--dt-histogram-width` plus `1.5rem`, the left and right padding of the default `--dt-cell-padding`); never below the histogram and the cell's padding. |
| `--dt-max-height` | Height of the scroll box (about the header and 12 rows). |
| `--dt-filter-max-width` | Width limit of the filter inputs. |
| `--dt-mono-font` | Font of the column types. |
| `--dt-menu-bg`, `--dt-menu-shadow`, `--dt-menu-max-width` | Menu background, shadow, and width limit. |
| `--dt-search-width` | Narrowest width of the search box, which fills the width left, before the buttons move to the next line. |
| `--dt-chip-bg` | Background of the filter chips. |
| `--dt-histogram-width`, `--dt-histogram-height` | Width of a histogram or of the top values (fixed, whatever the column's width), and height of a histogram's bars. |
| `--dt-histogram-fg`, `--dt-histogram-out-opacity` | Color of the bars, and opacity of the faded ones. |

Buttons and inputs otherwise take the page's own styles.

## Large tables

`awesome_datatable_large` shows a table of tens of millions of rows and tens
of thousands of columns by scrolling, not by pages: the page asks the server
for the cells of a range of rows by a range of columns as JSON. It does not
use htmx and does not change the htmx table above. The design, its reasons,
and its measurements are in `docs/spec.md`.

The package is split in two:

- `awesome_datatable_large` itself imports neither polars nor
  `awesome_datatable`: the requests and responses and their JSON values
  (`messages.py`), and `STATIC_DIR` with the page's script and stylesheet.
  A process that must not load polars (the UI process of an application
  that reads in a child process) uses only this part
  (`tests/test_large_imports.py` checks it in a new process).
- `awesome_datatable_large.reader` reads with polars. It is not re-exported;
  import it explicitly:

  ```python
  from awesome_datatable_large.reader import LargeTableReader
  ```

  The cell texts and the column types are those of the htmx table
  (`format_value` and `dtype_label` of `awesome_datatable`).

### Reader

```python
reader = LargeTableReader(
    ["data/part-0.parquet", "data/part-1.parquet"],  # or a LazyFrame
    cache_dir=app_cache_dir,  # an existing directory the application owns
)
lazy_reader = LargeTableReader(lazy_frame, cache_dir=app_cache_dir, cache_key="sales-2026-12")
expression_reader = LargeTableReader(
    ["data/part-0.parquet"],
    cache_dir=app_cache_dir,
    compile_expression=app_compile_expression,  # str -> pl.Expr, see "Expression filter"
)
```

- `source` is a `pl.LazyFrame` or a list of Parquet file paths, read as one
  table in their order (`pl.scan_parquet`, made once). Row positions count
  from 0 in the input's order (the files' order, then the rows of each
  file). For a directory of hive partitions, pass
  `pl.scan_parquet(<dir>, hive_partitioning=True)` and a `cache_key`.
- `cache_dir` is required and must be an existing directory: the
  application decides where the caches of sorts and filters go, and when to
  delete them. The component never picks a default place (such as the
  temporary directory). See [Sort and filter caches](#sort-and-filter-caches).
- `cache_key` names the data of a `LazyFrame` for those caches and is
  required with one: give another key when the data changes. A list of
  files has its key from the files themselves (absolute paths, sizes, and
  modification times), so `cache_key` must be left out.
- `compile_expression` (optional) turns the text of a view's expression
  filter into a polars expression; without it, every expression filter is
  rejected. See [Expression filter](#expression-filter).
- `copy_mode` (optional, `"background"` by default) says when the reader
  makes the copy of the table that sorted and filtered reads read their
  rows from (see
  [Sort and filter caches](#sort-and-filter-caches)):
  - `"background"` starts it in a background thread when the reader is
    made, and sorted reads read the table itself until it is ready; the
    background copy waits while reads run, so it is ready about 34 seconds
    (on 100 million rows by 60 columns) after reads stop.
  - `"on_sort"` makes it in the first sorted read (which then takes about
    30 seconds on that table, and which `cancel` stops).
  - `"never"` never makes the copy and never reads one, even a copy of the
    same version already in `cache_dir` (made by another reader): every
    read reads the table itself, as before the copy existed, and the
    reader deletes no copy. Choose it when the application does not want
    the copy (about the size of the input); the choice is made before
    anything starts, so no copy appears later.

  With `"background"` or `"on_sort"`, a filter without a sort never makes
  the copy: it reads the copy once it exists.
- `reader.close()` stops the copy being made in the background and returns
  once polars has stopped and its temporary file is removed (a copy made
  already is kept). Call it when the application ends (for example in its
  shutdown handler); reads still work afterwards. With `copy_mode="never"`
  there is nothing to stop.
- `reader.copy_state()` tells whether the copy is ready, being made,
  waiting, failed, or not there; see [State of the copy](#state-of-the-copy).
- The schema and the number of rows are read once, when the reader is made.
- `ValueError`: an empty list of files, a `cache_dir` that is not an
  existing directory, a `LazyFrame` without `cache_key` (or with an empty
  one), a list of files with a `cache_key`, or a `copy_mode` other than
  `"background"`, `"on_sort"`, and `"never"`. `TypeError`: a source that is
  neither (such as one path as a string).

`read`, `column_stats`, `cancel`, and `info` may be called at the same time
from different threads, such as those of a web server.

### Requests and responses

Every message is a frozen dataclass whose JSON value is what the `json`
module reads and writes (not text), so the application decides how it
travels: HTTP, a pipe to a child process, and so on.

| Call | Request | Response |
| --- | --- | --- |
| `reader.info()` | None | `TableInfo` |
| `reader.read(ReadRequest.from_json(data))` | `{"seq": 12, "rows": [1000, 1100], "columns": [20, 70]}`, optionally with `"view"` | `ReadResponse` or `CancelledResponse` |
| `reader.column_stats(ColumnStatsRequest.from_json(data))` | `{"seq": 31, "column": 20}`, optionally with `"view"` | `ColumnStatsResponse` or `CancelledResponse` |
| `reader.cancel(CancelRequest.from_json(data).seq)` | `{"seq": 12}` | `True` if a read or a summary of `seq` was running |

- `TableInfo.to_json()`: `{"total_rows": 100000000, "total_columns": 60,
  "columns": [{"name": "i00", "type": "i64", "filter": "number"}, ...]}`,
  every column in the input's order. The page reads it first for the
  table's size and headers. `filter` (`ColumnInfo.filter`) is the kind of
  the column's filter, from its type (see [Sort and filters](#sort-and-filters)).
- `ReadRequest`: `seq` is a number the page increases with each request.
  `rows` and `columns` are half-open ranges `[start, stop)`; columns are
  counted by their position in the input. Each value must be a
  non-negative integer (a `bool` is not one) with `start <= stop`.
  `from_json` raises `ValueError`, naming the field, for a value that is
  not an object, a missing, wrong, or unknown field.
- `ReadResponse.to_json()`: `{"seq": 12, "total_rows": 100000000,
  "total_columns": 60, "rows": [1000, 1100], "columns": [{"name": "f00",
  "type": "f64", "filter": "number"}], "cells": [["0.12", null]],
  "row_numbers": [1000, 1001], "copy_state": "ready"}`.
  - `total_rows` is the rows of the view: those of the table, or those
    the filters keep.
  - `rows` and the columns are the ranges read: the request's, cut at the
    end of the view and of the table (an empty range reads nothing). With
    a sort or filter, `rows` are positions in the sorted and filtered rows.
  - `cells` is by column: `cells[j][i]` is row `rows[0] + i` of
    `columns[j]`, as the htmx table writes it, and `null` for a missing
    value.
  - `row_numbers` is the input position (from 0) of each row read; without
    a sort or filter it is `list(range(*rows))`.
  - `copy_state` (`ReadResponse.copy_state`) is the state of the copy of
    the table when the read ended, as `reader.copy_state()` returns it (see
    [State of the copy](#state-of-the-copy)). The page does not use it.
- `CancelledResponse.to_json()`: `{"seq": 12, "cancelled": true}`.
- `ColumnStatsRequest`: `seq` comes from the same sequence as the reads'
  (the page increases it with each request of either kind), and `column`
  is the column's position in the input. Both are checked as in
  `ReadRequest`; `column_stats` raises `ValueError` for a column at or past
  the number of columns.
- `ColumnStatsResponse.to_json()`: the summary of the column over every
  row, whatever the filters:

  ```json
  {"seq": 31, "column": {"name": "f00", "type": "f64"}, "rows": 100000000, "nulls": 0,
   "histogram": {"kind": "float", "minimum": "0", "maximum": "1",
                 "bins": [{"lower": "0", "upper": "0.05", "count": 4999213, "in_filter": true}]},
   "values": null, "others": 0}
  ```

  - `rows` is the table's rows and `nulls` the column's missing values.
  - `histogram` (`StatsHistogram` of `StatsBin`s): integers up to 64
    bits, floats, dates, and datetimes, cut and written as the htmx table's
    histogram (at most 20 bins; NaN and infinite floats are in no bin;
    `kind` is `"integer"` for integers, dates, and datetimes and `"float"`
    for floats). `null` for the other columns and for a column without a
    value to count (only missing values, NaN, or infinite values).
  - `values` (`StatsValue`s): categoricals, enums, and bools, each value
    (as text; `true` / `false` for bools) with its rows, the most frequent
    first (ties by value), at most 1,000 (`reader.MAX_VALUES`); `others` is
    the rows of the values after them. An empty list when every value is
    missing, and `null` (with `others` 0) for the other columns.
  - Other columns (strings, `Int128`, and so on) have only `rows` and
    `nulls`.
  - `in_filter` marks what the filters of the request's `view` keep, as the
    htmx table marks it (`mark_histograms`): a bin overlapping the column's
    range filter (every bin without one), and a value among those chosen
    (every value when none is chosen). The counts stay those of every row.
    The expression filter marks nothing (it is not a filter of one
    column), but a summary checks it as a read does.

The reader reads only the ranges asked for
(`lazy.select(<columns>).slice(start, stop - start)`); it reads nothing
ahead. The page reads ahead by asking for more than it shows. Errors while
reading (a file that cannot be read, and so on) are raised by `read`.

`column_stats` counts a column's summary in a thread of its own (the
histogram with `count_column_histograms` of `awesome_datatable`, the values
with its `value_counts`), waits for it, and keeps it by column for the
reader's life: a later request for the column returns it at once, and a
request while the column is counted waits for that counting instead of
starting another. A counting that fails raises in every request waiting for
it and is forgotten, so the next request counts again.

### Sort and filters

`ReadRequest` and `ColumnStatsRequest` take an optional `view`, the sort
and filters (`View`, `ViewSort`, `ViewFilters`):

```json
{"seq": 40, "rows": [0, 100], "columns": [0, 50],
 "view": {"sort": {"column": "f00", "descending": true},
          "filters": {"text": {"s00": "v1"}, "equals": {"b00": ["true"]},
                      "ranges": {"f01": ["0.5", null], "t00": [null, "2025-01-01T00:00"]},
                      "nulls": {"i00": "is_not_null"},
                      "expression": "(a > 1) | (b == \"x\")"}}}
```

- `view`, `sort` (or `null`), `filters`, and each kind of filter may be
  left out; without a sort or filter a read is the one above.
  `expression` may also be `null`; see [Expression filter](#expression-filter).
- Columns are named. Bounds are strings or `null` (a JSON number loses the
  precision of integers above 2**53) and are read as the htmx table reads
  them (`parse_bound` of `awesome_datatable`: integers stay integers).
- The meaning is the htmx table's (`filter_condition` of
  `awesome_datatable`): `text` keeps values holding every word of the
  search (words separated by whitespace, case ignored), `equals` values
  (as text) equal to one of those chosen, `ranges` values within the
  bounds (both ends included), and `nulls` only the missing values
  (`is_null`) or the others (`is_not_null`). Every filter must hold;
  missing values match no search, value, or bound. Blank entries (an empty
  search, no value, two open bounds, the null filter `""`) filter nothing,
  and texts lose their surrounding whitespace. There is no search of the
  whole table.
- The sort is by one column: missing values last, ties in the input's
  order, `descending` for the largest first (no sort by absolute values).
- The kind of each column's filter (`ColumnInfo.filter`) comes from its
  type:

  | Type | `filter` | Filters |
  | --- | --- | --- |
  | `Categorical`, `Enum`, `Boolean` | `"choice"` | `text`, `equals`, `nulls` |
  | `String` | `"text"` | `text`, `nulls` |
  | numbers | `"number"` | `ranges`, `nulls` |
  | `Date`, `Datetime` | `"datetime"` | `ranges`, `nulls` |
  | others | `null` | none, and no sort |

- `ValueError` (from `from_json`, `read`, or `column_stats`): a view of the
  wrong shape or with an unknown key, an unknown column, a filter that the
  column's kind does not take, a sort by a column whose `filter` is
  `null`, a bound that cannot be read, or a null filter other than
  `is_null` and `is_not_null`. Answer it with status 400 (see
  [Routes of an application](#routes-of-an-application)); the page then
  puts its previous state back.

### Expression filter

A view may hold one expression filter, `ViewFilters.expression` (the
`"expression"` of `filters`): a text that the application's
`compile_expression` turns into a polars expression, for filters that the
column filters cannot write (`or`, a comparison of two columns, and so
on). The component never evaluates the text: what an expression may do
(such as a list of allowed polars functions) is the application's check,
in `compile_expression`.

```python
import polars as pl


def app_compile_expression(text: str) -> pl.Expr:
    # Parse and check the text with the application's own rules, and raise
    # ValueError with a message for the user when it is not allowed.
    if text == "a > b":
        return pl.col("a") > pl.col("b")
    raise ValueError(f"Not an allowed expression: {text}")


reader = LargeTableReader(files, cache_dir=app_cache_dir, compile_expression=app_compile_expression)
```

- A row is kept when the expression is true and every column filter holds
  (AND). The expression is evaluated over the input's columns only (the
  reader's own columns, such as the row numbers, are added after it, so
  `pl.all()` selects none of them) and over every row of the input, as
  polars' `filter` of the input would; a row where it is null is dropped.
  The sort orders the rows kept.
- The text loses its surrounding whitespace, and a blank one (or `null`)
  is no filter. `compile_expression` gets the stripped text.
- Each text has its own cache: the text, as it is, is part of the cache's
  key (see [Sort and filter caches](#sort-and-filter-caches)), so the same
  text reuses it.
- The column summaries stay those of every row, and the expression marks
  no bin or value (`in_filter` comes from the column filters only).
- `ValueError` from `read` and `column_stats`, with a message for the user
  (answer it with status 400 and `{"error": str(error)}`):
  - `Expression filters are not available.` from a reader made without
    `compile_expression`;
  - the message of the `ValueError` that `compile_expression` raises;
  - `The expression filter cannot be used: <polars' message>` when polars
    cannot evaluate the expression over the table's columns (an unknown
    column, types that cannot be compared, and so on), checked over an
    empty frame of the table's schema, so the check reads no row;
  - `The expression filter must give true or false (it gives <type>).`
    when it gives another type (such as `i64`) or more than one column
    (`it gives 2 columns`).

  Other errors of `compile_expression`, and errors that polars raises only
  while reading the rows, are not turned into `ValueError`.

On the page, the application sets the expression with the handle's
`setExpressionFilter(text)` (the table has no field to type it in) and
reads it back with `expressionFilter()`:

```js
const table = mountLargeTable(element, {
  infoUrl, readUrl, statsUrl, cancelUrl,
  onError: (message) => showMyError(message),  // the server's message of a rejected expression
});
table.setExpressionFilter('(a > 1) | (b == "x")');  // read again from the top
table.setExpressionFilter(null);                     // remove it
```

- `setExpressionFilter(text)` replaces the expression of the state in use
  (the sort and the column filters stay) and reads the table again from
  the top, as any change of the state; `null` or a blank text removes it.
  Called before `ready` resolves, it waits for the table information.
  The corner counts the rows kept (`<rows> of <total>`), as for any filter.
- When the server rejects (400) the state of a `setExpressionFilter` call,
  the page goes back to the state before it without any expression (a
  previous expression is removed too, read again), and passes the
  `"error"` of the 400 answer to `onError`. Without `onError`, the status
  line shows `Failed to apply the sort or filter.`, as for any rejected
  state.
- A change from a column menu keeps the expression in use.

### Sort and filter caches

A read with a sort or filter takes the rows of the view from its cache:
the row numbers of the view, in its order, written once under `cache_dir`
as a Parquet file of one column (`UInt32`, or `UInt64` for a table of
2**32 rows or more), and read by range. The rows are then read by their
numbers (rows less than 1,024 apart as one slice, every slice at the same
time) from the copy of the table, or from the table itself while there is
no copy.

- The file is `<cache_dir>/<SHA-256 in hex>.parquet`, the hash of
  `{"format": 1, "source": ..., "sort": ..., "filters": ...}` as JSON with
  sorted keys (`source` is `[[absolute path, size, st_mtime_ns], ...]` of
  the files, or the `cache_key` of a `LazyFrame`). The same view of the
  same data reuses the file, even in another reader; a changed file (its
  size or modification time) or another `cache_key` gets another one.
- The rows are written to a temporary name in the same directory
  (`<hex>.<random>.tmp`) and renamed when they are all written, so a cache
  is always whole. Of two requests for the same view at the same time, one
  writes the file and the other waits for it.
- The component never deletes a cache of row numbers: old ones are only no
  longer used. Each view of a 100-million-row table takes about 300MB;
  delete `cache_dir` when the application wants (for example when it ends).
- `cancel(seq)` while a cache is written stops polars and returns
  `CancelledResponse(seq)` at once; the temporary file is removed when
  polars has stopped. A request waiting for another's cache stops waiting.
  A sort of 100 million rows takes seconds (see `docs/spec.md`); work that
  does not stop is the application's to kill, as for any read.

The copy of the table, for sorted and filtered reads:

- Rows of a sort are scattered over the table, and each one read from the
  input's large row groups decodes a whole page of every column. The copy
  holds every column of the table in the table's order, written again with
  row groups of 16,384 rows (zstd), so a scattered row is cheap to read: on
  100 million rows by 60 columns, a sorted read of 100 rows by 50 columns
  takes about 0.27 seconds instead of about 1.2 at the 95th percentile (see
  `docs/spec.md`, "並べ替えた順の写し（#57）" and
  "写しを作っている間の読み出し（#73）").
- A filter without a sort reads the copy too once it exists, but never
  makes it or starts it. A filter that keeps few rows scatters them over
  the table as a sort does: on that table, a read of 100 rows by 50 columns
  of a filter keeping 0.1% of the rows takes about 0.08 seconds from the
  copy instead of about 0.39 from the table, and one keeping 0.01% about
  0.14 instead of 0.74, at the 95th percentile. Filters keeping more rows
  are faster from the copy too (see `docs/spec.md`,
  "フィルタだけの写しの読み出し（#75）").
- The reader keeps one scan of the copy for as long as the file stays the
  same (name, size, and modification time): the copy has a row group per
  16,384 rows, so its footer is large (about 30MB on that table), and a new
  scan at every read would read it again each time.
- There is one copy per table (every sort of the table uses it), at
  `<cache_dir>/<source hash>.<version hash>.copy.parquet`: the source hash
  is that of the absolute paths of the files (or the `cache_key` of a
  `LazyFrame`), the version hash that of their sizes and modification
  times. It is written to `<name>.<random>.tmp` beside it and renamed when
  whole. Within a reader it is made once: a sorted read that needs it while
  it is being made waits for it (`copy_mode="on_sort"`) or reads the table.
- Size: about the size of the input (about 28GiB for 100 million rows by 60
  columns), per table. Making it takes about 30 seconds and 3GiB of memory
  on that table.
- When a new copy is written, the component deletes the copies of older
  versions of the same files (same paths, another size or modification
  time) in `cache_dir`, and nothing else: no file outside `cache_dir`, no
  copy of other files or of another `cache_key`, and no cache of row
  numbers. A copy that cannot be deleted (for example one still open) is
  left.
- The copy made in the background takes 1,048,576 rows of the table at a
  time, and before each batch waits until no read is running and the last
  one ended 0.5 seconds ago, so that reads do not compete with it for the
  CPU and the disk; a batch is read (as a slice of the table, as reads
  take their rows) only after that wait. With no reads it takes about 33
  seconds on 100 million rows by 60 columns; while reads keep coming it
  does not move on, and is ready about 34 seconds after they stop.
- A process makes one copy in the background at a time: the copies of
  other readers wait until it is ready or stopped, because each one holds
  a polars thread while it waits. With fewer than 2 polars threads the
  copy does not wait for reads.
- Until the copy is ready, sorted reads read the table itself: on that
  table about 1.05 seconds at the median and 1.17 at the 95th percentile
  (the limit is 1.2; the table is read from the disk where the operating
  system's file cache does not hold it). Reads with no sort take about
  0.08 seconds at the 95th percentile. Filtered reads read the table
  itself too, as without a copy (about 0.40 and 0.84 seconds for the
  filters above while the copy is being made). Sorted and filtered reads
  switch to the copy once it is ready. With `copy_mode="on_sort"` nothing
  runs in the background, and the first sorted read takes about 30 seconds
  instead.
- With `copy_mode="never"` none of this applies: there is no copy, and
  sorted and filtered reads always read the table itself, as they do above
  while there is no copy.
- A copy that cannot be made (for example a type Parquet cannot hold)
  leaves sorted and filtered reads on the table itself, and is logged as a
  warning (see [State of the copy](#state-of-the-copy)).

### State of the copy

Until the copy is ready, sorted and filtered reads are slower; the
application can tell it and show a note such as "Preparing faster sorting"
(the component's template and script show nothing).

- `reader.copy_state()` returns the state of the copy of the files'
  current version, from what that reader knows. It returns at once,
  without waiting for a read or the copy, and may be called at any time
  from any thread, also after `close()`.
- `ReadResponse.copy_state` is the state when its read ended; its JSON has
  it as `"copy_state"`.
- The state is a string, one of the five values of `CopyState` (a
  `typing.Literal` exported by `awesome_datatable_large`):

| State | Meaning |
| --- | --- |
| `"ready"` | The copy exists, and sorted and filtered reads read it (made by this reader or by another one). |
| `"waiting"` | The copy made in the background waits for its turn: a process makes one background copy at a time, and another reader's copy is being made. |
| `"building"` | This reader writes the copy: in the background (also while it waits for reads to stop), or in a sorted read with `copy_mode="on_sort"`. |
| `"failed"` | This reader could not make the copy. It does not try again until the files change (a new version), and reads read the table itself. |
| `"none"` | No copy, and nothing in this reader makes it now. |

- `"none"` is the state with `copy_mode="never"` (always, even when a
  copy exists), with `copy_mode="on_sort"` before the first sorted read,
  and after the copy is removed from outside (for example by another
  process) or the files change, until the next sorted read makes the copy
  again or starts it in the background. A filter alone does not make the
  copy, so it leaves `"none"`.
- `"waiting"` is only the wait for the background copies of other readers
  of the same process. The state tells what this reader does, and it does
  not look at other processes: while another process writes the same
  copy, this reader writes its own too (`"building"`), and the copy is
  `"ready"` as soon as one of them is renamed to its name.
- After `close()`: `"ready"` if the copy exists, `"failed"` if it failed,
  and otherwise `"none"` (a background copy stopped by `close()` is not
  started again). With `copy_mode="on_sort"`, a sorted read after
  `close()` still makes the copy (`"building"`, then `"ready"`).
- A cancelled sorted read that was making the copy (`copy_mode="on_sort"`)
  leaves `"none"`, not `"failed"`: the next sorted read makes it.
- When a copy cannot be made, the logger `awesome_datatable_large`
  (standard `logging`) writes a `WARNING` with the path of the copy and
  the exception (with its traceback), and reads go on with the table
  itself. No other change of state is logged.

A note for the page, beside the read route:

```python
# The note to show while sorted and filtered reads are slow; None once the
# copy is ready, or when there is none to wait for.
COPY_NOTES = {
    "waiting": "Preparing faster sorting (waiting for another table)...",
    "building": "Preparing faster sorting...",
    "failed": "Sorting stays slow for this table.",
}


def copy_note() -> str | None:
    return COPY_NOTES.get(reader.copy_state())
```

### Cancelling

`cancel(seq)` stops the read of `seq` that is running: `read` then returns
`CancelledResponse(seq)` at once, without waiting for polars to stop, and
polars stops the query at its earliest convenience. A `seq` whose read has
ended, or never started, is not cancelled (`False`); a read for which
`cancel` returned `True` always returns `CancelledResponse`, even when its
result arrived at the same time. Of two reads of the
same `seq` at the same time, the later replaces the earlier, and `cancel`
stops the later. The component only offers this entry: stopping work that
does not stop (by killing a child process that reads) is the application's
part.

Reads and summaries share the `seq` of `cancel`. A cancelled
`column_stats` returns `CancelledResponse(seq)` at once (it waits in steps
of 5ms), but the counting goes on to its end and its summary is kept, so
the column's menu opened again shows it at once.

### Page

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
  [Routes of an application](#routes-of-an-application)). The `POST`s send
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
  chosen by measurement (`docs/spec.md`, "フィルタだけの先読み").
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
  column is out of view.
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
  `Loading…` until the summary arrives; it keeps the summary by column and
  filters for the table's life and does not ask again. Closing the menu before the summary arrives aborts the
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
| `setExpressionFilter(text)` | Replaces the expression filter (`null` or a blank text removes it) and reads again from the top; see [Expression filter](#expression-filter). |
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
(see [CSS variables](#css-variables)):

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

Two variables are its own, with defaults on `:where(.dt-large,
.dt-large-column-index)`:

| Variable | Use |
| --- | --- |
| `--dt-large-row-height` | Height of a row (default `1.75rem`, about a row of the htmx table); the header is two rows high. A larger `--dt-cell-padding` or font needs a larger row. |
| `--dt-large-index-width` | Width of the row number column (default `7rem`). |

The script reads them in pixels before drawing and again when the
element's size changes.

### Column index

`column_index.js` lists every column of the table with a search; a single
click on an item scrolls the table to that column. Mount it on another
empty element with the table's handle:

```html
<div id="index"></div>
<div id="table"></div>
<script type="module">
  import { mountLargeTable } from "/static/large/large_table.js";
  import { mountColumnIndex } from "/static/large/column_index.js";

  const table = mountLargeTable(document.getElementById("table"), {
    infoUrl: "/large/info",
    readUrl: "/large/read",
    statsUrl: "/large/stats",
    cancelUrl: "/large/cancel",
  });
  const index = mountColumnIndex(document.getElementById("index"), table, {
    jumpable: true,
    describe: (column, position) => null, // e.g. the expression of an added column
  });
  index.setJumpable(false); // e.g. jump only while the table fills the screen
  index.setShown([1, 3, 5]); // e.g. only the added columns; null lists every column
</script>
```

- It does not import `large_table.js`; it uses only the handle's `ready`
  (for the columns) and `scrollToColumn` (for the jump). An application
  with a column list of its own can skip it and call
  `table.scrollToColumn(position, { highlight: true })` itself.
- The element gets the classes `dt-root` and `dt-large-column-index`.
- A search box (`Search columns`), the number of columns found
  (`<n> of <total> columns`), and the list of their names and types, in the
  input's order. Only the items in view are drawn, so 100,000 columns stay
  light.
- The search keeps the columns whose name holds every word of the box, as
  the htmx table's search does: words separated by whitespace, case
  ignored. An empty box lists every column. It narrows on every input.
- While the index is jumpable, a left click on an item (a single click)
  scrolls the table so that the column is just right of the row numbers,
  leaves the rows in view, and highlights its header for 1.5 seconds. A
  later click wins. While it is not jumpable, a click does nothing and
  sends nothing. Right clicks and drags do not jump; there is no key or
  double click for it.
- The application decides when the index is jumpable: `options.jumpable`
  (default `true`) at first, then `setJumpable(on)`.
- `setShown(positions)` keeps only the columns at the given positions
  (indices of `TableInfo.columns`, an array or a `Set`), such as the columns
  the application added; `null` (the default) keeps every column. It
  combines with the search (a column must pass both), keeps the input's
  order, and the count reads `<n> of <total> columns` with `<n>` the columns
  left and `<total>` every column of the table. It can be called before the
  columns arrive.
- `options.describe(column, position)` returns a text to add to an item's
  `title`, on the line after its name and type (and before the jump hint),
  such as the expression of an added column; `null`, `undefined`, or an
  empty string adds nothing. `column` is the entry of `TableInfo.columns`
  (`name`, `type`). It is called each time an item is drawn.
- `Failed to load the columns.` shows when the table's `ready` is rejected.

The handle that `mountColumnIndex` returns:

| Member | Use |
| --- | --- |
| `setJumpable(on)` | Turns the jump by a click on or off; the items drawn get their new `title` at once. |
| `jumpable()` | Whether a click jumps now. |
| `setShown(positions)` | Keeps only the columns at `positions` (an array or a `Set` of indices of `TableInfo.columns`), together with the search; `null` keeps every column. The list goes back to its top. |
| `destroy()` | Stops listening and empties the element. |

Elements and classes of the column index:

| Selector | Element |
| --- | --- |
| `.dt-root.dt-large-column-index` | The element the application gave. |
| `.dt-large-index-search` | The search box (`type="search"`, `aria-label` and `placeholder` `Search columns`). |
| `.dt-large-index-count` | `<n> of <total> columns`. |
| `.dt-large-index-status` | `role="status"`: `Failed to load the columns.`; empty otherwise. |
| `.dt-large-index-list` | The scrolled list (`role="list"`, as high as `--dt-max-height` at most); `.dt-large-index-jumpable` while a click jumps (a pointer cursor on the items). |
| `.dt-large-index-item` | A column (`role="listitem"`, as high as `--dt-large-row-height`, `data-column`: the column's position) with `.dt-large-index-name` and `.dt-large-index-type`; `title` is `<name> (<type>)`, followed by a line with the text of `describe` when it returns one, and by a line `Click to scroll the table to this column` while a click jumps. |
| `.dt-large-index-probe` | A hidden element sized by `--dt-large-row-height`, which the script measures. |

The column's position, for the application's own handling of an event
(such as a menu on `contextmenu`), is `data-column` (the index of the column
in `TableInfo.columns`) on a column's header cell (`.dt-large-colhead`), on
its menu button (`.dt-large-menu-button`), and on an item of the column
index (`.dt-large-index-item`). Applications may read these attributes:

```js
document.addEventListener("contextmenu", (event) => {
  const cell = event.target.closest(".dt-large-colhead, .dt-large-index-item");
  if (cell !== null) {
    event.preventDefault();
    openMyMenu(Number(cell.dataset.column), event.clientX, event.clientY);
  }
});
```

Neither the table nor the column index makes a context menu or listens to
`contextmenu`; the browser's default stays until the application prevents it.

### Routes of an application

The component has no routes; the application adds them with its own
framework. A sketch, whatever the framework:

```python
import json

from awesome_datatable_large import CancelRequest, ColumnStatsRequest, ReadRequest


def table_info() -> str:
    return json.dumps(reader.info().to_json())


def read_cells(body: bytes) -> tuple[int, str]:
    try:
        request = ReadRequest.from_json(json.loads(body))
        response = reader.read(request)
    except ValueError as error:  # also invalid JSON, a sort or filter that does not fit, or a rejected expression
        return 400, json.dumps({"error": str(error)})
    return 200, json.dumps(response.to_json())


def column_summary(body: bytes) -> tuple[int, str]:
    try:
        request = ColumnStatsRequest.from_json(json.loads(body))
        response = reader.column_stats(request)
    except ValueError as error:  # also invalid JSON, a column past the end, or a bad view
        return 400, json.dumps({"error": str(error)})
    return 200, json.dumps(response.to_json())


def cancel_read(body: bytes) -> str:
    seq = CancelRequest.from_json(json.loads(body)).seq
    return json.dumps({"cancelled": reader.cancel(seq)})
```

Run `read_cells` and `column_summary` on a worker thread (not on the event
loop) so that a cancel request can arrive while a read or a summary runs
(the first read of a sort of 100 million rows takes seconds). Map
`ValueError` to status 400: the page then shows
`Failed to apply the sort or filter.` and puts its previous state back.

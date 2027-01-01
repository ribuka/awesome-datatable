# Usage

How to put a table in an application: what it needs, the steps, the settings of a column, and the query parameters.

## Requirements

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
  columns, read in ranges as JSON (see [Large tables](large/README.md)).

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
     [Elements and classes](styling.md#elements-and-classes)).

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

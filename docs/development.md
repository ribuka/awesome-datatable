# Development

For people changing this repository: the checks and the tests, who files issues, and what each file holds.

```sh
uv sync
uv run -m ruff check .
uv run -m ty check
uv run -m pytest
uv run -m pytest -m e2e -n 4   # browser tests (needs Chrome)
```

CI runs all of them on every pull request to `main`; the browser tests are
split into two jobs that run at the same time (`E2E (1/2)` and `E2E (2/2)`).
Each job runs one half with `--shard I/N` (`tests/conftest.py`), which deals
the selected tests out to N shards in turn and runs only the I-th; without it,
pytest runs all of them.

The rules that ruff checks besides its default ones are set in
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
`tests/e2e/demo_static/`. `test_quickstart.py` opens
`examples/quickstart.py` instead, which serves the same htmx file. A test changes fields of the table's settings with
the `table_config` marker, such as
`@pytest.mark.table_config(page_size=2, max_selected=2)`. The development
dependencies (Starlette, uvicorn, Playwright, pytest-playwright,
pytest-xdist) are not dependencies of the package. Without Chrome installed,
run `uv run -m playwright install chrome` first.

## Issues

Only the owner and the owner's bots file issues here. An issue opened by
anyone else is closed and locked automatically
(`.github/workflows/close-outside-issues.yml`).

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
| `histograms.py` | `count_histograms`: the distribution of each column under its name (`Histogram` of bins, or `TopValues`) over every row; `count_column_histograms`: the same for the columns named by a list (the body of `count_histograms`, which the large table's reader calls for one column); `top_values`: the most frequent of a column's counted values up to a limit, which the large table's reader calls with its own limit; `mark_histograms`: the bins and values a state's filters keep (`in_filter`); `integer_bins` and `float_bins`. |
| `chips.py` | `FilterChip` and `filter_chips`: the column filters in use as chips above the table. |
| `counts.py` | `ColumnCounts` and `count_values`: rows of each choice value and null values per filtered column, for the column menus; `value_counts` and `counts_by_value`: the rows of each value of a column as text, which `histograms.py` also uses for its top values. |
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
| `messages.py` | The requests and responses and their JSON values: `ReadRequest`, `ReadResponse`, `ColumnInfo`, `TableInfo`, `ColumnStatsRequest`, `ColumnStatsResponse` (with `StatsHistogram`, `StatsBin`, `StatsValue`), `CancelRequest`, and `CancelledResponse`. | Not imported |
| `reader.py` | `LargeTableReader`: reads a range of rows by a range of columns of a `LazyFrame` or of Parquet files, counts a column's summary once and keeps it, and cancels a running read or summary. Not re-exported by `__init__.py`. | Imported |

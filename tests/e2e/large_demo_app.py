"""A Starlette app serving one large table to the E2E tests.

It is only for the tests: one page that mounts ``large_table.js`` over a
``LargeTableReader`` with ``column_index.js`` on its left, a page that shows the
htmx table of ``demo_app`` above the large table (``/theme``), the routes of the
reader (``/large/info``, ``/large/read``, ``/large/stats``, ``/large/cancel``),
and the static files of both packages and htmx. ``demo_compile_expression``
is the ``compile_expression`` of the readers it serves. Run by hand over Parquet files with
``uv run --directory tests/e2e -m large_demo_app <file>... --cache-dir <dir>``
(the paths are read from ``tests/e2e``).
"""

from __future__ import annotations

import argparse
import json
import operator
import os
import re
from collections.abc import Sequence
from pathlib import Path

import polars as pl
import uvicorn
from demo_app import DATATABLE_STATIC_URL, DEMO_DIR, demo_config, demo_frame
from jinja2 import DictLoader, Environment
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles
from starlette.templating import Jinja2Templates

from awesome_datatable import STATIC_DIR as TABLE_STATIC_DIR
from awesome_datatable import (
    apply_state,
    configure_environment,
    parse_state,
    summarize_table,
)
from awesome_datatable_large import (
    STATIC_DIR,
    CancelRequest,
    ColumnStatsRequest,
    ReadRequest,
)
from awesome_datatable_large.reader import LargeTableReader

LARGE_STATIC_URL = "/static/large"
INFO_URL = "/large/info"
READ_URL = "/large/read"
STATS_URL = "/large/stats"
CANCEL_URL = "/large/cancel"
THEME_URL = "/theme"
# Rows of the tall demo table: 1,000,000 rows of 28px are higher than the
# 8,000,000px that large_table.js scrolls without mapping by ratio.
TALL_ROWS = 1_000_000
# Rows and columns of the wide demo table.
WIDE_ROWS = 200
WIDE_COLUMNS = 2_000
# Values of the category column of the tall demo table, each on as many rows.
TALL_KINDS = 8
# Columns of the very wide demo table (one row), for the column index.
VERY_WIDE_COLUMNS = 100_000
# Names of the columns of the ten-column demo table: words that a search can
# tell apart (no name holds another).
TEN_COLUMN_NAMES = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine")
TEN_COLUMNS = len(TEN_COLUMN_NAMES)
# The only form of expression that demo_compile_expression takes.
EXPRESSION_FORM = re.compile(r"(?P<column>\w+)\s*(?P<operator>[<>]=?|==|!=)\s*(?P<number>-?\d+(?:\.\d+)?)")
EXPRESSION_OPERATORS = {
    "<": operator.lt,
    "<=": operator.le,
    ">": operator.gt,
    ">=": operator.ge,
    "==": operator.eq,
    "!=": operator.ne,
}

PAGE = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Large table</title>
  <link rel="icon" href="data:,">
  <link rel="stylesheet" href="{LARGE_STATIC_URL}/large_table.css">
  <style>
    .layout {{ display: flex; gap: 1rem; align-items: flex-start; }}
    #index {{ flex: none; width: 16rem; }}
    #table {{ flex: 1; min-width: 0; }}
  </style>
</head>
<body>
  <main>
    <h1>Large table</h1>
    <div class="layout">
      <div id="index"></div>
      <div id="table"></div>
    </div>
  </main>
  <script type="module">
    import {{ mountLargeTable }} from "{LARGE_STATIC_URL}/large_table.js";
    import {{ mountColumnIndex }} from "{LARGE_STATIC_URL}/column_index.js";

    window.largeTableErrors = [];
    window.largeTable = mountLargeTable(document.getElementById("table"), {{
      infoUrl: "{INFO_URL}",
      readUrl: "{READ_URL}",
      statsUrl: "{STATS_URL}",
      cancelUrl: "{CANCEL_URL}",
      onError: (message) => window.largeTableErrors.push(message),
    }});
    window.columnIndex = mountColumnIndex(document.getElementById("index"), window.largeTable);
  </script>
</body>
</html>
"""


# Both tables on one page, each with its own style sheet, the htmx table first.
THEME_PAGE = (
    """{% from "datatable/macros.html" import assets, container, fragment %}<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Both tables</title>
  <link rel="icon" href="data:,">
  <script src="/static/htmx.min.js"></script>
  {{ assets() }}
  <link rel="stylesheet" href="LARGE_STATIC_URL/large_table.css">
</head>
<body>
  <main>
    <h1>Both tables</h1>
    {% call container(table) %}{{ fragment(table, view) }}{% endcall %}
    <div id="table"></div>
  </main>
  <script type="module">
    import { mountLargeTable } from "LARGE_STATIC_URL/large_table.js";

    window.largeTable = mountLargeTable(document.getElementById("table"), {
      infoUrl: "INFO_URL",
      readUrl: "READ_URL",
      statsUrl: "STATS_URL",
      cancelUrl: "CANCEL_URL",
    });
  </script>
</body>
</html>
"""
    .replace("LARGE_STATIC_URL", LARGE_STATIC_URL)
    .replace("INFO_URL", INFO_URL)
    .replace("READ_URL", READ_URL)
    .replace("STATS_URL", STATS_URL)
    .replace("CANCEL_URL", CANCEL_URL)
)


def tall_frame() -> pl.DataFrame:
    """Return the tall demo table: ``TALL_ROWS`` rows by 7 columns.

    Returns
    -------
    pl.DataFrame
        ``row`` (the row's position, int64), ``value`` (float), ``name``
        (string), ``time`` (datetime), ``flag`` (bool), ``maybe`` (int64,
        missing on every third row), and ``kind`` (categorical,
        ``kind-<row % TALL_KINDS>``).
    """
    row = pl.int_range(TALL_ROWS, dtype=pl.Int64)
    return pl.select(
        row=row,
        value=row.cast(pl.Float64) / 4,
        name=pl.format("name-{}", row),
        time=pl.datetime(2026, 1, 1) + pl.duration(seconds=row),
        flag=row % 2 == 0,
        maybe=pl.when(row % 3 == 0).then(None).otherwise(row),
        kind=pl.format("kind-{}", row % TALL_KINDS).cast(pl.Categorical),
    )


def wide_frame() -> pl.DataFrame:
    """Return the wide demo table: ``WIDE_ROWS`` rows by ``WIDE_COLUMNS`` columns.

    Returns
    -------
    pl.DataFrame
        Columns ``c0000`` to ``c1999`` whose values are ``<row>-<column>``.
    """
    rows = pl.int_range(WIDE_ROWS).cast(pl.String)
    return pl.select(
        pl.concat_str(rows, pl.lit(f"-{column}")).alias(f"c{column:04d}")
        for column in range(WIDE_COLUMNS)
    )


def very_wide_frame() -> pl.LazyFrame:
    """Return the very wide demo table: 1 row by ``VERY_WIDE_COLUMNS`` columns.

    Returns
    -------
    pl.LazyFrame
        Columns ``c000000`` to ``c099999`` (int64), each holding its position.
    """
    return pl.LazyFrame({f"c{column:06d}": [column] for column in range(VERY_WIDE_COLUMNS)})


def no_rows_frame() -> pl.LazyFrame:
    """Return a table of 0 rows by 3 columns.

    Returns
    -------
    pl.LazyFrame
        Columns ``a`` (int64), ``b`` (string), and ``c`` (float) without rows.
    """
    return pl.LazyFrame(schema={"a": pl.Int64, "b": pl.String, "c": pl.Float64})


def no_columns_frame() -> pl.LazyFrame:
    """Return a table of 3 rows by 0 columns.

    Returns
    -------
    pl.LazyFrame
        Three rows without columns.
    """
    return pl.DataFrame(height=3).lazy()


def ten_columns_frame() -> pl.LazyFrame:
    """Return a table of 3 rows by ``TEN_COLUMNS`` columns, for narrowing the column index.

    Returns
    -------
    pl.LazyFrame
        Columns named by the words ``TEN_COLUMN_NAMES`` (int64), each
        holding its position on every row.
    """
    return pl.LazyFrame({name: [position] * 3 for position, name in enumerate(TEN_COLUMN_NAMES)})


def demo_compile_expression(text: str) -> pl.Expr:
    """Return the polars expression of an expression filter of the demo.

    It takes only ``<column> <operator> <number>``, as an application would
    check the text of its users before making an expression of it.

    Parameters
    ----------
    text : str
        Text of the expression filter, such as ``"row < 10"``.

    Returns
    -------
    pl.Expr
        The comparison of the column with the number.

    Raises
    ------
    ValueError
        If the text is not of that form.
    """
    found = EXPRESSION_FORM.fullmatch(text)
    if found is None:
        raise ValueError(f"Only <column> <operator> <number> is allowed, not {text!r}.")
    number = float(found["number"]) if "." in found["number"] else int(found["number"])
    return EXPRESSION_OPERATORS[found["operator"]](pl.col(found["column"]), number)


def _reader(request: Request) -> LargeTableReader:
    """Return the reader of the app serving a request."""
    return request.app.state.reader


def page(_request: Request) -> HTMLResponse:
    """Return the page mounting the large table.

    Returns
    -------
    HTMLResponse
        The page, whose ``window.largeTable`` is the table's handle and
        ``window.columnIndex`` the column index's handle.
    """
    return HTMLResponse(PAGE)


def theme_page(request: Request) -> HTMLResponse:
    """Return the page showing the htmx table of ``demo_app`` above the large table.

    The htmx table comes with its first fragment and needs no request; it
    is there only to be compared with the large table.

    Parameters
    ----------
    request : Request
        Current request.

    Returns
    -------
    HTMLResponse
        The page, whose ``window.largeTable`` is the large table's handle.
    """
    config = demo_config()
    frame = demo_frame()
    view = apply_state(frame, parse_state({}, config), config, summarize_table(frame, config))
    templates: Jinja2Templates = request.app.state.templates
    return templates.TemplateResponse(request, "theme.html", {"table": config, "view": view})


def info(request: Request) -> JSONResponse:
    """Return the size of the table and its columns.

    Parameters
    ----------
    request : Request
        Current request.

    Returns
    -------
    JSONResponse
        ``TableInfo`` as JSON.
    """
    return JSONResponse(_reader(request).info().to_json())


async def read(request: Request) -> JSONResponse:
    """Read a range of rows by a range of columns on a worker thread.

    Parameters
    ----------
    request : Request
        Current request, whose body is a ``ReadRequest`` as JSON.

    Returns
    -------
    JSONResponse
        ``ReadResponse`` or ``CancelledResponse`` as JSON, or status 400 with
        the error for an invalid request (also a sort or filter that does
        not fit the table, and a rejected expression filter).
    """
    try:
        read_request = ReadRequest.from_json(json.loads(await request.body()))
        response = await run_in_threadpool(_reader(request).read, read_request)
    except ValueError as error:  # also invalid JSON
        return JSONResponse({"error": str(error)}, status_code=400)
    return JSONResponse(response.to_json())


async def stats(request: Request) -> JSONResponse:
    """Return the summary of a column on a worker thread.

    Parameters
    ----------
    request : Request
        Current request, whose body is a ``ColumnStatsRequest`` as JSON.

    Returns
    -------
    JSONResponse
        ``ColumnStatsResponse`` or ``CancelledResponse`` as JSON, or status
        400 with the error for an invalid request (also a column past the
        end).
    """
    try:
        stats_request = ColumnStatsRequest.from_json(json.loads(await request.body()))
        response = await run_in_threadpool(_reader(request).column_stats, stats_request)
    except ValueError as error:  # also invalid JSON
        return JSONResponse({"error": str(error)}, status_code=400)
    return JSONResponse(response.to_json())


async def cancel(request: Request) -> JSONResponse:
    """Cancel the read or the column summary of a ``seq``.

    Parameters
    ----------
    request : Request
        Current request, whose body is a ``CancelRequest`` as JSON.

    Returns
    -------
    JSONResponse
        ``{"cancelled": <bool>}``, or status 400 for an invalid request.
    """
    try:
        cancel_request = CancelRequest.from_json(json.loads(await request.body()))
    except ValueError as error:
        return JSONResponse({"error": str(error)}, status_code=400)
    return JSONResponse({"cancelled": _reader(request).cancel(cancel_request.seq)})


def create_large_app(reader: LargeTableReader) -> Starlette:
    """Create the demo app showing a reader's table.

    Parameters
    ----------
    reader : LargeTableReader
        Reader of the table.

    Returns
    -------
    Starlette
        The app serving the page at ``/``, both tables at ``THEME_URL``, the
        reader at ``INFO_URL``, ``READ_URL``, ``STATS_URL``, and
        ``CANCEL_URL``, ``STATIC_DIR`` at ``LARGE_STATIC_URL``, the htmx
        table's static files at ``DATATABLE_STATIC_URL``, and htmx under
        ``/static``.
    """
    environment = Environment(loader=DictLoader({"theme.html": THEME_PAGE}), autoescape=True)
    configure_environment(environment, static_url=DATATABLE_STATIC_URL)
    app = Starlette(
        routes=[
            Route("/", page),
            Route(THEME_URL, theme_page),
            Route(INFO_URL, info),
            Route(READ_URL, read, methods=["POST"]),
            Route(STATS_URL, stats, methods=["POST"]),
            Route(CANCEL_URL, cancel, methods=["POST"]),
            Mount(LARGE_STATIC_URL, StaticFiles(directory=STATIC_DIR)),
            Mount(DATATABLE_STATIC_URL, StaticFiles(directory=TABLE_STATIC_DIR)),
            Mount("/static", StaticFiles(directory=DEMO_DIR / "demo_static")),
        ]
    )
    app.state.reader = reader
    app.state.templates = Jinja2Templates(env=environment)
    return app


def main(argv: Sequence[str] | None = None) -> None:
    """Serve the demo app over Parquet files with uvicorn.

    Parameters
    ----------
    argv : Sequence[str] or None
        Command line arguments: the Parquet files, ``--cache-dir``, and
        ``--port``; ``None`` reads ``sys.argv``.
    """
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("files", nargs="+", type=Path, help="Parquet files read as one table")
    parser.add_argument("--cache-dir", type=Path, required=True, help="existing directory for the caches")
    parser.add_argument("--port", type=int, default=8000)
    arguments = parser.parse_args(argv)
    reader = LargeTableReader(
        [os.fspath(path) for path in arguments.files],
        cache_dir=arguments.cache_dir,
        compile_expression=demo_compile_expression,
    )
    try:
        uvicorn.run(create_large_app(reader), host="127.0.0.1", port=arguments.port)
    finally:
        reader.close()


if __name__ == "__main__":
    main()


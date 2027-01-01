"""A page with one table of sample rows, the example of the README's Quickstart.

Run it with ``uv run examples/quickstart.py`` and open http://127.0.0.1:8000.
``docs/usage.md`` explains each step.
"""

from __future__ import annotations

from pathlib import Path

import polars as pl
import uvicorn
from jinja2 import DictLoader, Environment
from starlette.applications import Starlette
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import HTMLResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from awesome_datatable import (
    STATIC_DIR,
    ColumnConfig,
    TableConfig,
    apply_state,
    configure_environment,
    parse_state,
    summarize_table,
)

# The directory of the repository's own copy of htmx; an application serves its own.
HTMX_DIR = Path(__file__).parents[1] / "tests" / "e2e" / "demo_static"

PAGE = """{% from "datatable/macros.html" import assets, container %}<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>awesome-datatable quickstart</title>
  <link rel="icon" href="data:,">
  <script src="/static/htmx.min.js"></script>
  {{ assets() }}
</head>
<body>{{ container(config) }}</body>
</html>
"""
FRAGMENT = """{% from "datatable/macros.html" import fragment %}
{{ fragment(config, view) }}
"""

# The rows, and what the table shows of them.
N_ROWS = 1000
frame = pl.DataFrame(
    {
        "name": [f"run-{i:04}" for i in range(N_ROWS)],
        "lot": [("A", "B", "C")[i % 3] for i in range(N_ROWS)],
        "yield_pct": [80 + i * 7 % 200 / 10 for i in range(N_ROWS)],
    }
)
config = TableConfig(
    table_id="runs",
    columns=(
        ColumnConfig("name", filter="text"),
        ColumnConfig("lot", filter="choice"),
        ColumnConfig("yield_pct", label="yield (%)", filter="number"),
    ),
    url="/runs",
    page_size=100,
    search=True,
    histograms=True,
)
summary = summarize_table(frame, config)

templates = Environment(
    loader=DictLoader({"page.html": PAGE, "fragment.html": FRAGMENT}), autoescape=True
)
configure_environment(templates, static_url="/datatable")


def page(_request: Request) -> HTMLResponse:
    """Return the page, whose table loads its rows from ``/runs``."""
    return HTMLResponse(templates.get_template("page.html").render(config=config))


def runs(request: Request) -> HTMLResponse:
    """Return the rows that the query parameters ask for."""
    try:
        state = parse_state(request.query_params, config)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    view = apply_state(frame, state, config, summary)
    return HTMLResponse(templates.get_template("fragment.html").render(config=config, view=view))


app = Starlette(
    routes=[
        Route("/", page),
        Route("/runs", runs),
        Mount("/datatable", StaticFiles(directory=STATIC_DIR)),
        Mount("/static", StaticFiles(directory=HTMX_DIR)),
    ]
)

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8000)

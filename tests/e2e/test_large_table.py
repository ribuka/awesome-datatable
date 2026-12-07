"""Browser tests of the large table: virtual scrolling both ways, stale responses, and cancels."""

from __future__ import annotations

import json
import math
import re
import time
from collections.abc import Callable

import pytest
from large_demo_app import CANCEL_URL, READ_URL, TALL_ROWS, WIDE_COLUMNS
from playwright.sync_api import Locator, Page, Request, Route, expect

pytestmark = pytest.mark.e2e

# Rows and columns read beyond the view on each side (R3 in docs/spec.md).
READ_AHEAD_ROWS = 1000
READ_AHEAD_COLUMNS = 50


def _wait_for(page: Page, check: Callable[[], bool], timeout_ms: float = 5000) -> None:
    """Wait until a check on the test's side holds, failing after a timeout."""
    deadline = time.monotonic() + timeout_ms / 1000
    while not check():
        assert time.monotonic() < deadline, "the condition did not hold in time"
        page.wait_for_timeout(50)


def _read_bodies(page: Page) -> list[dict]:
    """Collect the JSON bodies of the read requests the page sends from now on."""
    bodies: list[dict] = []

    def on_request(request: Request) -> None:
        """Record the body of a read request."""
        if request.url.endswith(READ_URL):
            bodies.append(json.loads(request.post_data or "null"))

    page.on("request", on_request)
    return bodies


def _cancel_bodies(page: Page) -> list[dict]:
    """Collect the JSON bodies of the cancel requests the page sends from now on."""
    bodies: list[dict] = []

    def on_request(request: Request) -> None:
        """Record the body of a cancel request."""
        if request.url.endswith(CANCEL_URL):
            bodies.append(json.loads(request.post_data or "null"))

    page.on("request", on_request)
    return bodies


def _open(page: Page, url: str) -> None:
    """Open the demo page and wait for the table information."""
    page.goto(url)
    page.evaluate("() => window.largeTable.ready")


def _row(page: Page, row: int) -> Locator:
    """Return the line of a row of the table (its position counted from 0)."""
    return page.locator(f'.dt-large-grid [role="row"][aria-rowindex="{row + 2}"]')


def _cell(page: Page, row: int, column: int) -> Locator:
    """Return the value cell of a row and a column (positions counted from 0)."""
    return _row(page, row).locator(f'[role="gridcell"][aria-colindex="{column + 2}"]')


def _data_rows(page: Page) -> Locator:
    """Return the drawn lines of the rows, without the header."""
    return page.locator('.dt-large-grid [role="row"]:not([aria-rowindex="1"])')


def _top_row(page: Page) -> int:
    """Return the position of the first row drawn."""
    return int(_data_rows(page).first.get_attribute("aria-rowindex")) - 2


def _next_frames(page: Page) -> None:
    """Wait for two animation frames of the page, so that a scheduled draw has run."""
    page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")


def _box(locator: Locator) -> dict[str, float]:
    """Return the bounding box of an element, which must be shown."""
    box = locator.bounding_box()
    assert box is not None
    return box


def _scroll(page: Page, script: str) -> None:
    """Run a script on the scroll box (``box``), such as setting its scrollTop."""
    page.locator(".dt-large-scroll").evaluate(f"box => {{ {script}; }}")


def test_first_read_is_the_view_widened(page: Page, large_server_url: str) -> None:
    """The first read asks for the rows in view and 1,000 more, and all 7 columns (cut at the end)."""
    # Wide enough for the column index and all 7 columns beside it.
    page.set_viewport_size({"width": 1800, "height": 720})
    bodies = _read_bodies(page)
    _open(page, large_server_url)

    expect(_cell(page, 0, 0)).to_have_text("0")
    visible = _data_rows(page).count()
    assert 0 < visible < 100
    assert bodies[0] == {"seq": 1, "rows": [0, visible + READ_AHEAD_ROWS], "columns": [0, 7]}
    grid = page.locator(".dt-large-grid")
    expect(grid).to_have_attribute("role", "grid")
    expect(grid).to_have_attribute("aria-rowcount", str(TALL_ROWS + 1))
    expect(grid).to_have_attribute("aria-colcount", "8")
    expect(page.locator(".dt-large-corner")).to_have_text(f"{TALL_ROWS} rows")
    expect(page.locator("#table")).to_have_class(re.compile(r"\bdt-root\b.*\bdt-large\b"))
    expect(page.locator('[role="columnheader"]')).to_have_text(
        [
            f"{TALL_ROWS} rows",
            "row i64",
            "value f64",
            "name str",
            "time datetime[μs]",
            "flag bool",
            "maybe i64",
            "kind cat",
        ]
    )
    # Row 0 of `maybe` is missing: an empty cell marked null, with no title.
    expect(_cell(page, 0, 5)).to_have_text("")
    expect(_cell(page, 0, 5)).to_have_class(re.compile(r"\bdt-large-null\b"))
    expect(_cell(page, 1, 5)).to_have_text("1")
    expect(_cell(page, 1, 2)).to_have_attribute("title", "name-1")
    expect(_row(page, 1).locator('[role="rowheader"]')).to_have_text("1")
    expect(page.locator("#table")).not_to_have_attribute("aria-busy", "true")


def test_tall_table_scrolls_to_its_last_row(page: Page, large_server_url: str) -> None:
    """A table higher than the scroll limit shows its last row at the bottom, and the right rows midway."""
    _open(page, large_server_url)
    expect(_cell(page, 0, 0)).to_have_text("0")
    spacer_height = page.locator(".dt-large-spacer").evaluate("spacer => spacer.offsetHeight")
    assert spacer_height == 8_000_000

    _scroll(page, "box.scrollTop = box.scrollHeight")

    last = _cell(page, TALL_ROWS - 1, 0)
    expect(last).to_have_text(str(TALL_ROWS - 1))
    grid = _box(page.locator(".dt-large-grid"))
    assert _box(last)["y"] + _box(last)["height"] <= grid["y"] + grid["height"] + 1

    page.evaluate("() => window.largeTable.scrollToRow(500000)")

    expect(_cell(page, 500000, 0)).to_have_text("500000")
    assert _top_row(page) == 500000
    expect(_row(page, 500000).locator('[role="rowheader"]')).to_have_text("500000")
    head = _box(page.locator(".dt-large-head"))
    assert abs(_box(_cell(page, 500000, 0))["y"] - (head["y"] + head["height"])) <= 1


def test_wheel_moves_a_scaled_table_by_rows(page: Page, large_server_url: str) -> None:
    """On a table mapped by ratio, the wheel moves by rows, not by the pixels of the spacer."""
    _open(page, large_server_url)
    page.evaluate("() => window.largeTable.scrollToRow(500000)")
    expect(_cell(page, 500000, 0)).to_have_text("500000")
    row_height = _box(_cell(page, 500000, 0))["height"]

    page.locator(".dt-large-grid").hover()
    page.mouse.wheel(0, 3 * row_height)

    expect(_cell(page, 500003, 0)).to_have_text("500003")
    _wait_for(page, lambda: _top_row(page) == 500003)


def test_wheel_moves_a_row_where_a_pixel_spans_rows(page: Page, large_server_url: str) -> None:
    """With 100,000,000 rows (about 12 rows a pixel), one row of wheel moves one row, not the box's pixels."""
    total_rows = 100_000_000

    def answer_info(route: Route) -> None:
        """Answer a table of 100,000,000 rows by one column."""
        route.fulfill(json={"total_rows": total_rows, "total_columns": 1, "columns": [{"name": "row", "type": "i64"}]})

    def answer_read(route: Route) -> None:
        """Answer each row's position as its cell."""
        body = json.loads(route.request.post_data)
        start, stop = body["rows"]
        route.fulfill(
            json={
                "seq": body["seq"],
                "total_rows": total_rows,
                "total_columns": 1,
                "rows": [start, stop],
                "columns": [{"name": "row", "type": "i64"}],
                "cells": [[str(row) for row in range(start, stop)]],
                "row_numbers": list(range(start, stop)),
            }
        )

    page.route("**/large/info", answer_info)
    page.route(f"**{READ_URL}", answer_read)
    _open(page, large_server_url)
    page.evaluate("() => window.largeTable.scrollToRow(50000000)")
    expect(_cell(page, 50000000, 0)).to_have_text("50000000")
    row_height = _box(_cell(page, 50000000, 0))["height"]
    page.locator(".dt-large-grid").hover()

    for row in range(50000001, 50000004):
        page.mouse.wheel(0, row_height)
        expect(_cell(page, row, 0)).to_have_text(str(row))
        _wait_for(page, lambda row=row: _top_row(page) == row)
    _next_frames(page)
    assert _top_row(page) == 50000003


@pytest.mark.large_table("wide")
def test_wide_table_scrolls_to_a_column(page: Page, large_server_url: str) -> None:
    """``scrollToColumn`` puts a column just right of the row numbers, drawing only the cells in view."""
    _open(page, large_server_url)
    expect(_cell(page, 0, 0)).to_have_text("0-0")

    page.evaluate("() => window.largeTable.scrollToColumn(1500)")

    header = page.locator('[role="columnheader"][aria-colindex="1502"]')
    expect(header).to_have_text("c1500 str")
    expect(_cell(page, 0, 1500)).to_have_text("0-1500")
    corner = _box(page.locator(".dt-large-corner"))
    assert abs(_box(header)["x"] - (corner["x"] + corner["width"])) <= 1
    rows = _data_rows(page).count()
    columns = page.locator('[role="columnheader"]').count() - 1
    grid_width = _box(page.locator(".dt-large-grid"))["width"]
    assert columns <= math.ceil(grid_width / _box(header)["width"]) + 1
    assert page.locator('[role="gridcell"]').count() == rows * columns
    assert rows * columns < WIDE_COLUMNS * rows / 50


def test_row_numbers_are_blank_until_the_values_arrive(
    page: Page, large_server_url: str, held_routes: list[Route]
) -> None:
    """Without a view, the row numbers of rows not yet read are blank, then ``row_numbers``."""
    _open(page, large_server_url)
    expect(_cell(page, 0, 0)).to_have_text("0")
    page.route(f"**{READ_URL}", lambda route: held_routes.append(route))

    page.evaluate("() => window.largeTable.scrollToRow(500000)")

    _wait_for(page, lambda: len(held_routes) == 1)
    assert _top_row(page) == 500000
    numbers = _data_rows(page).locator('[role="rowheader"]')
    count = numbers.count()
    assert count > 0
    assert numbers.all_text_contents() == [""] * count
    held_routes[0].fallback()
    expect(_cell(page, 500000, 0)).to_have_text("500000")
    assert numbers.all_text_contents() == [str(500000 + k) for k in range(count)]


def test_stale_response_is_dropped_and_its_read_cancelled(
    page: Page, large_server_url: str, held_routes: list[Route]
) -> None:
    """A newer read aborts the held one and cancels it; the held one's late answer is not shown."""
    page.route(f"**{READ_URL}", lambda route: held_routes.append(route))
    bodies = _read_bodies(page)
    cancels = _cancel_bodies(page)
    _open(page, large_server_url)
    _wait_for(page, lambda: len(held_routes) == 1)
    expect(page.locator("#table")).to_have_attribute("aria-busy", "true")
    expect(_cell(page, 0, 0)).to_have_class(re.compile(r"\bdt-large-pending\b"))
    first = held_routes[0]
    first_seq = json.loads(first.request.post_data)["seq"]

    page.evaluate("() => window.largeTable.scrollToRow(900000)")

    _wait_for(page, lambda: len(held_routes) == 2)
    _wait_for(page, lambda: cancels == [{"seq": first_seq}])
    second = held_routes[1]
    assert json.loads(second.request.post_data)["seq"] == first_seq + 1
    second.fallback()
    expect(_cell(page, 900000, 0)).to_have_text("900000")
    expect(page.locator("#table")).not_to_have_attribute("aria-busy", "true")
    stale = {
        "seq": first_seq,
        "total_rows": TALL_ROWS,
        "total_columns": 7,
        "rows": [899000, 902000],
        "columns": [
            {"name": name, "type": "str"} for name in ["row", "value", "name", "time", "flag", "maybe", "kind"]
        ],
        "cells": [["stale"] * 3000 for _ in range(7)],
        "row_numbers": list(range(899000, 902000)),
    }
    first.fulfill(json=stale)

    page.evaluate("() => window.largeTable.scrollToRow(900001)")
    expect(_cell(page, 900001, 0)).to_have_text("900001")
    expect(page.get_by_text("stale")).to_have_count(0)
    assert [body["seq"] for body in bodies] == [first_seq, first_seq + 1]


def test_response_of_an_older_seq_is_dropped(page: Page, large_server_url: str) -> None:
    """A response carrying a seq that is not the latest leaves the cells as they are."""
    _open(page, large_server_url)
    expect(_cell(page, 0, 0)).to_have_text("0")

    def answer_old(route: Route) -> None:
        """Answer the read with the cells of an older seq."""
        body = json.loads(route.request.post_data)
        response = route.fetch()
        data = response.json()
        data["seq"] = body["seq"] - 1
        data["cells"] = [["old"] * len(column) for column in data["cells"]]
        route.fulfill(response=response, json=data)

    page.route(f"**{READ_URL}", answer_old)
    page.evaluate("() => window.largeTable.scrollToRow(500000)")

    expect(_cell(page, 500000, 0)).to_have_class(re.compile(r"\bdt-large-pending\b"))
    expect(page.locator("#table")).not_to_have_attribute("aria-busy", "true")
    expect(page.get_by_text("old")).to_have_count(0)


def test_cancelled_response_leaves_the_cells(page: Page, large_server_url: str) -> None:
    """``{"cancelled": true}`` of the latest seq changes no cell."""
    _open(page, large_server_url)
    expect(_cell(page, 0, 0)).to_have_text("0")

    def answer_cancelled(route: Route) -> None:
        """Answer the read as cancelled."""
        seq = json.loads(route.request.post_data)["seq"]
        route.fulfill(json={"seq": seq, "cancelled": True})

    page.route(f"**{READ_URL}", answer_cancelled)
    page.evaluate("() => window.largeTable.scrollToRow(500000)")

    expect(_cell(page, 500000, 0)).to_have_class(re.compile(r"\bdt-large-pending\b"))
    expect(_cell(page, 500000, 0)).to_have_text("")
    expect(page.locator("#table")).not_to_have_attribute("aria-busy", "true")
    expect(page.locator(".dt-large-status")).to_have_text("")


def test_failed_read_is_shown_until_a_read_succeeds(
    page: Page, large_server_url: str, expected_console_errors: list[str]
) -> None:
    """A read answered 500 shows "Failed to load rows."; the read of the next scroll clears it."""
    expected_console_errors.extend(["failed to load rows", "status of 500"])
    _open(page, large_server_url)
    expect(_cell(page, 0, 0)).to_have_text("0")
    page.route(f"**{READ_URL}", lambda route: route.fulfill(status=500, body="boom"))

    page.evaluate("() => window.largeTable.scrollToRow(500000)")

    status = page.locator('.dt-large-status[role="status"]')
    expect(status).to_have_text("Failed to load rows.")
    expect(_cell(page, 500000, 0)).to_have_class(re.compile(r"\bdt-large-pending\b"))
    page.unroute(f"**{READ_URL}")

    _scroll(page, "box.scrollTop += 28")

    expect(_cell(page, 500010, 0)).to_have_text("500010")
    expect(status).to_have_text("")


def test_cancel_and_destroy(page: Page, large_server_url: str, held_routes: list[Route]) -> None:
    """``cancel`` posts the cancel of the read on its way; ``destroy`` empties the root."""
    page.route(f"**{READ_URL}", lambda route: held_routes.append(route))
    cancels = _cancel_bodies(page)
    _open(page, large_server_url)
    _wait_for(page, lambda: len(held_routes) == 1)
    _next_frames(page)

    busy = page.evaluate("() => { window.largeTable.cancel(); return document.getElementById('table').ariaBusy; }")

    assert busy is None
    _wait_for(page, lambda: cancels == [{"seq": 1}])
    assert len(held_routes) == 1

    page.evaluate("() => window.largeTable.destroy()")

    expect(page.locator("#table")).to_be_empty()
    expect(page.locator("#table")).not_to_have_class(re.compile(r"\bdt-large\b"))
    assert len(cancels) == 1


@pytest.mark.large_table("no_rows")
def test_table_without_rows_draws_its_header(page: Page, large_server_url: str) -> None:
    """A table of 0 rows draws the header only and reads nothing."""
    bodies = _read_bodies(page)
    _open(page, large_server_url)

    expect(page.locator('[role="columnheader"]')).to_have_text(["0 rows", "a i64", "b str", "c f64"])
    expect(_data_rows(page)).to_have_count(0)
    _next_frames(page)
    assert bodies == []


@pytest.mark.large_table("no_columns")
def test_table_without_columns_draws_its_row_numbers(page: Page, large_server_url: str) -> None:
    """A table of 0 columns draws the row numbers only and reads nothing."""
    bodies = _read_bodies(page)
    _open(page, large_server_url)

    expect(page.locator('[role="rowheader"]')).to_have_text(["0", "1", "2"])
    expect(page.locator('[role="columnheader"]')).to_have_text(["3 rows"])
    expect(page.locator('[role="gridcell"]')).to_have_count(0)
    _next_frames(page)
    assert bodies == []

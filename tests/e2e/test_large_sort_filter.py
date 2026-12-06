"""Browser tests of the large table's sort and filters, from the column menus."""

from __future__ import annotations

import json
import time
from collections.abc import Callable

import pytest
from large_demo_app import (
    CANCEL_URL,
    INFO_URL,
    READ_URL,
    STATS_URL,
    TALL_KINDS,
    TALL_ROWS,
)
from playwright.sync_api import Locator, Page, Request, Route, expect

from awesome_datatable.formatting import format_value

pytestmark = pytest.mark.e2e

# Positions of the tall demo table's columns.
VALUE, KIND = 1, 6
# The kind chosen in the filter, and its rows (``kind-<row % TALL_KINDS>``).
CHOSEN = 3
CHOSEN_ROWS = len(range(CHOSEN, TALL_ROWS, TALL_KINDS))


def _wait_for(page: Page, check: Callable[[], bool], timeout_ms: float = 5000) -> None:
    """Wait until a check on the test's side holds, failing after a timeout."""
    deadline = time.monotonic() + timeout_ms / 1000
    while not check():
        assert time.monotonic() < deadline, "the condition did not hold in time"
        page.wait_for_timeout(50)


def _bodies(page: Page, url: str) -> list[dict]:
    """Collect the JSON bodies of the requests to a URL that the page sends from now on."""
    bodies: list[dict] = []

    def on_request(request: Request) -> None:
        """Record the body of a request to the URL."""
        if request.url.endswith(url):
            bodies.append(json.loads(request.post_data or "null"))

    page.on("request", on_request)
    return bodies


def _open(page: Page, url: str) -> None:
    """Open the demo page, wide enough for every column, and wait for the table information."""
    page.set_viewport_size({"width": 1800, "height": 720})
    page.goto(url)
    page.evaluate("() => window.largeTable.ready")


def _row(page: Page, row: int) -> Locator:
    """Return the line of a row of the table (its position counted from 0)."""
    return page.locator(f'.dt-large-grid [role="row"][aria-rowindex="{row + 2}"]')


def _cell(page: Page, row: int, column: int) -> Locator:
    """Return the value cell of a row and a column (positions counted from 0)."""
    return _row(page, row).locator(f'[role="gridcell"][aria-colindex="{column + 2}"]')


def _row_number(page: Page, row: int) -> Locator:
    """Return the row number cell of a row."""
    return _row(page, row).locator('[role="rowheader"]')


def _header(page: Page, column: int) -> Locator:
    """Return the header cell of a column."""
    return page.locator(f'.dt-large-head [role="columnheader"][aria-colindex="{column + 2}"]')


def _corner(page: Page) -> Locator:
    """Return the top left corner, which counts the rows."""
    return page.locator(".dt-large-corner")


def _menu(page: Page) -> Locator:
    """Return the column menu."""
    return page.locator(".dt-large-menu")


def _open_menu(page: Page, name: str) -> Locator:
    """Open a column's menu and return it."""
    page.get_by_role("button", name=f"{name} menu", exact=True).click()
    menu = _menu(page)
    expect(menu).to_be_visible()
    return menu


def _accent(page: Page) -> str:
    """Return the computed color of ``--dt-accent`` in the table."""
    return page.evaluate(
        """() => {
            const probe = document.createElement("span");
            probe.style.color = "var(--dt-accent)";
            document.querySelector(".dt-large").append(probe);
            const color = getComputedStyle(probe).color;
            probe.remove();
            return color;
        }"""
    )


def _name_color(page: Page, column: int) -> str:
    """Return the computed color of a column's name in its header."""
    return _header(page, column).locator(".dt-large-name").evaluate("(node) => getComputedStyle(node).color")


def _show_first_rows(page: Page) -> None:
    """Expect the table in the input's order: values 0, 0.25, ... and row numbers 0, 1, ..."""
    expect(_cell(page, 0, VALUE)).to_have_text("0")
    expect(_cell(page, 1, VALUE)).to_have_text(format_value(0.25))
    expect(_row_number(page, 1)).to_have_text("1")
    expect(_header(page, VALUE)).not_to_have_attribute("aria-sort", "descending")
    expect(_header(page, VALUE).locator(".dt-large-sort-icon svg")).to_have_count(0)
    expect(_corner(page)).to_have_text(f"{TALL_ROWS} rows")


def test_sort_descending_shows_the_largest_value_first_with_its_row_number(
    page: Page, large_server_url: str
) -> None:
    """Sort descending puts the maximum on top, numbered by its input position, with a down mark."""
    reads = _bodies(page, READ_URL)
    _open(page, large_server_url)
    _show_first_rows(page)

    _open_menu(page, "value").get_by_role("button", name="Sort descending").click()

    expect(_cell(page, 0, VALUE)).to_have_text(format_value((TALL_ROWS - 1) / 4))
    expect(_row_number(page, 0)).to_have_text(str(TALL_ROWS - 1))
    expect(_row_number(page, 1)).to_have_text(str(TALL_ROWS - 2))
    expect(_header(page, VALUE)).to_have_attribute("aria-sort", "descending")
    expect(_header(page, VALUE).locator(".dt-large-sort-icon svg")).to_have_count(1)
    expect(_corner(page)).to_have_text(f"{TALL_ROWS} rows")
    sorted_reads = [body for body in reads if "view" in body]
    assert sorted_reads
    assert sorted_reads[0]["view"] == {
        "sort": {"column": "value", "descending": True},
        "filters": {},
    }
    assert sorted_reads[0]["rows"][0] == 0

    _menu(page).get_by_role("button", name="Clear sort").click()

    _show_first_rows(page)


def test_a_value_filter_counts_its_rows_and_marks_the_column(page: Page, large_server_url: str) -> None:
    """Choosing one kind and Apply counts its rows in the corner; Clear filter shows every row again."""
    _open(page, large_server_url)
    accent = _accent(page)
    assert _name_color(page, KIND) != accent
    menu = _open_menu(page, "kind")
    choice = menu.get_by_role("checkbox", name=f"kind-{CHOSEN}")
    expect(choice).to_be_visible()
    menu.get_by_role("searchbox", name="Search kind").fill(f"kind-{CHOSEN}")
    expect(menu.get_by_role("checkbox")).to_have_count(1)

    choice.check()
    menu.get_by_role("button", name="Apply").click()

    expect(_corner(page)).to_have_text(f"{CHOSEN_ROWS} of {TALL_ROWS} rows")
    expect(_cell(page, 0, KIND)).to_have_text(f"kind-{CHOSEN}")
    expect(_row_number(page, 0)).to_have_text(str(CHOSEN))
    expect(_row_number(page, 1)).to_have_text(str(CHOSEN + TALL_KINDS))
    assert _name_color(page, KIND) == accent
    expect(_header(page, KIND)).to_have_class("dt-large-colhead dt-large-filtered")
    marked = menu.locator(".dt-large-top-value:not(.dt-large-top-others)")
    expect(marked.filter(has_text=f"kind-{CHOSEN}")).not_to_have_class("dt-large-top-value dt-large-out")
    expect(menu.locator(".dt-large-top-value.dt-large-out").first).to_be_attached()

    menu.get_by_role("button", name="Clear filter").click()

    _show_first_rows(page)
    assert _name_color(page, KIND) != accent
    expect(menu.get_by_role("searchbox", name="Search kind")).to_have_value("")


def test_the_draft_of_a_filter_stays_when_the_menu_closes(page: Page, large_server_url: str) -> None:
    """Bounds typed but not applied are still there when the menu opens again."""
    _open(page, large_server_url)
    menu = _open_menu(page, "value")
    menu.get_by_role("textbox", name="Minimum of value").fill("10")
    menu.get_by_role("radio", name="No null").check()

    page.keyboard.press("Escape")
    expect(menu).to_be_hidden()
    _open_menu(page, "value")

    expect(menu.get_by_role("textbox", name="Minimum of value")).to_have_value("10")
    expect(menu.get_by_role("radio", name="No null")).to_be_checked()
    _show_first_rows(page)

    menu.get_by_role("button", name="Apply").click()

    expect(_cell(page, 0, VALUE)).to_have_text("10")
    expect(_row_number(page, 0)).to_have_text("40")
    expect(_corner(page)).to_have_text(f"{TALL_ROWS - 40} of {TALL_ROWS} rows")


def test_a_slow_change_can_be_cancelled(
    page: Page, large_server_url: str, held_routes: list[Route]
) -> None:
    """A sort whose read is held shows Sorting… and Cancel, which cancels it and goes back."""

    def hold_sorted(route: Route) -> None:
        """Hold the reads of a sorted table; pass on the others."""
        if "view" in json.loads(route.request.post_data or "{}"):
            held_routes.append(route)
        else:
            route.fallback()

    _open(page, large_server_url)
    _show_first_rows(page)
    page.route(f"**{READ_URL}", hold_sorted)
    cancels = _bodies(page, CANCEL_URL)

    _open_menu(page, "value").get_by_role("button", name="Sort descending").click()

    _wait_for(page, lambda: len(held_routes) == 1)
    seq = json.loads(held_routes[0].request.post_data)["seq"]
    status = page.locator(".dt-large-status")
    expect(status).to_contain_text("Sorting…")
    expect(_header(page, VALUE)).to_have_attribute("aria-sort", "descending")
    page.wait_for_timeout(1000)
    expect(status).to_contain_text("Sorting…")

    status.get_by_role("button", name="Cancel").click()

    _wait_for(page, lambda: {"seq": seq} in cancels)
    expect(status).to_be_hidden()
    _show_first_rows(page)
    expect(_header(page, VALUE)).not_to_have_attribute("aria-sort", "descending")


def test_a_rejected_change_goes_back(
    page: Page, large_server_url: str, expected_console_errors: list[str]
) -> None:
    """A read answered 400 shows that the sort failed and goes back to the table before it."""
    expected_console_errors.extend(["failed to apply the sort or filter", "status of 400"])

    def reject_sorted(route: Route) -> None:
        """Answer 400 to the reads of a sorted table; pass on the others."""
        if "view" in json.loads(route.request.post_data or "{}"):
            route.fulfill(status=400, json={"error": "rejected"})
        else:
            route.fallback()

    _open(page, large_server_url)
    _show_first_rows(page)
    page.route(f"**{READ_URL}", reject_sorted)

    _open_menu(page, "value").get_by_role("button", name="Sort ascending").click()

    expect(page.locator(".dt-large-status")).to_have_text("Failed to apply the sort or filter.")
    _show_first_rows(page)
    expect(_header(page, VALUE)).not_to_have_attribute("aria-sort", "ascending")


def test_a_failed_change_goes_back_and_stays_failed(
    page: Page, large_server_url: str, expected_console_errors: list[str]
) -> None:
    """A first read of a change answered 500 goes back and does not turn into Sorting… later."""
    expected_console_errors.extend(["failed to load rows", "status of 500"])

    def break_sorted(route: Route) -> None:
        """Answer 500 to the reads of a sorted table; pass on the others."""
        if "view" in json.loads(route.request.post_data or "{}"):
            route.fulfill(status=500, body="broken")
        else:
            route.fallback()

    _open(page, large_server_url)
    _show_first_rows(page)
    page.route(f"**{READ_URL}", break_sorted)

    _open_menu(page, "value").get_by_role("button", name="Sort ascending").click()

    status = page.locator(".dt-large-status")
    expect(status).to_have_text("Failed to apply the sort or filter.")
    _show_first_rows(page)
    page.wait_for_timeout(600)
    expect(status).to_have_text("Failed to apply the sort or filter.")
    expect(status.get_by_role("button", name="Cancel")).to_have_count(0)
    expect(_header(page, VALUE)).not_to_have_attribute("aria-sort", "ascending")


@pytest.mark.parametrize("name", ["constructor", "__proto__"])
def test_a_column_named_like_an_object_property_is_filtered(
    page: Page, large_server_url: str, name: str
) -> None:
    """A column named like a property of Object.prototype opens its menu and sends its own filter."""
    columns = [{"name": name, "type": "str", "filter": "choice"}]

    def answer_info(route: Route) -> None:
        """Answer a table of one choice column with the property's name."""
        route.fulfill(json={"total_rows": 3, "total_columns": 1, "columns": columns})

    def answer_read(route: Route) -> None:
        """Answer the three rows, whatever the view."""
        body = json.loads(route.request.post_data)
        start, stop = (min(row, 3) for row in body["rows"])
        route.fulfill(
            json={
                "seq": body["seq"],
                "total_rows": 3,
                "total_columns": 1,
                "rows": [start, stop],
                "columns": columns,
                "cells": [[f"v{row}" for row in range(start, stop)]],
                "row_numbers": list(range(start, stop)),
            }
        )

    def answer_stats(route: Route) -> None:
        """Answer the three values of the column."""
        body = json.loads(route.request.post_data)
        route.fulfill(
            json={
                "seq": body["seq"],
                "column": columns[0],
                "rows": 3,
                "nulls": 0,
                "histogram": None,
                "values": [{"value": f"v{row}", "count": 1, "in_filter": True} for row in range(3)],
                "others": 0,
            }
        )

    page.route(f"**{INFO_URL}", answer_info)
    page.route(f"**{READ_URL}", answer_read)
    page.route(f"**{STATS_URL}", answer_stats)
    reads = _bodies(page, READ_URL)
    _open(page, large_server_url)
    menu = _open_menu(page, name)

    choice = menu.get_by_role("checkbox", name="v1")
    expect(choice).not_to_be_checked()
    expect(menu.get_by_role("searchbox", name=f"Search {name}")).to_have_value("")
    choice.check()
    menu.get_by_role("button", name="Apply").click()

    _wait_for(page, lambda: any("view" in body for body in reads))
    view = next(body["view"] for body in reads if "view" in body)
    assert view == {"sort": None, "filters": {"equals": {name: ["v1"]}}}

"""Browser tests of the large table's sort and filters, from the column menus."""

from __future__ import annotations

import json
import re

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
from waiting import wait_for, wait_for_large_table

from awesome_datatable.formatting import format_value

pytestmark = pytest.mark.e2e

# Positions of the tall demo table's columns, and their number.
ROW, VALUE, KIND = 0, 1, 6
TALL_COLUMNS = 7
# Rows read above and below and columns read on each side of the view with
# read-ahead (READ_AHEAD_ROWS and READ_AHEAD_COLUMNS of large_table.js), and the
# share of the rows from which a filter with no sort reads ahead
# (FILTER_READ_AHEAD_MIN_FRACTION).
READ_AHEAD_ROWS = 1000
READ_AHEAD_COLUMNS = 50
FILTER_READ_AHEAD_MIN_FRACTION = 0.01
# The kind chosen in the filter, and its rows (``kind-<row % TALL_KINDS>``).
CHOSEN = 3
CHOSEN_ROWS = len(range(CHOSEN, TALL_ROWS, TALL_KINDS))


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
    wait_for_large_table(page)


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
    """Desc puts the maximum on top, numbered by its input position, with a down mark; pressing it again clears."""
    reads = _bodies(page, READ_URL)
    _open(page, large_server_url)
    _show_first_rows(page)

    _open_menu(page, "value").get_by_role("button", name="Desc", exact=True).click()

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

    _menu(page).get_by_role("button", name="Desc", exact=True).click()

    _show_first_rows(page)


def _sort_buttons(page: Page) -> Locator:
    """Return the sort group of the open column menu."""
    return _menu(page).get_by_role("group", name="Sort", exact=True)


def test_the_sort_buttons_are_asc_and_desc_in_one_row(page: Page, large_server_url: str) -> None:
    """The sort is a group of Asc and Desc in one row; the pressed one has a title and clears the sort."""
    reads = _bodies(page, READ_URL)
    _open(page, large_server_url)
    _show_first_rows(page)
    _open_menu(page, "value")
    group = _sort_buttons(page)
    buttons = group.get_by_role("button")
    expect(buttons).to_have_count(2)
    expect(buttons.nth(0)).to_have_accessible_name("Asc")
    expect(buttons.nth(1)).to_have_accessible_name("Desc")
    assert [button.text_content() for button in buttons.all()] == ["▲ Asc", "▼ Desc"]
    asc = group.get_by_role("button", name="Asc", exact=True)
    desc = group.get_by_role("button", name="Desc", exact=True)
    expect(_menu(page).get_by_role("button", name="Clear sort")).to_have_count(0)
    asc_box, desc_box = asc.bounding_box(), desc.bounding_box()
    assert asc_box is not None and desc_box is not None
    assert asc_box["y"] == desc_box["y"]
    for button in (asc, desc):
        expect(button).to_have_attribute("aria-pressed", "false")
        expect(button).not_to_have_attribute("title", re.compile(".*"))

    desc.click()

    expect(_header(page, VALUE)).to_have_attribute("aria-sort", "descending")
    expect(desc).to_have_attribute("aria-pressed", "true")
    expect(desc).to_have_attribute("title", "Click again to clear the sort")
    expect(asc).to_have_attribute("aria-pressed", "false")
    expect(asc).not_to_have_attribute("title", re.compile(".*"))

    desc.click()

    _show_first_rows(page)
    expect(_header(page, VALUE)).not_to_have_attribute("aria-sort", re.compile(".*"))
    for button in (asc, desc):
        expect(button).to_have_attribute("aria-pressed", "false")
        expect(button).not_to_have_attribute("title", re.compile(".*"))

    desc.click()
    expect(desc).to_have_attribute("aria-pressed", "true")
    asc.click()

    expect(_header(page, VALUE)).to_have_attribute("aria-sort", "ascending")
    expect(_header(page, VALUE).locator(".dt-large-sort-icon svg")).to_have_count(1)
    expect(asc).to_have_attribute("aria-pressed", "true")
    expect(asc).to_have_attribute("title", "Click again to clear the sort")
    expect(desc).to_have_attribute("aria-pressed", "false")
    expect(_cell(page, 0, VALUE)).to_have_text("0")
    expect(_cell(page, 1, VALUE)).to_have_text(format_value(0.25))
    views = [body["view"]["sort"] for body in reads if "view" in body]
    assert views[-1] == {"column": "value", "descending": False}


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

    _open_menu(page, "value").get_by_role("button", name="Desc", exact=True).click()

    wait_for(page, lambda: len(held_routes) == 1)
    seq = json.loads(held_routes[0].request.post_data)["seq"]
    status = page.locator(".dt-large-status")
    expect(status).to_contain_text("Sorting…")
    expect(_header(page, VALUE)).to_have_attribute("aria-sort", "descending")
    page.wait_for_timeout(1000)
    expect(status).to_contain_text("Sorting…")

    status.get_by_role("button", name="Cancel").click()

    wait_for(page, lambda: {"seq": seq} in cancels)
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

    _open_menu(page, "value").get_by_role("button", name="Asc", exact=True).click()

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

    _open_menu(page, "value").get_by_role("button", name="Asc", exact=True).click()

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

    wait_for(page, lambda: any("view" in body for body in reads))
    view = next(body["view"] for body in reads if "view" in body)
    assert view == {"sort": None, "filters": {"equals": {name: ["v1"]}}}


def _rows_in_view(page: Page) -> list[int]:
    """Return the range ``[first, stop)`` of the rows in view, from the drawn lines."""
    indexes = page.locator('.dt-large-grid [role="row"]:not([aria-rowindex="1"])').evaluate_all(
        "(rows) => rows.map((row) => Number(row.getAttribute('aria-rowindex')))"
    )
    return [min(indexes) - 2, max(indexes) - 1]


def _filter_rows_up_to(page: Page, maximum: int) -> None:
    """Keep the rows whose ``row`` is at most a value, wait for the count, and close the menu."""
    menu = _open_menu(page, "row")
    menu.get_by_role("textbox", name="Maximum of row").fill(str(maximum))
    menu.get_by_role("button", name="Apply").click()
    expect(_corner(page)).to_have_text(f"{maximum + 1} of {TALL_ROWS} rows")
    page.keyboard.press("Escape")
    expect(menu).to_be_hidden()


def _scroll_down(page: Page, reads: list[dict], pixels: int) -> dict:
    """Scroll the table down, wait for the read it sends and its answer, and return the read."""
    count = len(reads)
    page.locator(".dt-large-scroll").evaluate(f"(box) => {{ box.scrollTop += {pixels}; }}")
    wait_for(page, lambda: len(reads) > count)
    expect(page.locator("#table")).not_to_have_attribute("aria-busy", "true")
    return reads[-1]


def _expect_row_shown(page: Page, row: int) -> None:
    """Expect a row of a state that keeps the first rows: its ``row`` and its row number are its position."""
    expect(_cell(page, row, ROW)).to_have_text(str(row))
    expect(_row_number(page, row)).to_have_text(str(row))


def test_a_filter_keeping_many_rows_reads_ahead_after_its_first_answer(
    page: Page, large_server_url: str
) -> None:
    """A filter with no sort keeping half the rows reads 1,000 rows and 50 columns around the view once it has answered."""
    # Narrow, so that the view has fewer columns than the table.
    page.set_viewport_size({"width": 600, "height": 720})
    reads = _bodies(page, READ_URL)
    page.goto(large_server_url)
    wait_for_large_table(page)
    _show_first_rows(page)
    kept = TALL_ROWS // 2
    assert kept / TALL_ROWS >= FILTER_READ_AHEAD_MIN_FRACTION

    _filter_rows_up_to(page, kept - 1)

    first = next(body for body in reads if "view" in body)
    assert first["rows"] == [0, _rows_in_view(page)[1]]
    columns = first["columns"]
    assert columns[1] < TALL_COLUMNS

    read = _scroll_down(page, reads, 20_000)

    view = _rows_in_view(page)
    assert view[0] > 0
    assert read["view"] == {"sort": None, "filters": {"ranges": {"row": [None, str(kept - 1)]}}}
    assert read["rows"] == [max(0, view[0] - READ_AHEAD_ROWS), min(kept, view[1] + READ_AHEAD_ROWS)]
    assert read["columns"] == [
        max(0, columns[0] - READ_AHEAD_COLUMNS),
        min(TALL_COLUMNS, columns[1] + READ_AHEAD_COLUMNS),
    ]
    _expect_row_shown(page, view[0])


def test_a_sort_reads_only_the_rows_in_view(page: Page, large_server_url: str) -> None:
    """With a sort, with or without a filter, reads after the first one ask for the rows in view only."""
    reads = _bodies(page, READ_URL)
    _open(page, large_server_url)
    _show_first_rows(page)
    _open_menu(page, "value").get_by_role("button", name="Desc", exact=True).click()
    expect(_row_number(page, 0)).to_have_text(str(TALL_ROWS - 1))
    page.keyboard.press("Escape")

    read = _scroll_down(page, reads, 20_000)

    view = _rows_in_view(page)
    assert view[0] > 0
    assert read["rows"] == view
    expect(_row_number(page, view[0])).to_have_text(str(TALL_ROWS - 1 - view[0]))
    expect(_cell(page, view[0], ROW)).to_have_text(str(TALL_ROWS - 1 - view[0]))

    kept = TALL_ROWS // 2
    _filter_rows_up_to(page, kept - 1)
    first = next(body for body in reads if body.get("view", {}).get("filters"))
    assert first["rows"] == [0, _rows_in_view(page)[1]]

    read = _scroll_down(page, reads, 20_000)

    view = _rows_in_view(page)
    assert view[0] > 0
    assert read["view"]["sort"] == {"column": "value", "descending": True}
    assert read["rows"] == view
    expect(_row_number(page, view[0])).to_have_text(str(kept - 1 - view[0]))
    expect(_cell(page, view[0], ROW)).to_have_text(str(kept - 1 - view[0]))


def test_a_filter_keeping_few_rows_reads_only_the_rows_in_view(page: Page, large_server_url: str) -> None:
    """A filter with no sort keeping a share of the rows below the threshold reads the rows in view only."""
    reads = _bodies(page, READ_URL)
    _open(page, large_server_url)
    _show_first_rows(page)
    kept = TALL_ROWS // 1000
    assert kept / TALL_ROWS < FILTER_READ_AHEAD_MIN_FRACTION

    _filter_rows_up_to(page, kept - 1)
    read = _scroll_down(page, reads, 600)

    view = _rows_in_view(page)
    assert view[0] > 0
    assert read["view"] == {"sort": None, "filters": {"ranges": {"row": [None, str(kept - 1)]}}}
    assert read["rows"] == view
    _expect_row_shown(page, view[0])

"""Browser tests of the large table's column index: search, narrowing, titles, positions, the jump by a click, and the highlight."""

from __future__ import annotations

import json
import re

import pytest
from large_demo_app import (
    LARGE_STATIC_URL,
    READ_URL,
    TEN_COLUMN_NAMES,
    TEN_COLUMNS,
    VERY_WIDE_COLUMNS,
    WIDE_COLUMNS,
)
from playwright.sync_api import Locator, Page, Request, expect
from waiting import wait_for_large_table

from awesome_datatable.query import search_terms

pytestmark = pytest.mark.e2e

JUMP_HINT = "Click to scroll the table to this column"
WIDE_NAMES = [f"c{column:04d}" for column in range(WIDE_COLUMNS)]


def _open(page: Page, url: str) -> None:
    """Open the demo page and wait until the column index lists the columns."""
    page.goto(url)
    wait_for_large_table(page)
    expect(page.locator(".dt-large-index-count")).to_have_text(re.compile(r"^\d+ of \d+ columns$"))


def _read_bodies(page: Page) -> list[dict]:
    """Collect the JSON bodies of the read requests the page sends from now on."""
    bodies: list[dict] = []

    def on_request(request: Request) -> None:
        """Record the body of a read request."""
        if request.url.endswith(READ_URL):
            bodies.append(json.loads(request.post_data or "null"))

    page.on("request", on_request)
    return bodies


def _search(page: Page) -> Locator:
    """Return the search box of the column index."""
    return page.get_by_role("searchbox", name="Search columns")


def _items(page: Page) -> Locator:
    """Return the drawn items of the column index."""
    return page.locator('.dt-large-index-list[role="list"] [role="listitem"]')


def _item(page: Page, name: str) -> Locator:
    """Return the drawn item of a column, by its whole name."""
    return _items(page).filter(has=page.locator(".dt-large-index-name", has_text=re.compile(f"^{name}$")))


def _header(page: Page, position: int) -> Locator:
    """Return the header cell of a column (its position counted from 0)."""
    return page.locator(f'.dt-large-colhead[role="columnheader"][aria-colindex="{position + 2}"]')


def _scroll_box(page: Page) -> Locator:
    """Return the table's scroll box."""
    return page.locator(".dt-large-scroll")


def _next_frames(page: Page) -> None:
    """Wait for two animation frames of the page, so that a scheduled draw has run."""
    page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")


def _assert_just_right_of_row_numbers(page: Page, header: Locator) -> None:
    """Check that a header's left edge is the row numbers' right edge, within 1 pixel."""
    corner = page.locator(".dt-large-corner").bounding_box()
    box = header.bounding_box()
    assert corner is not None and box is not None
    assert abs(box["x"] - (corner["x"] + corner["width"])) <= 1


def _pause_clock(page: Page) -> None:
    """Stop the page's clock, so that timers fire only when the test runs it."""
    page.clock.pause_at(page.evaluate("() => Date.now()") + 1000)


@pytest.mark.large_table("wide")
def test_click_scrolls_to_the_column_and_highlights_its_header(page: Page, large_server_url: str) -> None:
    """A click puts the column just right of the row numbers, keeps scrollTop, and highlights for 1500ms."""
    page.clock.install()
    _open(page, large_server_url)
    box = _scroll_box(page)
    box.evaluate("box => { box.scrollTop = 100; }")
    _next_frames(page)
    scroll_top = box.evaluate("box => box.scrollTop")
    assert scroll_top > 0
    _search(page).fill("c1500")
    expect(_items(page)).to_have_count(1)
    _pause_clock(page)

    _item(page, "c1500").click()

    header = _header(page, 1500)
    expect(header).to_have_text("c1500 str")
    expect(header).to_have_class(re.compile(r"\bdt-large-jump\b"))
    _assert_just_right_of_row_numbers(page, header)
    assert box.evaluate("box => box.scrollTop") == scroll_top
    expect(page.locator(".dt-large-jump")).to_have_count(1)
    assert header.evaluate("cell => getComputedStyle(cell).backgroundColor") == "rgb(232, 240, 254)"

    page.clock.run_for(1499)
    expect(header).to_have_class(re.compile(r"\bdt-large-jump\b"))
    page.clock.run_for(1)
    expect(header).not_to_have_class(re.compile(r"\bdt-large-jump\b"))
    expect(page.locator(".dt-large-jump")).to_have_count(0)


@pytest.mark.large_table("wide")
def test_click_does_nothing_while_not_jumpable(page: Page, large_server_url: str) -> None:
    """Without the jump, a click neither scrolls nor reads, and the cursor and the title give no hint."""
    _open(page, large_server_url)
    assert page.evaluate("() => window.columnIndex.jumpable()") is True
    expect(page.locator(".dt-large-index-list")).to_have_class(re.compile(r"\bdt-large-index-jumpable\b"))
    first = _item(page, "c0000")
    expect(first).to_have_attribute("title", f"c0000 (str)\n{JUMP_HINT}")

    page.evaluate("() => window.columnIndex.setJumpable(false)")

    assert page.evaluate("() => window.columnIndex.jumpable()") is False
    expect(page.locator(".dt-large-index-list")).not_to_have_class(re.compile(r"\bdt-large-index-jumpable\b"))
    expect(first).to_have_attribute("title", "c0000 (str)")
    _search(page).fill("c1500")
    item = _item(page, "c1500")
    expect(item).to_have_attribute("title", "c1500 (str)")
    assert item.evaluate("item => getComputedStyle(item).cursor") != "pointer"
    bodies = _read_bodies(page)
    box = _scroll_box(page)
    scroll_left = box.evaluate("box => box.scrollLeft")

    item.click()
    _next_frames(page)
    page.wait_for_timeout(200)

    assert box.evaluate("box => box.scrollLeft") == scroll_left
    assert bodies == []
    expect(page.locator(".dt-large-jump")).to_have_count(0)

    page.evaluate("() => window.columnIndex.setJumpable(true)")

    expect(item).to_have_attribute("title", f"c1500 (str)\n{JUMP_HINT}")
    assert item.evaluate("item => getComputedStyle(item).cursor") == "pointer"
    _search(page).fill("c19")
    rebuilt = _item(page, "c1900")
    expect(rebuilt).to_have_attribute("title", f"c1900 (str)\n{JUMP_HINT}")
    assert rebuilt.evaluate("item => item.title.split('\\n').at(-1)") == JUMP_HINT
    assert rebuilt.evaluate("item => getComputedStyle(item).cursor") == "pointer"


@pytest.mark.large_table("wide")
def test_right_click_does_not_jump(page: Page, large_server_url: str) -> None:
    """Only a left click jumps: a right click leaves the table where it is."""
    _open(page, large_server_url)
    _search(page).fill("c1500")
    box = _scroll_box(page)

    _item(page, "c1500").click(button="right")
    _next_frames(page)

    assert box.evaluate("box => box.scrollLeft") == 0
    expect(page.locator(".dt-large-jump")).to_have_count(0)


@pytest.mark.large_table("wide")
def test_later_click_wins_and_restarts_the_highlight(page: Page, large_server_url: str) -> None:
    """A second click moves the table and the highlight, which lasts 1500ms from that click."""
    page.clock.install()
    _open(page, large_server_url)
    _pause_clock(page)
    _search(page).fill("c0100")
    _item(page, "c0100").click()
    expect(_header(page, 100)).to_have_class(re.compile(r"\bdt-large-jump\b"))
    page.clock.run_for(1000)

    _search(page).fill("c1500")
    _item(page, "c1500").click()

    header = _header(page, 1500)
    expect(header).to_have_class(re.compile(r"\bdt-large-jump\b"))
    _assert_just_right_of_row_numbers(page, header)
    expect(page.locator(".dt-large-jump")).to_have_count(1)
    expect(_header(page, 100)).to_have_count(0)
    page.clock.run_for(1000)
    expect(header).to_have_class(re.compile(r"\bdt-large-jump\b"))
    page.clock.run_for(500)
    expect(page.locator(".dt-large-jump")).to_have_count(0)


@pytest.mark.large_table("wide")
def test_search_keeps_columns_holding_every_word(page: Page, large_server_url: str) -> None:
    """The search splits on whitespace, ignores case, keeps every word's columns in order, and counts them."""
    _open(page, large_server_url)
    count = page.locator(".dt-large-index-count")
    expect(count).to_have_text(f"{WIDE_COLUMNS} of {WIDE_COLUMNS} columns")

    _search(page).fill("C15 0")

    terms = search_terms("C15 0")
    expected = [name for name in WIDE_NAMES if all(term in name.lower() for term in terms)]
    assert expected == [f"c{1500 + k}" for k in range(10)] + [f"c15{k}0" for k in range(1, 10)]
    expect(count).to_have_text(f"{len(expected)} of {WIDE_COLUMNS} columns")
    expect(count).to_have_text("19 of 2000 columns")
    expect(_items(page).locator(".dt-large-index-name")).to_have_text(expected)
    expect(_items(page).locator(".dt-large-index-type")).to_have_text(["str"] * len(expected))

    _search(page).fill("")

    expect(count).to_have_text(f"{WIDE_COLUMNS} of {WIDE_COLUMNS} columns")
    expect(_items(page).first.locator(".dt-large-index-name")).to_have_text("c0000")


@pytest.mark.large_table("wide")
def test_search_splits_at_the_whitespace_of_python(page: Page, large_server_url: str) -> None:
    """The search splits words where Python's ``str.split`` does, also where JavaScript's whitespace class differs."""
    _open(page, large_server_url)
    count = page.locator(".dt-large-index-count")
    # U+001C and U+0085 split in Python but are not \s; U+FEFF is \s but does not split in Python.
    for separator in ["\t", "\x1c", "\x85", "\u3000", "\ufeff"]:
        text = f"C15{separator}0"
        terms = search_terms(text)
        expected = [name for name in WIDE_NAMES if all(term in name.lower() for term in terms)]

        _search(page).fill(text)

        expect(count).to_have_text(f"{len(expected)} of {WIDE_COLUMNS} columns")
        if expected:
            expect(_items(page).first.locator(".dt-large-index-name")).to_have_text(expected[0])
    assert search_terms("C15\x850") == ["c15", "0"]
    assert search_terms("C15\ufeff0") == ["c15\ufeff0"]


@pytest.mark.large_table("very_wide")
def test_list_of_100000_columns_draws_only_the_items_in_view(page: Page, large_server_url: str) -> None:
    """With 100,000 columns the list draws at most 200 items, and its end shows the last column."""
    _open(page, large_server_url)
    expect(page.locator(".dt-large-index-count")).to_have_text(f"{VERY_WIDE_COLUMNS} of {VERY_WIDE_COLUMNS} columns")
    assert 0 < _items(page).count() <= 200

    page.locator(".dt-large-index-list").evaluate("list => { list.scrollTop = list.scrollHeight; }")

    last = f"c{VERY_WIDE_COLUMNS - 1:06d}"
    expect(_item(page, last)).to_have_count(1)
    assert 0 < _items(page).count() <= 200
    item = _item(page, last).bounding_box()
    listed = page.locator(".dt-large-index-list").bounding_box()
    assert item is not None and listed is not None
    assert item["y"] + item["height"] <= listed["y"] + listed["height"] + 1


def test_failed_table_information_is_shown(
    page: Page, large_server_url: str, expected_console_errors: list[str]
) -> None:
    """When the table information fails, the index shows "Failed to load the columns."."""
    expected_console_errors.extend(["failed to load the table", "failed to load the columns", "status of 500"])
    page.route("**/large/info", lambda route: route.fulfill(status=500, body="boom"))

    page.goto(large_server_url)

    expect(page.locator('.dt-large-index-status[role="status"]')).to_have_text("Failed to load the columns.")
    expect(_items(page)).to_have_count(0)


def test_destroy_empties_the_index(page: Page, large_server_url: str) -> None:
    """``destroy`` empties the element and removes the classes the index added."""
    _open(page, large_server_url)

    page.evaluate("() => window.columnIndex.destroy()")

    expect(page.locator("#index")).to_be_empty()
    expect(page.locator("#index")).not_to_have_class(re.compile(r"\bdt-large-column-index\b"))


def _remount(page: Page, options: str) -> None:
    """Destroy the demo's column index and mount a new one with options written in JavaScript."""
    page.evaluate(
        f"""async () => {{
            const {{ mountColumnIndex }} = await import("{LARGE_STATIC_URL}/column_index.js");
            window.columnIndex.destroy();
            window.columnIndex = mountColumnIndex(document.getElementById("index"), window.largeTable, {options});
        }}"""
    )


@pytest.mark.large_table("ten_columns")
def test_set_shown_narrows_the_index_together_with_the_search(page: Page, large_server_url: str) -> None:
    """``setShown`` keeps only the columns at its positions, the search narrows them further, and null lists all."""
    _open(page, large_server_url)
    count = page.locator(".dt-large-index-count")
    names = _items(page).locator(".dt-large-index-name")
    expect(count).to_have_text(f"{TEN_COLUMNS} of {TEN_COLUMNS} columns")
    expect(_items(page)).to_have_count(TEN_COLUMNS)

    page.evaluate("() => window.columnIndex.setShown([1, 3, 5])")

    expect(names).to_have_text(["one", "three", "five"])
    expect(count).to_have_text(f"3 of {TEN_COLUMNS} columns")
    assert _items(page).evaluate_all("items => items.map(item => item.dataset.column)") == ["1", "3", "5"]

    _search(page).fill("thr")

    expect(names).to_have_text(["three"])
    expect(count).to_have_text(f"1 of {TEN_COLUMNS} columns")

    _search(page).fill("")
    expect(names).to_have_text(["one", "three", "five"])

    page.evaluate("() => window.columnIndex.setShown(null)")

    expect(_items(page)).to_have_count(TEN_COLUMNS)
    expect(names).to_have_text(list(TEN_COLUMN_NAMES))
    expect(count).to_have_text(f"{TEN_COLUMNS} of {TEN_COLUMNS} columns")

    _search(page).fill("thr")
    page.evaluate("() => window.columnIndex.setShown(new Set([7, 3]))")
    expect(names).to_have_text(["three"])
    page.evaluate("() => window.columnIndex.setShown(new Set([7]))")
    expect(_items(page)).to_have_count(0)
    expect(count).to_have_text(f"0 of {TEN_COLUMNS} columns")


@pytest.mark.large_table("ten_columns")
def test_set_shown_before_the_columns_arrive_applies_once_they_do(page: Page, large_server_url: str) -> None:
    """``setShown`` called right after mounting, before the columns are read, narrows the first list."""
    _open(page, large_server_url)

    page.evaluate(
        f"""async () => {{
            const {{ mountColumnIndex }} = await import("{LARGE_STATIC_URL}/column_index.js");
            window.columnIndex.destroy();
            window.columnIndex = mountColumnIndex(document.getElementById("index"), window.largeTable);
            window.columnIndex.setShown([2, 9]);
        }}"""
    )

    expect(_items(page).locator(".dt-large-index-name")).to_have_text(["two", "nine"])
    expect(page.locator(".dt-large-index-count")).to_have_text(f"2 of {TEN_COLUMNS} columns")


@pytest.mark.large_table("ten_columns")
def test_describe_adds_a_line_to_the_title(page: Page, large_server_url: str) -> None:
    """The text of ``describe`` follows the name and type in the title, before the jump hint; null adds nothing."""
    _open(page, large_server_url)

    _remount(page, "{ describe: (column, position) => position === 1 ? `= ${column.name} * ${position + 1}` : null }")

    expect(_item(page, "one")).to_have_attribute("title", f"one (i64)\n= one * 2\n{JUMP_HINT}")
    expect(_item(page, "two")).to_have_attribute("title", f"two (i64)\n{JUMP_HINT}")

    page.evaluate("() => window.columnIndex.setJumpable(false)")

    expect(_item(page, "one")).to_have_attribute("title", "one (i64)\n= one * 2")
    expect(_item(page, "two")).to_have_attribute("title", "two (i64)")


@pytest.mark.large_table("wide")
def test_header_cells_and_items_carry_the_column_position(page: Page, large_server_url: str) -> None:
    """``data-column`` of a header cell after a horizontal scroll, and of an item after a search, is its position."""
    _open(page, large_server_url)
    box = _scroll_box(page)

    box.evaluate("box => { box.scrollLeft = box.scrollWidth / 2; }")
    _next_frames(page)

    cells = page.locator('.dt-large-colhead[role="columnheader"]')
    expect(cells.first).not_to_have_attribute("data-column", "0")
    positions = cells.evaluate_all(
        "cells => cells.map(cell => [cell.dataset.column, cell.getAttribute('aria-colindex'), cell.title])"
    )
    assert positions
    for column, colindex, name in positions:
        assert int(column) == int(colindex) - 2
        assert WIDE_NAMES[int(column)] == name
    assert int(positions[0][0]) > 0

    _search(page).fill("c1500")

    expect(_item(page, "c1500")).to_have_attribute("data-column", "1500")
    _search(page).fill("c19 9")
    items = _items(page).evaluate_all(
        "items => items.map(item => [item.dataset.column, item.querySelector('.dt-large-index-name').textContent])"
    )
    assert items
    for column, name in items:
        assert WIDE_NAMES[int(column)] == name

"""Browser tests of the large table's expression filter, set from the table's handle."""

from __future__ import annotations

import json

import pytest
from large_demo_app import (
    CANCEL_URL,
    INFO_URL,
    READ_URL,
    STATS_URL,
    TALL_KINDS,
    TALL_ROWS,
)
from playwright.sync_api import Locator, Page, Request, expect
from waiting import wait_for_large_table

pytestmark = pytest.mark.e2e

# Positions of the tall demo table's columns.
ROW, KIND = 0, 6
# The expression of the tests and the rows it keeps.
EXPRESSION = "row < 10"
EXPRESSION_ROWS = 10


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


def _corner(page: Page) -> Locator:
    """Return the top left corner, which counts the rows."""
    return page.locator(".dt-large-corner")


def _cell(page: Page, row: int, column: int) -> Locator:
    """Return the value cell of a row and a column (positions counted from 0)."""
    return page.locator(
        f'.dt-large-grid [role="row"][aria-rowindex="{row + 2}"] '
        f'[role="gridcell"][aria-colindex="{column + 2}"]'
    )


def _set_expression(page: Page, text: str | None) -> None:
    """Set the expression filter with the table's handle."""
    page.evaluate("(text) => window.largeTable.setExpressionFilter(text)", text)


def _expression(page: Page) -> str | None:
    """Return the expression filter in use, from the table's handle."""
    return page.evaluate("() => window.largeTable.expressionFilter()")


def _errors(page: Page) -> list[str]:
    """Return the messages that the page's onError received."""
    return page.evaluate("() => window.largeTableErrors")


def test_an_expression_filter_counts_its_rows_and_null_removes_it(
    page: Page, large_server_url: str
) -> None:
    """The expression keeps its rows, counted in the corner, until null removes it."""
    reads = _bodies(page, READ_URL)
    _open(page, large_server_url)
    expect(_corner(page)).to_have_text(f"{TALL_ROWS} rows")

    _set_expression(page, f"  {EXPRESSION} ")

    expect(_corner(page)).to_have_text(f"{EXPRESSION_ROWS} of {TALL_ROWS} rows")
    expect(_cell(page, EXPRESSION_ROWS - 1, ROW)).to_have_text(str(EXPRESSION_ROWS - 1))
    expect(_cell(page, EXPRESSION_ROWS, ROW)).to_have_count(0)
    assert _expression(page) == EXPRESSION
    filtered = [body for body in reads if "view" in body]
    assert filtered
    assert filtered[0]["view"] == {"sort": None, "filters": {"expression": EXPRESSION}}

    _set_expression(page, None)

    expect(_corner(page)).to_have_text(f"{TALL_ROWS} rows")
    expect(_cell(page, EXPRESSION_ROWS, ROW)).to_have_text(str(EXPRESSION_ROWS))
    assert _expression(page) is None
    assert _errors(page) == []


def test_the_expression_filter_stays_with_a_filter_from_a_column_menu(
    page: Page, large_server_url: str
) -> None:
    """A filter applied in a column menu filters with the expression (AND)."""
    reads = _bodies(page, READ_URL)
    _open(page, large_server_url)
    _set_expression(page, EXPRESSION)
    expect(_corner(page)).to_have_text(f"{EXPRESSION_ROWS} of {TALL_ROWS} rows")
    page.get_by_role("button", name="kind menu", exact=True).click()
    menu = page.locator(".dt-large-menu")
    menu.get_by_role("checkbox", name="kind-3").check()

    menu.get_by_role("button", name="Apply").click()

    kept = len(range(3, EXPRESSION_ROWS, TALL_KINDS))
    expect(_corner(page)).to_have_text(f"{kept} of {TALL_ROWS} rows")
    expect(_cell(page, 0, KIND)).to_have_text("kind-3")
    assert _expression(page) == EXPRESSION
    assert reads[-1]["view"]["filters"] == {"equals": {"kind": ["kind-3"]}, "expression": EXPRESSION}


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("name > 1", "The expression filter cannot be used: "),
        ("import os", "Only <column> <operator> <number> is allowed, not 'import os'."),
    ],
)
def test_a_rejected_expression_goes_back_without_it_and_tells_on_error(
    page: Page,
    large_server_url: str,
    expected_console_errors: list[str],
    text: str,
    message: str,
) -> None:
    """A 400 answer passes its message to onError and shows the table without any expression."""
    expected_console_errors.extend(["failed to apply the sort or filter", "status of 400"])
    _open(page, large_server_url)
    _set_expression(page, EXPRESSION)
    expect(_corner(page)).to_have_text(f"{EXPRESSION_ROWS} of {TALL_ROWS} rows")

    _set_expression(page, text)

    expect(_corner(page)).to_have_text(f"{TALL_ROWS} rows")
    expect(_cell(page, EXPRESSION_ROWS, ROW)).to_have_text(str(EXPRESSION_ROWS))
    assert _expression(page) is None
    errors = _errors(page)
    assert len(errors) == 1
    assert errors[0].startswith(message)
    expect(page.locator(".dt-large-status")).to_have_text("")


def test_without_on_error_a_rejected_expression_shows_in_the_status_line(
    page: Page, large_server_url: str, expected_console_errors: list[str]
) -> None:
    """A table mounted without onError tells the rejection as for any rejected state."""
    expected_console_errors.extend(["failed to apply the sort or filter", "status of 400"])
    _open(page, large_server_url)
    page.evaluate(
        f"""async () => {{
            const {{ mountLargeTable }} = await import("/static/large/large_table.js");
            window.largeTable.destroy();
            window.largeTable = mountLargeTable(document.getElementById("table"), {{
                infoUrl: "{INFO_URL}",
                readUrl: "{READ_URL}",
                statsUrl: "{STATS_URL}",
                cancelUrl: "{CANCEL_URL}",
            }});
            await window.largeTable.ready;
        }}"""
    )

    _set_expression(page, "import os")

    expect(page.locator(".dt-large-status")).to_have_text("Failed to apply the sort or filter.")
    expect(_corner(page)).to_have_text(f"{TALL_ROWS} rows")
    assert _expression(page) is None

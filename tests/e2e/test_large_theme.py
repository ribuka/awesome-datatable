"""Browser tests that the large table looks like the htmx table on one page.

Both tables take the same --dt-* variables with the same defaults, so the
computed colors, lines, and font sizes of their headers and value cells are
the same in the light scheme, the dark scheme, and under data-dt-theme, and
an override on .dt-root changes both, while a variable set on an ancestor
reaches neither.
"""

from __future__ import annotations

import pytest
from large_demo_app import THEME_URL
from playwright.sync_api import Locator, Page, expect
from waiting import wait_for_large_table

pytestmark = pytest.mark.e2e

# Computed properties compared between the two tables' cells.
HEADER_PROPERTIES = ("color", "backgroundColor", "borderBottomColor", "fontSize")
VALUE_PROPERTIES = ("color",)
# Header backgrounds of the defaults (--dt-header-bg), which tell the scheme in use.
LIGHT_HEADER_BG = "rgb(248, 250, 252)"
DARK_HEADER_BG = "rgb(22, 27, 34)"
OVERRIDE = ".dt-root { --dt-accent: rgb(200, 0, 0); --dt-header-bg: rgb(0, 100, 0); }"
ANCESTOR_OVERRIDE = "body { --dt-header-bg: rgb(0, 100, 0); }"


def _open(page: Page, url: str) -> None:
    """Open the page of both tables and wait for the large table's first values."""
    page.goto(url + THEME_URL)
    wait_for_large_table(page)
    expect(_large_value_cell(page)).to_have_text("0")


def _style(locator: Locator, properties: tuple[str, ...]) -> dict[str, str]:
    """Return computed properties of an element."""
    return locator.evaluate(
        "(element, names) => Object.fromEntries("
        "names.map((name) => [name, getComputedStyle(element)[name]]))",
        list(properties),
    )


def _table_header_cell(page: Page) -> Locator:
    """Return the htmx table's header cell of its first column (the key, sorted on)."""
    return page.locator("#files thead th:not(.dt-check)").first


def _table_value_cell(page: Page) -> Locator:
    """Return a value cell of the htmx table: the last column of its first row."""
    return page.locator("#files tbody tr").first.locator("td").last


def _large_header_cell(page: Page) -> Locator:
    """Return the large table's header cell of its first column."""
    return page.locator('.dt-large-colhead[aria-colindex="2"]')


def _large_value_cell(page: Page) -> Locator:
    """Return the large table's value cell of the first row and column (``row`` = 0)."""
    return page.locator(
        '.dt-large-grid [role="row"][aria-rowindex="2"] [role="gridcell"][aria-colindex="2"]'
    )


def _assert_same_look(page: Page) -> dict[str, str]:
    """Assert that both tables' header and value cells look the same.

    Returns
    -------
    dict[str, str]
        The computed properties of the large table's header cell.
    """
    page.mouse.move(0, 0)
    large_header = _style(_large_header_cell(page), HEADER_PROPERTIES)
    assert large_header == _style(_table_header_cell(page), HEADER_PROPERTIES)
    assert _style(_large_value_cell(page), VALUE_PROPERTIES) == _style(
        _table_value_cell(page), VALUE_PROPERTIES
    )
    return large_header


def test_light_scheme_looks_the_same(page: Page, large_server_url: str) -> None:
    """In the light scheme, both tables' headers and values have the same look."""
    page.emulate_media(color_scheme="light")
    _open(page, large_server_url)

    assert _assert_same_look(page)["backgroundColor"] == LIGHT_HEADER_BG


def test_dark_scheme_looks_the_same(page: Page, large_server_url: str) -> None:
    """In the dark scheme, both tables take the dark defaults alike."""
    page.emulate_media(color_scheme="dark")
    _open(page, large_server_url)

    assert _assert_same_look(page)["backgroundColor"] == DARK_HEADER_BG


def test_data_dt_theme_dark_looks_the_same(page: Page, large_server_url: str) -> None:
    """``data-dt-theme="dark"`` on an ancestor in a light browser darkens both alike."""
    page.emulate_media(color_scheme="light")
    _open(page, large_server_url)
    page.evaluate("() => { document.body.dataset.dtTheme = 'dark'; }")

    assert _assert_same_look(page)["backgroundColor"] == DARK_HEADER_BG


def test_data_dt_theme_light_looks_the_same(page: Page, large_server_url: str) -> None:
    """``data-dt-theme="light"`` on an ancestor in a dark browser keeps both light."""
    page.emulate_media(color_scheme="dark")
    _open(page, large_server_url)
    page.evaluate("() => { document.body.dataset.dtTheme = 'light'; }")

    assert _assert_same_look(page)["backgroundColor"] == LIGHT_HEADER_BG


def test_override_on_root_changes_both(page: Page, large_server_url: str) -> None:
    """Variables set on ``.dt-root`` by the page change both tables alike."""
    _open(page, large_server_url)
    page.add_style_tag(content=OVERRIDE)

    assert _assert_same_look(page)["backgroundColor"] == "rgb(0, 100, 0)"
    sort_mark = page.locator("#files thead .dt-sort-mark").first
    assert sort_mark.evaluate("mark => getComputedStyle(mark).color") == "rgb(200, 0, 0)"

    page.evaluate("() => window.largeTable.scrollToColumn(0, { highlight: true })")
    header = page.locator(".dt-large-colhead.dt-large-jump")
    expect(header).to_have_count(1)
    assert "rgb(200, 0, 0)" in header.evaluate("cell => getComputedStyle(cell).boxShadow")


def test_override_on_ancestor_reaches_neither(page: Page, large_server_url: str) -> None:
    """A variable set on an ancestor (``body``) changes neither table.

    The defaults are declared on ``.dt-root`` itself, so they win over the
    value the element would inherit from ``body``.
    """
    page.emulate_media(color_scheme="light")
    _open(page, large_server_url)
    page.add_style_tag(content=ANCESTOR_OVERRIDE)

    body_value = page.evaluate(
        "() => getComputedStyle(document.body).getPropertyValue('--dt-header-bg').trim()"
    )
    assert body_value == "rgb(0, 100, 0)"
    page.mouse.move(0, 0)
    for cell in (_table_header_cell(page), _large_header_cell(page)):
        assert _style(cell, ("backgroundColor",))["backgroundColor"] == LIGHT_HEADER_BG

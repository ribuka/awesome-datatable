"""Browser tests of the large table and its column index on a light-only page.

The page has a white background and black text in every color scheme. While the
browser is in dark mode the table and the index take their dark defaults, so
their texts, also those outside their boxes, must be readable on the background
actually drawn behind them. A scheme fixed with ``data-dt-theme`` and the light
scheme keep their own look.
"""

from __future__ import annotations

import json
from collections.abc import Callable

import pytest
from contrast import WHITE_PAGE, unreadable_texts
from large_demo_app import INFO_URL, READ_URL, STATS_URL, THEME_URL
from playwright.sync_api import Locator, Page, Route, expect
from waiting import wait_for_large_table

pytestmark = pytest.mark.e2e

PAGE_TEXT = "rgb(0, 0, 0)"
# Defaults of --dt-fg, --dt-muted, and --dt-danger.
LIGHT_TEXTS = ("rgb(31, 35, 40)", "rgb(95, 107, 122)", "rgb(198, 40, 40)")
DARK_TEXTS = ("rgb(230, 237, 243)", "rgb(154, 165, 177)", "rgb(244, 112, 103)")


def _open(page: Page, url: str, scheme: str = "dark") -> None:
    """Open a demo page, wide enough for every column, on a white page in a color scheme."""
    page.set_viewport_size({"width": 1800, "height": 720})
    page.emulate_media(color_scheme=scheme)
    page.goto(url)
    page.add_style_tag(content=WHITE_PAGE)
    page.mouse.move(0, 0)


def _open_loaded(page: Page, url: str, scheme: str = "dark") -> None:
    """Open the demo page and wait for the first values and the column index."""
    _open(page, url, scheme)
    wait_for_large_table(page)
    expect(page.locator('.dt-large-grid [role="gridcell"]').first).to_have_text("0")
    expect(page.locator(".dt-large-index-count")).to_have_text("7 of 7 columns")


def _open_menu(page: Page, name: str) -> Locator:
    """Open a column's menu and return it."""
    page.get_by_role("button", name=f"{name} menu", exact=True).click()
    menu = page.locator(".dt-large-menu")
    expect(menu).to_be_visible()
    return menu


def _route_sorted_reads(page: Page, answer: Callable[[Route], None]) -> None:
    """Give the reads of a sorted table to a handler; pass on the others."""

    def on_read(route: Route) -> None:
        """Answer a read by whether it has a sort."""
        if "view" in json.loads(route.request.post_data or "{}"):
            answer(route)
        else:
            route.fallback()

    page.route(f"**{READ_URL}", on_read)


def _color(element: Locator, pseudo: str | None = None) -> str:
    """Return the computed text color of an element, or of a pseudo-element of it."""
    return element.evaluate("(element, pseudo) => getComputedStyle(element, pseudo).color", pseudo)


def _fix_theme(page: Page, holder: str, theme: str | None) -> None:
    """Set ``data-dt-theme`` on the elements of a selector, or nothing for None."""
    if theme is not None:
        page.locator(holder).evaluate_all(
            "(elements, theme) => elements.forEach((element) => { element.dataset.dtTheme = theme; })", theme
        )


# Every scheme but the dark one taken from the system: the browser's scheme,
# data-dt-theme, and the colors of the texts.
kept_looks = pytest.mark.parametrize(
    ("scheme", "theme", "texts"),
    [
        ("light", None, LIGHT_TEXTS),
        ("light", "light", LIGHT_TEXTS),
        ("light", "dark", DARK_TEXTS),
        ("dark", "light", LIGHT_TEXTS),
        ("dark", "dark", DARK_TEXTS),
    ],
)
theme_holders = pytest.mark.parametrize("holder", ["#table, #index", "body"])


def test_texts_of_the_table_and_the_index_are_readable(page: Page, large_server_url: str) -> None:
    """The header, the values, the row numbers, and the index with its count and search are readable."""
    _open_loaded(page, large_server_url)

    assert unreadable_texts(page.locator("#table")) == []
    assert unreadable_texts(page.locator("#index")) == []

    page.get_by_role("searchbox", name="Search columns").fill("na")
    expect(page.locator(".dt-large-index-count")).to_have_text("1 of 7 columns")
    assert unreadable_texts(page.locator("#index")) == []


@pytest.mark.parametrize("name", ["value", "name", "kind"])
def test_texts_of_a_column_menu_are_readable(page: Page, large_server_url: str, name: str) -> None:
    """The menu of a number, a text, and a categorical column is readable, with the sort in use."""
    _open_loaded(page, large_server_url)
    _open_menu(page, name).get_by_role("button", name="Asc", exact=True).click()
    expect(page.locator('.dt-large-colhead[aria-sort="ascending"]')).to_have_count(1)
    menu = page.locator(".dt-large-menu")
    if not menu.is_visible():
        _open_menu(page, name)
    expect(menu.locator('[aria-pressed="true"]')).to_have_count(1)
    expect(menu.locator(".dt-large-stats-rows")).to_be_visible()

    assert unreadable_texts(page.locator("#table")) == []


def test_failed_summary_is_readable(
    page: Page, large_server_url: str, expected_console_errors: list[str]
) -> None:
    """The failure shown in a column menu is readable."""
    expected_console_errors.extend(["failed to load the column summary", "status of 500"])
    page.route(f"**{STATS_URL}", lambda route: route.fulfill(status=500, body="boom"))
    _open_loaded(page, large_server_url)
    menu = _open_menu(page, "value")
    expect(menu.locator(".dt-large-stats-error")).to_be_visible()

    assert unreadable_texts(menu) == []


def test_slow_change_is_readable(page: Page, large_server_url: str, held_routes: list[Route]) -> None:
    """``Sorting…`` and its Cancel button are readable."""
    _open_loaded(page, large_server_url)
    _route_sorted_reads(page, held_routes.append)
    _open_menu(page, "value").get_by_role("button", name="Desc", exact=True).click()
    expect(page.locator(".dt-large-status")).to_contain_text("Sorting…")

    assert unreadable_texts(page.locator("#table")) == []


def test_failed_change_is_readable(
    page: Page, large_server_url: str, expected_console_errors: list[str]
) -> None:
    """The failure of a sort, shown above the table, is readable."""
    expected_console_errors.extend(["failed to load rows", "status of 500"])
    _open_loaded(page, large_server_url)
    _route_sorted_reads(page, lambda route: route.fulfill(status=500, body="broken"))
    _open_menu(page, "value").get_by_role("button", name="Asc", exact=True).click()
    expect(page.locator(".dt-large-status")).to_have_text("Failed to apply the sort or filter.")

    assert unreadable_texts(page.locator("#table")) == []


def test_failed_table_information_is_readable(
    page: Page, large_server_url: str, expected_console_errors: list[str]
) -> None:
    """The failures shown by the table and the index without the table information are readable."""
    expected_console_errors.extend(["failed to load the table", "failed to load the columns", "status of 500"])
    page.route(f"**{INFO_URL}", lambda route: route.fulfill(status=500, body="boom"))
    _open(page, large_server_url)
    expect(page.locator(".dt-large-status")).to_have_text("Failed to load the table.")
    expect(page.locator(".dt-large-index-status")).to_have_text("Failed to load the columns.")

    assert unreadable_texts(page.locator("#table")) == []
    assert unreadable_texts(page.locator("#index")) == []


def test_texts_are_readable_with_the_htmx_style_sheet_last(
    page: Page, large_server_url: str, expected_console_errors: list[str]
) -> None:
    """The table's message takes the page's color also when ``datatable.css`` comes after ``large_table.css``."""
    expected_console_errors.extend(["failed to load the table", "status of 500"])
    page.route(f"**{INFO_URL}", lambda route: route.fulfill(status=500, body="boom"))
    _open(page, large_server_url + THEME_URL)
    page.locator('link[href*="datatable.css"]').evaluate(
        """link => new Promise((resolve) => {
            link.addEventListener("load", resolve, { once: true });
            document.head.append(link);
        })"""
    )
    status = page.locator("#table .dt-large-status")
    expect(status).to_have_text("Failed to load the table.")

    assert _color(status) == PAGE_TEXT


@kept_looks
@theme_holders
def test_light_scheme_and_fixed_themes_keep_their_look(
    page: Page,
    large_server_url: str,
    expected_console_errors: list[str],
    holder: str,
    scheme: str,
    theme: str | None,
    texts: tuple[str, str, str],
) -> None:
    """In the light scheme or under ``data-dt-theme``, the texts keep the table's and the browser's colors."""
    expected_console_errors.extend(["failed to load rows", "status of 500"])
    fg, muted, danger = texts
    _open_loaded(page, large_server_url, scheme)
    _fix_theme(page, holder, theme)
    page.evaluate("() => document.body.insertAdjacentHTML('beforeend', '<input placeholder=\"plain\">')")
    plain_placeholder = _color(page.locator("body > input"), "::placeholder")

    assert _color(page.locator("#table")) == fg
    assert _color(page.locator('.dt-large-grid [role="gridcell"]').first) == fg
    assert _color(page.locator("#index")) == fg
    assert _color(page.locator(".dt-large-index-name").first) == fg
    assert _color(page.locator(".dt-large-index-count")) == muted
    assert _color(page.locator(".dt-large-index-search"), "::placeholder") == plain_placeholder

    _route_sorted_reads(page, lambda route: route.fulfill(status=500, body="broken"))
    _open_menu(page, "value").get_by_role("button", name="Asc", exact=True).click()
    status = page.locator(".dt-large-status")
    expect(status).to_have_text("Failed to apply the sort or filter.")
    assert _color(status) == danger


@kept_looks
@theme_holders
def test_light_scheme_and_fixed_themes_keep_the_color_of_the_index_failure(
    page: Page,
    large_server_url: str,
    expected_console_errors: list[str],
    holder: str,
    scheme: str,
    theme: str | None,
    texts: tuple[str, str, str],
) -> None:
    """In the light scheme or under ``data-dt-theme``, the failure of the index stays red."""
    expected_console_errors.extend(["failed to load the table", "failed to load the columns", "status of 500"])
    page.route(f"**{INFO_URL}", lambda route: route.fulfill(status=500, body="boom"))
    _open(page, large_server_url, scheme)
    _fix_theme(page, holder, theme)
    status = page.locator(".dt-large-index-status")
    expect(status).to_have_text("Failed to load the columns.")

    assert _color(status) == texts[2]

"""Browser tests of the large table's column menus: one column's summary, asked for once."""

from __future__ import annotations

import json
import re

import pytest
from large_demo_app import CANCEL_URL, STATS_URL, TALL_KINDS, TALL_ROWS, WIDE_ROWS
from playwright.sync_api import FloatRect, Locator, Page, Request, Route, expect
from waiting import wait_for, wait_for_large_table

from awesome_datatable.formatting import format_value

pytestmark = pytest.mark.e2e

# Positions of the tall demo table's columns.
VALUE, NAME, TIME, FLAG, KIND = 1, 2, 3, 4, 6


def _bodies(page: Page, url: str) -> list[dict]:
    """Collect the JSON bodies of the requests to a URL that the page sends from now on."""
    bodies: list[dict] = []

    def on_request(request: Request) -> None:
        """Record the body of a request to the URL."""
        if request.url.endswith(url):
            bodies.append(json.loads(request.post_data or "null"))

    page.on("request", on_request)
    return bodies


def _open(page: Page, url: str, width: int = 1800) -> None:
    """Open the demo page, by default wide enough for every column, and wait for the table information."""
    page.set_viewport_size({"width": width, "height": 720})
    page.goto(url)
    wait_for_large_table(page)


def _button(page: Page, name: str) -> Locator:
    """Return the button opening a column's menu."""
    return page.get_by_role("button", name=f"{name} menu", exact=True)


def _menu(page: Page) -> Locator:
    """Return the column menu."""
    return page.locator(".dt-large-menu")


def test_menu_asks_for_its_column_once_and_shows_the_histogram(page: Page, large_server_url: str) -> None:
    """A float column's menu asks for that column only, then shows its rows and its bins."""
    stats = _bodies(page, STATS_URL)
    _open(page, large_server_url)
    button = _button(page, "value")
    expect(button).to_have_attribute("aria-haspopup", "dialog")
    expect(button).to_have_attribute("aria-expanded", "false")

    button.click()

    menu = _menu(page)
    expect(menu).to_be_visible()
    expect(menu).to_have_attribute("role", "dialog")
    expect(menu).to_have_attribute("aria-label", "value menu")
    expect(menu.locator(".dt-large-stats-rows")).to_have_text(f"{TALL_ROWS} rows")
    expect(menu.locator(".dt-large-stats-nulls")).to_have_text("0 null")
    expect(menu.locator(".dt-large-menu-title")).to_have_text("value f64")
    bins = menu.locator(".dt-large-bin")
    expect(bins.first).to_be_attached()
    assert 0 < bins.count() <= 20
    expect(menu.locator(".dt-large-ticks span")).to_have_text(["0", format_value((TALL_ROWS - 1) / 4)])
    expect(menu.locator(".dt-large-top-values")).to_have_count(0)
    expect(button).to_have_attribute("aria-expanded", "true")
    assert len(stats) == 1
    assert stats[0]["column"] == VALUE

    page.keyboard.press("Escape")
    expect(menu).to_be_hidden()
    expect(button).to_have_attribute("aria-expanded", "false")
    button.click()

    expect(menu.locator(".dt-large-stats-rows")).to_have_text(f"{TALL_ROWS} rows")
    expect(menu.locator(".dt-large-bin")).to_have_count(bins.count())
    page.wait_for_timeout(200)
    assert len(stats) == 1


def test_menu_of_a_categorical_column_shows_five_values_and_the_others(
    page: Page, large_server_url: str
) -> None:
    """A categorical column shows its 5 most frequent values and the rows of the rest."""
    stats = _bodies(page, STATS_URL)
    _open(page, large_server_url)

    _button(page, "kind").click()

    menu = _menu(page)
    values = menu.locator(".dt-large-top-value:not(.dt-large-top-others)")
    expect(values).to_have_count(5)
    expect(values.locator(".dt-large-top-label")).to_have_text([f"kind-{index}" for index in range(5)])
    expect(values.first.locator(".dt-large-count")).to_have_text(str(TALL_ROWS // TALL_KINDS))
    others = (TALL_KINDS - 5) * TALL_ROWS // TALL_KINDS
    expect(menu.locator(".dt-large-top-others")).to_have_text(f"{others} others")
    expect(menu.locator(".dt-large-histogram")).to_have_count(0)
    assert [body["column"] for body in stats] == [KIND]


def test_menus_of_a_bool_and_a_text_column(page: Page, large_server_url: str) -> None:
    """A bool column lists both values without others; a text column has only its counts."""
    _open(page, large_server_url)
    menu = _menu(page)

    _button(page, "flag").click()

    values = menu.locator(".dt-large-top-value")
    expect(values.locator(".dt-large-top-label")).to_have_text(["false", "true"])
    expect(menu.locator(".dt-large-top-others")).to_have_count(0)

    _button(page, "name").click()

    expect(menu).to_have_attribute("aria-label", "name menu")
    expect(menu.locator(".dt-large-stats-rows")).to_have_text(f"{TALL_ROWS} rows")
    expect(menu.locator(".dt-large-histogram, .dt-large-top-values")).to_have_count(0)


def test_one_menu_is_open_and_its_button_closes_it(page: Page, large_server_url: str) -> None:
    """Opening another column's menu moves the menu there; the open column's button closes it."""
    _open(page, large_server_url)
    menu = _menu(page)
    value, time_button = _button(page, "value"), _button(page, "time")

    value.click()
    expect(menu.locator(".dt-large-bin").first).to_be_attached()
    time_button.click()

    expect(menu).to_have_attribute("aria-label", "time menu")
    expect(menu.locator(".dt-large-ticks span").first).to_have_text("2026-01-01 00:00:00")
    expect(page.locator(".dt-large-menu:popover-open")).to_have_count(1)
    expect(value).to_have_attribute("aria-expanded", "false")
    expect(time_button).to_have_attribute("aria-expanded", "true")
    menu_box = menu.bounding_box()
    button_box = time_button.bounding_box()
    assert menu_box is not None and button_box is not None
    assert menu_box["y"] >= button_box["y"] + button_box["height"]

    time_button.click()

    expect(menu).to_be_hidden()
    expect(time_button).to_have_attribute("aria-expanded", "false")


def test_closing_before_the_summary_cancels_it_and_drops_its_late_answer(
    page: Page, large_server_url: str, held_routes: list[Route]
) -> None:
    """A menu closed while loading posts the cancel; the held answer never shows elsewhere."""
    page.route(f"**{STATS_URL}", lambda route: held_routes.append(route))
    cancels = _bodies(page, CANCEL_URL)
    _open(page, large_server_url)
    menu = _menu(page)

    _button(page, "value").click()

    expect(menu.locator(".dt-large-stats-loading")).to_have_text("Loading…")
    wait_for(page, lambda: len(held_routes) == 1)
    first = held_routes[0]
    first_seq = json.loads(first.request.post_data)["seq"]

    page.keyboard.press("Escape")

    expect(menu).to_be_hidden()
    wait_for(page, lambda: cancels == [{"seq": first_seq}])

    _button(page, "time").click()

    wait_for(page, lambda: len(held_routes) == 2)
    second = held_routes[1]
    assert json.loads(second.request.post_data) == {"seq": first_seq + 1, "column": TIME}
    stale = {
        "seq": first_seq,
        "column": {"name": "value", "type": "f64"},
        "rows": 1,
        "nulls": 7,
        "histogram": {
            "kind": "float",
            "minimum": "stale",
            "maximum": "stale",
            "bins": [{"lower": "stale", "upper": "stale", "count": 1, "in_filter": True}],
        },
        "values": None,
        "others": 0,
    }
    first.fulfill(json=stale)
    page.wait_for_timeout(200)
    expect(menu.locator(".dt-large-stats-loading")).to_have_text("Loading…")

    second.fallback()

    expect(menu.locator(".dt-large-stats-rows")).to_have_text(f"{TALL_ROWS} rows")
    expect(menu.locator(".dt-large-ticks span").first).to_have_text("2026-01-01 00:00:00")
    expect(menu.get_by_text("stale")).to_have_count(0)
    assert len(cancels) == 1


def test_failed_summary_is_shown_in_the_menu(
    page: Page, large_server_url: str, expected_console_errors: list[str]
) -> None:
    """A summary answered 500 shows the failure; the menu opened again asks again."""
    expected_console_errors.extend(["failed to load the column summary", "status of 500"])
    stats = _bodies(page, STATS_URL)
    _open(page, large_server_url)
    page.route(f"**{STATS_URL}", lambda route: route.fulfill(status=500, body="boom"))
    menu = _menu(page)
    button = _button(page, "value")

    button.click()

    expect(menu.locator(".dt-large-stats-error")).to_have_text("Failed to load the column summary.")
    page.unroute(f"**{STATS_URL}")
    page.keyboard.press("Escape")

    button.click()

    expect(menu.locator(".dt-large-stats-rows")).to_have_text(f"{TALL_ROWS} rows")
    expect(menu.locator(".dt-large-stats-error")).to_have_count(0)
    assert [body["column"] for body in stats] == [VALUE, VALUE]


def test_cancelled_answer_leaves_the_menu_loading(page: Page, large_server_url: str) -> None:
    """``{"cancelled": true}`` of the latest summary changes nothing in the menu."""
    _open(page, large_server_url)

    def answer_cancelled(route: Route) -> None:
        """Answer the summary as cancelled."""
        seq = json.loads(route.request.post_data)["seq"]
        route.fulfill(json={"seq": seq, "cancelled": True})

    page.route(f"**{STATS_URL}", answer_cancelled)

    _button(page, "value").click()

    page.wait_for_timeout(200)
    expect(_menu(page).locator(".dt-large-stats-loading")).to_have_text("Loading…")


@pytest.mark.large_table("wide")
def test_menu_follows_its_column_and_destroy_closes_it(page: Page, large_server_url: str) -> None:
    """The open menu moves with its column as the table scrolls, stays once it is out of view; destroy closes it."""
    _open(page, large_server_url, width=1200)
    menu = _menu(page)
    _button(page, "c0002").click()
    expect(menu.locator(".dt-large-stats-rows")).to_have_text(f"{WIDE_ROWS} rows")
    before = menu.bounding_box()
    assert before is not None

    page.evaluate("() => window.largeTable.scrollToColumn(1)")

    wait_for(page, lambda: abs((menu.bounding_box() or before)["x"] - (before["x"] - 192)) < 2)
    moved = menu.bounding_box()
    assert moved is not None

    page.evaluate("() => window.largeTable.scrollToColumn(100)")

    expect(_button(page, "c0100")).to_be_visible()
    expect(_button(page, "c0002")).to_have_count(0)
    expect(menu).to_be_visible()
    assert menu.bounding_box() == moved
    expect(page.locator('.dt-large-menu-button[aria-expanded="true"]')).to_have_count(0)

    page.evaluate("() => window.largeTable.destroy()")

    expect(page.locator(".dt-large-menu")).to_have_count(0)


# Narrows the column name in the menu so that a short name is cut, as a very
# long name is in a menu as wide as it can be.
NARROW_NAME = ".dt-large-menu-name { max-width: 3ch; }"
# The least room between the column menu and the window's edge (MENU_MARGIN_PX
# of large_table.js).
MENU_MARGIN_PX = 8


def _name(page: Page) -> Locator:
    """Return the column name in the column menu."""
    return _menu(page).locator(".dt-large-menu-name")


def _lines(name: Locator) -> int:
    """Count the lines that the text of the menu's column name is laid out on."""
    return name.evaluate(
        """(node) => {
            const range = document.createRange();
            range.selectNodeContents(node);
            return new Set([...range.getClientRects()].map((rect) => Math.round(rect.top))).size;
        }"""
    )


def _height(name: Locator) -> float:
    """Return the height of the menu's column name."""
    box = name.bounding_box()
    assert box is not None
    return box["height"]


def _shows_all(name: Locator) -> bool:
    """Return whether the whole text of the menu's column name is in its box."""
    return name.evaluate("(node) => node.scrollWidth <= node.clientWidth && node.scrollHeight <= node.clientHeight")


def _expect_one_line(name: Locator) -> None:
    """Check that the menu's column name is cut on one line, as a button that shows it whole."""
    expect(name).to_have_attribute("aria-expanded", "false")
    assert _lines(name) == 1
    assert not _shows_all(name)


def _open_cut_name(page: Page, large_server_url: str, height: int = 720) -> Locator:
    """Open the value column's menu with its name cut, and return the name."""
    _open(page, large_server_url)
    page.set_viewport_size({"width": 1800, "height": height})
    page.add_style_tag(content=NARROW_NAME)
    _button(page, "value").click()
    expect(_menu(page).locator(".dt-large-stats-rows")).to_have_text(f"{TALL_ROWS} rows")
    return _name(page)


def test_a_cut_column_name_is_one_line_and_a_click_shows_it_whole(page: Page, large_server_url: str) -> None:
    """A cut name is one line beside its type, a button titled with the name; a click shows it all, another folds it."""
    name = _open_cut_name(page, large_server_url)
    type_ = _menu(page).locator(".dt-large-menu-title .dt-large-type")

    expect(name).to_have_attribute("role", "button")
    expect(name).to_have_attribute("tabindex", "0")
    expect(name).to_have_attribute("title", "value")
    expect(name).to_have_css("cursor", "pointer")
    _expect_one_line(name)
    expect(type_).to_be_visible()
    expect(type_).to_have_text("f64")
    assert type_.evaluate("(node) => node.scrollWidth <= node.clientWidth")
    expect(_menu(page).locator(".dt-large-menu-title")).to_have_text("value f64")
    folded = _height(name)

    name.click()

    expect(name).to_have_attribute("aria-expanded", "true")
    assert _lines(name) > 1
    assert _height(name) > folded
    assert _shows_all(name)
    expect(name).to_have_attribute("role", "button")
    expect(name).to_have_attribute("title", "value")

    name.click()

    _expect_one_line(name)
    assert _height(name) == folded


def test_the_menu_stays_in_the_window_as_the_name_shows_whole(page: Page, large_server_url: str) -> None:
    """A menu that just fits below its button is placed again inside the window when its name grows."""
    name = _open_cut_name(page, large_server_url)
    menu = _menu(page)
    box = menu.bounding_box()
    assert box is not None
    # The window leaves 4 pixels below the menu besides its margin.
    height = int(box["y"] + box["height"]) + MENU_MARGIN_PX + 4
    page.set_viewport_size({"width": 1800, "height": height})
    wait_for(page, lambda: page.evaluate("() => window.innerHeight") == height)
    assert menu.bounding_box() == box

    name.click()

    expect(name).to_have_attribute("aria-expanded", "true")
    grown = menu.bounding_box()
    assert grown is not None
    assert grown["height"] > box["height"] + 4
    assert grown["y"] + grown["height"] <= height - MENU_MARGIN_PX + 0.5


def test_keys_toggle_a_cut_column_name_and_space_does_not_scroll(page: Page, large_server_url: str) -> None:
    """Enter and Space on the focused name show it whole and fold it; Space leaves the menu where it is scrolled."""
    name = _open_cut_name(page, large_server_url, height=240)
    menu = _menu(page)
    assert menu.evaluate("(node) => node.scrollHeight > node.clientHeight")
    name.focus()

    page.keyboard.press("Enter")
    expect(name).to_have_attribute("aria-expanded", "true")
    page.keyboard.press("Enter")
    _expect_one_line(name)
    page.keyboard.press("Space")
    expect(name).to_have_attribute("aria-expanded", "true")
    assert _shows_all(name)
    page.keyboard.press("Space")
    _expect_one_line(name)

    assert menu.evaluate("(node) => node.scrollTop") == 0
    expect(name).to_be_focused()


def test_a_click_ending_a_selection_keeps_the_name_whole(page: Page, large_server_url: str) -> None:
    """Selecting the whole name with the mouse, to copy it, does not fold it; nor does a click on the selected name."""
    name = _open_cut_name(page, large_server_url)
    name.click()
    expect(name).to_have_attribute("aria-expanded", "true")
    box = name.bounding_box()
    assert box is not None

    page.mouse.move(box["x"] + 1, box["y"] + 2)
    page.mouse.down()
    page.mouse.move(box["x"] + box["width"] - 1, box["y"] + box["height"] - 2, steps=5)
    page.mouse.up()

    assert page.evaluate("() => document.getSelection().toString()") != ""
    expect(name).to_have_attribute("aria-expanded", "true")

    name.evaluate("(node) => document.getSelection().selectAllChildren(node)")
    name.dispatch_event("click")

    expect(name).to_have_attribute("aria-expanded", "true")


def test_the_whole_name_stays_while_the_menu_is_drawn_again_and_folds_as_it_opens(
    page: Page, large_server_url: str
) -> None:
    """Apply and Clear filter keep the whole name; the menu opened again shows it on one line."""
    name = _open_cut_name(page, large_server_url)
    menu = _menu(page)
    name.click()
    expect(name).to_have_attribute("aria-expanded", "true")

    menu.get_by_role("textbox", name="Minimum of value").fill("10")
    menu.get_by_role("button", name="Apply").click()
    expect(page.locator(".dt-large-corner")).to_have_text(f"{TALL_ROWS - 40} of {TALL_ROWS} rows")
    expect(name).to_have_attribute("aria-expanded", "true")

    menu.get_by_role("button", name="Clear filter").click()

    expect(page.locator(".dt-large-corner")).to_have_text(f"{TALL_ROWS} rows")
    expect(name).to_have_attribute("aria-expanded", "true")
    assert _shows_all(name)

    page.keyboard.press("Escape")
    expect(menu).to_be_hidden()
    _button(page, "value").click()

    _expect_one_line(name)


def test_a_name_that_fits_is_plain_text(page: Page, large_server_url: str) -> None:
    """A name on one line without being cut has no button role, focus, state, or title, and a click does nothing."""
    _open(page, large_server_url)
    _button(page, "value").click()
    name = _name(page)
    expect(name).to_have_text("value")
    assert _shows_all(name)

    name.click()

    for attribute in ("role", "tabindex", "aria-expanded", "title"):
        expect(name).not_to_have_attribute(attribute, re.compile(".*"))


# The window of the tests that compare where the menu is.
WINDOW = {"width": 1800, "height": 900}


def _hold_stats(page: Page) -> list[Route]:
    """Keep the requests for summaries from now on unanswered, and return the list they are added to."""
    held: list[Route] = []
    page.route(f"**{STATS_URL}", lambda route: held.append(route))
    return held


def _box(locator: Locator) -> FloatRect:
    """Return where a shown element is."""
    box = locator.bounding_box()
    assert box is not None
    return box


def _open_loading(page: Page, url: str, name: str, past_window: float) -> list[Route]:
    """Open a column's menu, its summary held, with the button so low that the loaded menu does not fit below it.

    Parameters
    ----------
    page : Page
        Page of the test.
    url : str
        Address of the demo page.
    name : str
        Column whose menu opens.
    past_window : float
        How far the menu with its summary would reach past the room below
        the button (negative: it fits, with so much to spare).

    Returns
    -------
    list[Route]
        The held requests for summaries: that of the open menu.
    """
    page.set_viewport_size({"width": WINDOW["width"], "height": WINDOW["height"]})
    page.goto(url)
    wait_for_large_table(page)
    _button(page, name).click()
    expect(_menu(page).locator(".dt-large-stats-rows")).to_be_visible()
    # Under its button, the loaded menu ends here; the table is then pushed down.
    menu = _box(_menu(page))
    lowered = WINDOW["height"] - MENU_MARGIN_PX + past_window - (menu["y"] + menu["height"])
    assert lowered > 0
    page.goto(url)
    page.add_style_tag(content=f"#table {{ margin-top: {lowered}px; }}")
    wait_for_large_table(page)
    held = _hold_stats(page)
    _button(page, name).click()
    expect(_menu(page).locator(".dt-large-stats-loading")).to_be_visible()
    wait_for(page, lambda: len(held) == 1)
    return held


@pytest.mark.parametrize(
    ("past_window", "below"),
    [
        pytest.param(-20, True, id="below"),
        pytest.param(200, False, id="above"),
        # As high as "Loading…" alone, the menu would fit below.
        pytest.param(10, False, id="fits-only-while-loading"),
    ],
)
def test_a_summary_that_arrives_leaves_the_menu_where_it_is(
    page: Page, large_server_url: str, past_window: float, below: bool
) -> None:
    """The menu and its Desc stay as the summary arrives, so a press aimed before it still sorts."""
    held = _open_loading(page, large_server_url, "value", past_window)
    menu = _menu(page)
    desc = menu.get_by_role("button", name="Desc")
    menu_before, before = _box(menu), _box(desc)

    held[0].continue_()
    expect(menu.locator(".dt-large-histogram")).to_be_visible()

    assert _box(desc) == before
    menu_after = _box(menu)
    assert (menu_after["x"], menu_after["y"]) == (menu_before["x"], menu_before["y"])
    assert (menu_before["y"] > _box(_button(page, "value"))["y"]) == below

    page.mouse.click(before["x"] + before["width"] / 2, before["y"] + before["height"] / 2)

    expect(page.locator('.dt-large-colhead[aria-sort="descending"]')).to_have_count(1)
    expect(menu).to_be_visible()


def test_a_summary_that_fails_leaves_the_menu_where_it_is(
    page: Page, large_server_url: str, expected_console_errors: list[str]
) -> None:
    """The failure, lower than a summary, does not pull a menu above its button down to it."""
    expected_console_errors.extend(["failed to load the column summary", "status of 500"])
    held = _open_loading(page, large_server_url, "value", past_window=200)
    menu = _menu(page)
    before = _box(menu)

    held[0].fulfill(status=500, body="boom")
    expect(menu.locator(".dt-large-stats-error")).to_be_visible()

    after = _box(menu)
    assert (after["x"], after["y"]) == (before["x"], before["y"])


def test_a_new_filter_leaves_the_menu_where_it_is(page: Page, large_server_url: str) -> None:
    """The menu stays while the summary under a new filter is asked for, and as it arrives."""
    held = _open_loading(page, large_server_url, "value", past_window=200)
    menu = _menu(page)
    held[0].continue_()
    expect(menu.locator(".dt-large-histogram")).to_be_visible()
    before = _box(menu)

    menu.get_by_role("textbox", name="Minimum of value").fill("10")
    menu.get_by_role("button", name="Apply").click()
    wait_for(page, lambda: len(held) == 2)

    expect(menu.locator(".dt-large-stats-loading")).to_be_visible()
    assert _box(menu) == pytest.approx(before, abs=1)

    held[1].continue_()
    expect(menu.locator(".dt-large-histogram")).to_be_visible()

    assert _box(menu) == pytest.approx(before, abs=1)


@pytest.mark.parametrize(
    ("name", "ends", "histogram_width"),
    [
        pytest.param("value", None, "8rem", id="short-numbers"),
        pytest.param("row", ("1700000000000", "1800000000000"), "8rem", id="long-numbers"),
        pytest.param("time", None, "8rem", id="datetimes"),
        pytest.param("time", None, "5rem", id="datetimes-in-a-narrow-histogram"),
    ],
)
def test_a_loading_menu_is_as_high_as_with_a_histogram(
    page: Page, large_server_url: str, name: str, ends: tuple[str, str] | None, histogram_width: str
) -> None:
    """While loading, the summary part keeps the room of the histogram, unseen and hidden from screen readers.

    ``ends`` replaces the smallest and largest value of the answer.
    """
    _open(page, large_server_url)
    page.add_style_tag(content=f"#table .dt-large-menu {{ --dt-histogram-width: {histogram_width}; }}")
    held = _hold_stats(page)
    _button(page, name).click()
    part = _menu(page).locator(".dt-large-stats")
    expect(part.locator(".dt-large-stats-loading")).to_be_visible()
    wait_for(page, lambda: len(held) == 1)
    loading = _box(part)
    room = part.locator(".dt-large-histogram-room")
    expect(room).to_have_css("visibility", "hidden")
    expect(room).to_have_attribute("aria-hidden", "true")

    answer = held[0].fetch().json()
    if ends is not None:
        answer["histogram"]["minimum"], answer["histogram"]["maximum"] = ends
    held[0].fulfill(json=answer)
    expect(part.locator(".dt-large-histogram")).to_be_visible()

    assert _box(part)["height"] == pytest.approx(loading["height"], abs=1)
    expect(room).to_have_count(0)


def _open_grown(page: Page, large_server_url: str) -> FloatRect:
    """Open the menu of the kind column, which its values make higher than the room below; return where it opened."""
    held = _open_loading(page, large_server_url, "kind", past_window=60)
    menu = _menu(page)
    before = _box(menu)
    assert before["y"] > _box(_button(page, "kind"))["y"]
    held[0].continue_()
    expect(menu.locator(".dt-large-choice")).to_have_count(TALL_KINDS)
    return before


def test_a_menu_that_grows_past_the_window_scrolls_where_it_is(page: Page, large_server_url: str) -> None:
    """A summary higher than the room below keeps the menu's top, ends it at the margin, and scrolls inside it."""
    before = _open_grown(page, large_server_url)
    menu = _menu(page)

    grown = _box(menu)
    assert (grown["x"], grown["y"]) == (before["x"], before["y"])
    assert grown["y"] + grown["height"] == pytest.approx(WINDOW["height"] - MENU_MARGIN_PX, abs=0.5)

    page.mouse.move(grown["x"] + 20, grown["y"] + 10)
    page.mouse.wheel(0, 1000)
    wait_for(page, lambda: menu.evaluate("(node) => node.scrollTop") > 0)
    page.evaluate("() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)))")

    assert _box(menu) == grown


def test_a_menu_cut_at_the_window_is_whole_again_as_the_window_grows(page: Page, large_server_url: str) -> None:
    """Placed again for a new window, the menu is measured without the limit it had in the old one."""
    _open_grown(page, large_server_url)
    menu = _menu(page)
    assert menu.evaluate("(node) => node.scrollHeight > node.clientHeight")

    page.set_viewport_size({"width": WINDOW["width"], "height": WINDOW["height"] + 300})

    wait_for(page, lambda: menu.evaluate("(node) => node.scrollHeight <= node.clientHeight"))


def test_a_menu_that_widens_ends_at_the_margin_of_the_window(page: Page, large_server_url: str) -> None:
    """Long values widen a menu at the right of the window up to its margin, not past it, and do not move it."""
    _open(page, large_server_url)
    button = _box(_button(page, "kind"))
    # The menu, wider than the 60 pixels right of its button's left edge, opens at the margin.
    width = int(button["x"]) + 60
    page.set_viewport_size({"width": width, "height": 720})
    held = _hold_stats(page)
    _button(page, "kind").click()
    menu = _menu(page)
    wait_for(page, lambda: len(held) == 1)
    before = _box(menu)
    assert before["x"] + before["width"] == pytest.approx(width - MENU_MARGIN_PX, abs=0.5)
    answer = held[0].fetch().json()
    for item in answer["values"]:
        item["value"] = f"a long value of the column {item['value']}"

    held[0].fulfill(json=answer)
    expect(menu.locator(".dt-large-choice")).to_have_count(TALL_KINDS)

    after = _box(menu)
    assert after["x"] == before["x"]
    assert after["x"] + after["width"] <= width - MENU_MARGIN_PX + 0.5


def _open_out_of_view(page: Page) -> list[Route]:
    """Open the menu of the kind column, its summary held, and scroll the column out of view; return the held requests."""
    page.evaluate("() => window.largeTable.scrollToColumn(6)")
    held = _hold_stats(page)
    _button(page, "kind").click()
    wait_for(page, lambda: len(held) == 1)
    page.evaluate("() => window.largeTable.scrollToColumn(0)")
    expect(_button(page, "kind")).to_have_count(0)
    return held


def _set_window_height(page: Page, height: int) -> None:
    """Resize the window, keeping its width of 500 pixels."""
    page.set_viewport_size({"width": 500, "height": height})
    wait_for(page, lambda: page.evaluate("() => window.innerHeight") == height)


def test_a_menu_whose_column_is_out_of_view_grows_inside_a_resized_window(page: Page, large_server_url: str) -> None:
    """With its column scrolled away and the window made lower, the menu keeps its place and ends at the new margin."""
    _open(page, large_server_url, width=500)
    held = _open_out_of_view(page)
    menu = _menu(page)
    before = _box(menu)
    # The menu just fits as it loads, and not with its values.
    height = int(before["y"] + before["height"]) + MENU_MARGIN_PX + 1
    _set_window_height(page, height)

    held[0].continue_()
    expect(menu.locator(".dt-large-choice")).to_have_count(TALL_KINDS)

    after = _box(menu)
    assert (after["x"], after["y"]) == (before["x"], before["y"])
    assert after["y"] + after["height"] <= height - MENU_MARGIN_PX + 0.5


def test_a_menu_whose_column_is_out_of_view_moves_into_a_much_lower_window(page: Page, large_server_url: str) -> None:
    """A window that ends where the menu begins moves it up whole; back in view, its column has it again."""
    _open(page, large_server_url, width=500)
    _set_window_height(page, 900)
    page.add_style_tag(content="#table { margin-top: 350px; }")
    _open_out_of_view(page)
    menu = _menu(page)
    before = _box(menu)
    height = int(before["y"]) + MENU_MARGIN_PX

    _set_window_height(page, height)

    wait_for(page, lambda: _box(menu)["y"] < before["y"])
    after = _box(menu)
    assert after["x"] == before["x"]
    assert after["height"] == pytest.approx(before["height"], abs=0.5)
    assert after["y"] + after["height"] == pytest.approx(height - MENU_MARGIN_PX, abs=0.5)

    _set_window_height(page, 900)
    page.evaluate("() => window.largeTable.scrollToColumn(6)")

    expect(_button(page, "kind")).to_be_visible()
    wait_for(page, lambda: _box(menu) == before)

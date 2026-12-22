"""Browser tests of the table on a light-only page while the browser is in dark mode.

The demo page has a white background and black text in every color scheme. The
table takes its dark defaults, so its texts must be readable on the background
actually drawn behind them. A scheme fixed with ``data-dt-theme`` and the light
scheme keep their own look.
"""

from __future__ import annotations

import pytest
from datatable_menu import apply_column_menu, choose_null_filter, open_column_menu
from playwright.sync_api import Locator, Page, expect

# Two of the three rows per page, so that the page number input is shown.
pytestmark = [pytest.mark.e2e, pytest.mark.table_config(page_size=2)]

# Contrast that WCAG 2 asks of normal text (level AA).
READABLE_CONTRAST = 4.5
WHITE_PAGE = "body { background: rgb(255, 255, 255); color: rgb(0, 0, 0); }"
TRANSPARENT = "rgba(0, 0, 0, 0)"
# Defaults of the dark scheme: --dt-bg, --dt-row-hover-bg, and --dt-row-selected-bg.
DARK_BG = "rgb(13, 17, 23)"
DARK_HOVER_BG = "rgb(28, 33, 40)"
DARK_SELECTED_BG = "rgb(27, 42, 64)"
# Defaults of --dt-fg and --dt-muted.
LIGHT_TEXTS = ("rgb(31, 35, 40)", "rgb(95, 107, 122)")
DARK_TEXTS = ("rgb(230, 237, 243)", "rgb(154, 165, 177)")

# Shown texts of the table whose contrast with the closest opaque background
# under them is below the limit, as "text (contrast)". Disabled controls are
# left out: the browser grays them out.
UNREADABLE_TEXTS = """(root, limit) => {
  const channels = (color) => color.match(/[\\d.]+/g).map(Number);
  const luminance = (color) => {
    const [r, g, b] = channels(color).slice(0, 3).map((value) => {
      const part = value / 255;
      return part <= 0.04045 ? part / 12.92 : ((part + 0.055) / 1.055) ** 2.4;
    });
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  };
  const backgroundUnder = (element) => {
    for (let node = element; node; node = node.parentElement) {
      const color = getComputedStyle(node).backgroundColor;
      const [, , , alpha = 1] = channels(color);
      if (alpha === 1) return color;
    }
    throw new Error("no opaque background");
  };
  const found = [];
  const texts = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  while (texts.nextNode()) {
    const text = texts.currentNode.textContent.trim();
    const element = texts.currentNode.parentElement;
    if (!text || !element.checkVisibility() || element.closest(":disabled, select")) continue;
    const pair = [getComputedStyle(element).color, backgroundUnder(element)].map(luminance);
    const contrast = (Math.max(...pair) + 0.05) / (Math.min(...pair) + 0.05);
    if (contrast < limit) found.push(`${text} (${contrast.toFixed(2)})`);
  }
  return found;
}"""


def _open(page: Page, url: str, scheme: str = "dark") -> Locator:
    """Open the demo on a white page in a color scheme and return the table's container."""
    page.emulate_media(color_scheme=scheme)
    page.goto(url)
    page.add_style_tag(content=WHITE_PAGE)
    page.mouse.move(0, 0)
    table = page.locator("#files")
    expect(table.locator("tbody tr").first).to_be_visible()
    return table


def _backgrounds(cells: Locator) -> set[str]:
    """Return the different computed backgrounds of some cells."""
    return set(cells.evaluate_all("cells => cells.map((cell) => getComputedStyle(cell).backgroundColor)"))


def _color(element: Locator) -> str:
    """Return the computed text color of an element."""
    return element.evaluate("element => getComputedStyle(element).color")


def test_every_body_cell_has_the_dark_background(page: Page, server_url: str) -> None:
    """All body cells, not only the pinned ones, have ``--dt-bg`` behind their light text."""
    table = _open(page, server_url)

    assert _backgrounds(table.locator("tbody td")) == {DARK_BG}


def test_hovered_and_selected_rows_keep_their_backgrounds(page: Page, server_url: str) -> None:
    """The backgrounds of the hovered and the selected row win over the cells' own."""
    table = _open(page, server_url)
    rows = table.locator("tbody tr")

    rows.nth(0).locator("td").nth(2).hover()
    assert _backgrounds(rows.nth(0).locator("td")) == {DARK_HOVER_BG}

    rows.nth(1).get_by_role("checkbox").check()
    page.mouse.move(0, 0)
    assert _backgrounds(rows.nth(0).locator("td")) == {DARK_BG}
    assert _backgrounds(rows.nth(1).locator("td")) == {DARK_SELECTED_BG}


@pytest.mark.table_config(page_size=1, max_selected=1)
def test_every_text_is_readable(page: Page, server_url: str) -> None:
    """The texts in and around the table are readable, with a chip, a selection, and its limit shown."""
    table = _open(page, server_url)
    menu = open_column_menu(table, "yield_pct")
    choose_null_filter(menu, "Is not null")
    apply_column_menu(menu)
    expect(table.locator(".dt-chip")).to_have_count(1)
    expect(table).not_to_have_attribute("aria-busy", "true")
    table.locator("tbody tr").first.get_by_role("checkbox").check()
    expect(table.locator(".dt-limit")).to_be_visible()
    expect(table.locator(".dt-page-jump")).to_be_visible()
    page.mouse.move(0, 0)

    assert table.evaluate(UNREADABLE_TEXTS, READABLE_CONTRAST) == []


def test_loading_text_is_readable(page: Page, server_url: str) -> None:
    """The text shown before the first fragment arrives is readable."""
    table = _open(page, server_url)
    table.evaluate("""root => { root.innerHTML = '<p class="dt-loading">Loading…</p>'; }""")

    assert table.evaluate(UNREADABLE_TEXTS, READABLE_CONTRAST) == []


@pytest.mark.parametrize(
    ("scheme", "theme", "texts"),
    [
        ("light", None, LIGHT_TEXTS),
        ("light", "light", LIGHT_TEXTS),
        ("light", "dark", DARK_TEXTS),
        ("dark", "light", LIGHT_TEXTS),
        ("dark", "dark", DARK_TEXTS),
    ],
)
@pytest.mark.parametrize("holder", ["#files", "body"])
def test_light_scheme_and_fixed_themes_keep_their_look(
    page: Page,
    server_url: str,
    holder: str,
    scheme: str,
    theme: str | None,
    texts: tuple[str, str],
) -> None:
    """In the light scheme or under ``data-dt-theme``, the page shows through the cells and the texts keep the table's colors."""
    table = _open(page, server_url, scheme)
    if theme is not None:
        page.locator(holder).evaluate("(element, theme) => { element.dataset.dtTheme = theme; }", theme)
    fg, muted = texts

    assert _backgrounds(table.locator("tbody td:not(.dt-pinned)")) == {TRANSPARENT}
    assert _color(table.locator("tbody td").last) == fg
    assert _color(table.locator(".dt-page-jump")) == fg
    assert _color(table.locator(".dt-shape")) == muted

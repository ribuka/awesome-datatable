"""Finding the texts of a page that are hard to read on the background drawn behind them."""

from __future__ import annotations

from playwright.sync_api import Locator

# Contrast that WCAG 2 asks of normal text (level AA).
READABLE_CONTRAST = 4.5
# Style of a page that is light in every color scheme.
WHITE_PAGE = "body { background: rgb(255, 255, 255); color: rgb(0, 0, 0); }"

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
  const check = (text, element, color) => {
    if (!text.trim() || !element.checkVisibility() || element.closest(":disabled, select")) return;
    const pair = [color, backgroundUnder(element)].map(luminance);
    const contrast = (Math.max(...pair) + 0.05) / (Math.min(...pair) + 0.05);
    if (contrast < limit) found.push(`${text.trim()} (${contrast.toFixed(2)})`);
  };
  const texts = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  while (texts.nextNode()) {
    const element = texts.currentNode.parentElement;
    check(texts.currentNode.textContent, element, getComputedStyle(element).color);
  }
  for (const input of root.querySelectorAll("input:not([type=checkbox], [type=radio])")) {
    const pseudo = input.value === "" ? "::placeholder" : null;
    check(input.value || input.placeholder, input, getComputedStyle(input, pseudo).color);
  }
  return found;
}"""


def unreadable_texts(root: Locator) -> list[str]:
    """Return the shown texts in an element that are hard to read.

    Parameters
    ----------
    root : Locator
        Element whose texts are checked.

    Returns
    -------
    list[str]
        ``text (contrast)`` for each text, also the value or the placeholder
        of an input, whose contrast with the closest opaque background under
        it is below ``READABLE_CONTRAST``. Disabled controls are left out:
        the browser grays them out.
    """
    return root.evaluate(UNREADABLE_TEXTS, READABLE_CONTRAST)

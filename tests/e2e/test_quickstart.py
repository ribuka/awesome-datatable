"""Browser tests of ``examples/quickstart.py``, the example of the README's Quickstart."""

from __future__ import annotations

import pytest
from playwright.sync_api import Page, expect

pytestmark = pytest.mark.e2e


def test_the_quickstart_shows_its_rows_and_the_search_narrows_them(
    page: Page, quickstart_url: str
) -> None:
    """The page shows the first 100 of 1,000 rows; searching a name leaves its row only."""
    page.goto(quickstart_url)
    expect(page.locator("#runs tbody tr")).to_have_count(100)
    page.locator("#runs-search").fill("run-0042")
    expect(page.locator("#runs tbody tr")).to_have_count(1)
    expect(page.locator("#runs tbody tr")).to_contain_text("run-0042")


def test_the_quickstart_answers_400_to_an_invalid_query(page: Page, quickstart_url: str) -> None:
    """A page number that is not a number is the client's error, not the server's."""
    response = page.request.get(f"{quickstart_url}/runs", params={"runs.page": "x"})
    assert response.status == 400

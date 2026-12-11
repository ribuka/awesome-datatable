"""Waiting in browser tests for a state that Playwright's ``expect`` cannot wait for."""

from __future__ import annotations

import time
from collections.abc import Callable

from playwright.sync_api import Page


def wait_for(page: Page, check: Callable[[], bool], timeout_ms: float = 5000) -> None:
    """Wait until a check on the test's side holds, failing after a timeout.

    A route handler of the sync API runs only while the test is inside a
    Playwright call, so a list it fills is read only after this has waited
    for it; the short waits between the checks let the handler run.

    Parameters
    ----------
    page : Page
        Page whose Playwright calls let the handlers run.
    check : Callable[[], bool]
        Condition to wait for.
    timeout_ms : float, default 5000
        Time to wait before failing, in milliseconds.
    """
    deadline = time.monotonic() + timeout_ms / 1000
    while not check():
        assert time.monotonic() < deadline, "the condition did not hold in time"
        page.wait_for_timeout(50)


def wait_for_large_table(page: Page) -> None:
    """Wait until the large table of the page (``window.largeTable``) has its table information.

    The page awaits ``ready`` and returns nothing. Returning the information
    would send all its columns to the test: for 100,000 columns it is 5 MB
    as JSON, which Playwright's driver connection reads by joining 32 KiB
    parts; that took 3.6 seconds and hundreds of megabytes of the test
    process, enough to run it out of memory while other workers fill the
    machine.

    Parameters
    ----------
    page : Page
        Page that has mounted the large table.
    """
    page.evaluate("async () => { await window.largeTable.ready; }")

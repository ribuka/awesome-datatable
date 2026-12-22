"""Fixtures serving the demo app to a browser driven by Playwright."""

from __future__ import annotations

import threading
import time
from collections.abc import Generator, Iterator
from contextlib import contextmanager, suppress
from dataclasses import replace
from pathlib import Path

import pytest
import uvicorn
from demo_app import create_app, demo_config
from large_demo_app import (
    create_large_app,
    demo_compile_expression,
    no_columns_frame,
    no_rows_frame,
    tall_frame,
    ten_columns_frame,
    very_wide_frame,
    wide_frame,
)
from playwright.sync_api import ConsoleMessage, Error, Page, Route
from server_port import listening_socket
from starlette.applications import Starlette

from awesome_datatable import TableConfig
from awesome_datatable_large.reader import LargeTableReader

STARTUP_TIMEOUT_S = 30.0
SHUTDOWN_TIMEOUT_S = 30.0


@pytest.fixture
def table_config(request: pytest.FixtureRequest) -> TableConfig:
    """Return the settings of the demo app's table for a test.

    The closest ``table_config`` marker (of the test, else of its module)
    replaces fields of ``demo_config``, such as
    ``@pytest.mark.table_config(page_size=2, max_selected=2)``.

    Parameters
    ----------
    request : pytest.FixtureRequest
        Request of the test.

    Returns
    -------
    TableConfig
        ``demo_config`` with the marker's fields replaced.
    """
    marker = request.node.get_closest_marker("table_config")
    changes = {} if marker is None else marker.kwargs
    return replace(demo_config(), **changes)


@contextmanager
def _serve(app: Starlette) -> Generator[str]:
    """Serve an app with uvicorn in a background thread.

    The listening socket is bound before the server starts, so the port is
    reserved without a race, and its port is one browsers connect to.

    The server runs on a selector event loop, as on Linux. On Windows uvicorn
    would choose the proactor event loop, whose transport skips detaching
    from the server when the browser has reset the connection (its
    ``shutdown`` raises ``ConnectionResetError``); the server's
    ``wait_closed`` then never returns, and stopping the server would wait
    ``SHUTDOWN_TIMEOUT_S`` and leave its thread running.

    Parameters
    ----------
    app : Starlette
        The app to serve.

    Yields
    ------
    str
        Base URL of the running server; the server stops on exit.
    """
    sock = listening_socket()
    port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, log_level="warning", loop="asyncio:SelectorEventLoop"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]})
    thread.start()
    try:
        deadline = time.monotonic() + STARTUP_TIMEOUT_S
        while not server.started:
            if not thread.is_alive() or time.monotonic() > deadline:
                pytest.fail("the demo app did not start")
            time.sleep(0.05)
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        thread.join(SHUTDOWN_TIMEOUT_S)
        sock.close()


@pytest.fixture
def server_url(table_config: TableConfig) -> Iterator[str]:
    """Serve the demo app with uvicorn in a background thread.

    Parameters
    ----------
    table_config : TableConfig
        Settings of the served table.

    Yields
    ------
    str
        Base URL of the running server, whose page ``/`` shows the table;
        the server stops on exit.
    """
    with _serve(create_app(table_config)) as url:
        yield url


@pytest.fixture(scope="session")
def large_parquet_files(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """Write the tall and the wide demo tables to Parquet files once.

    Parameters
    ----------
    tmp_path_factory : pytest.TempPathFactory
        Factory of the session's temporary directories.

    Returns
    -------
    dict[str, Path]
        The file of ``tall_frame`` (``"tall"``) and of ``wide_frame``
        (``"wide"``).
    """
    directory = tmp_path_factory.mktemp("large_tables")
    files = {"tall": directory / "tall.parquet", "wide": directory / "wide.parquet"}
    tall_frame().write_parquet(files["tall"])
    wide_frame().write_parquet(files["wide"])
    return files


@pytest.fixture
def large_reader(
    request: pytest.FixtureRequest, large_parquet_files: dict[str, Path], tmp_path: Path
) -> Iterator[LargeTableReader]:
    """Yield the reader of the large demo table of a test, and close it after.

    The closest ``large_table`` marker chooses the table, such as
    ``@pytest.mark.large_table("wide")``: ``"tall"`` (the default) and
    ``"wide"`` are Parquet files, ``"no_rows"`` (0 rows by 3 columns),
    ``"no_columns"`` (3 rows by 0 columns), ``"very_wide"`` (1 row by
    100,000 columns), and ``"ten_columns"`` (3 rows by 10 columns) are lazy
    frames.

    Parameters
    ----------
    request : pytest.FixtureRequest
        Request of the test.
    large_parquet_files : dict[str, Path]
        Files of the tall and the wide tables.
    tmp_path : Path
        Temporary directory of the test, under which the cache directory is.

    Yields
    ------
    LargeTableReader
        The reader of the chosen table, whose expression filters are
        compiled by ``demo_compile_expression``; it makes the copy of its
        table in the background (``copy_mode="background"``), stopped by ``close``
        after the test. The reader of ``"very_wide"`` makes no copy
        (``copy_mode="never"``): its tests do not sort, and making the copy of
        100,000 columns commits about 24 GB in a few seconds, which runs the
        other workers' browsers and tests out of memory.
    """
    marker = request.node.get_closest_marker("large_table")
    kind = "tall" if marker is None else marker.args[0]
    cache_dir = tmp_path / "cache"
    cache_dir.mkdir()
    if kind in large_parquet_files:
        reader = LargeTableReader(
            [large_parquet_files[kind]],
            cache_dir=cache_dir,
            compile_expression=demo_compile_expression,
        )
    else:
        frames = {
            "no_rows": no_rows_frame,
            "no_columns": no_columns_frame,
            "very_wide": very_wide_frame,
            "ten_columns": ten_columns_frame,
        }
        reader = LargeTableReader(
            frames[kind](),
            cache_dir=cache_dir,
            cache_key=kind,
            compile_expression=demo_compile_expression,
            copy_mode="never" if kind == "very_wide" else "background",
        )
    yield reader
    reader.close()


@pytest.fixture
def large_server_url(large_reader: LargeTableReader) -> Iterator[str]:
    """Serve the large demo app over the test's table.

    Parameters
    ----------
    large_reader : LargeTableReader
        Reader of the served table.

    Yields
    ------
    str
        Base URL of the running server, whose page ``/`` mounts the table;
        the server stops on exit.
    """
    with _serve(create_large_app(large_reader)) as url:
        yield url


@pytest.fixture
def held_routes(page: Page) -> Iterator[list[Route]]:
    """Collect the routes a test holds, and pass on those left unhandled.

    Playwright keeps handling a held route until it is continued, fulfilled,
    aborted or passed on. A handling left pending is finished when the garbage
    collector closes it, possibly in a server thread, whose event loop then
    sends a message to the Playwright driver. That message races the Playwright
    event loop for the reply, so a reply can be lost and the session can hang.
    Each collected route is therefore passed on with ``fallback``, which does
    not fail even when the page has already aborted the request; a route the
    test has already handled is skipped.

    Parameters
    ----------
    page : Page
        Browser page of the test.

    Yields
    ------
    list[Route]
        Initially empty; the test appends the routes it holds.
    """
    routes: list[Route] = []
    yield routes
    for route in routes:
        # Raised only for a route that is already handled.
        with suppress(Error):
            route.fallback()


@pytest.fixture
def expected_console_errors() -> list[str]:
    """Return texts of console errors that a test expects to be logged.

    A test that makes a request fail on purpose appends a text contained in
    the error that the browser logs for it.

    Returns
    -------
    list[str]
        Initially empty.
    """
    return []


@pytest.fixture(autouse=True)
def no_console_errors(page: Page, expected_console_errors: list[str]) -> Iterator[None]:
    """Fail the test when the page logs an unexpected console error or throws.

    Console errors containing a text of ``expected_console_errors`` are
    allowed.

    Parameters
    ----------
    page : Page
        Browser page of the test.
    expected_console_errors : list[str]
        Texts of the allowed console errors.

    Yields
    ------
    None
        Control to the test; the collected errors are checked afterwards.
    """
    errors: list[str] = []

    def on_console(message: ConsoleMessage) -> None:
        """Record console messages of type ``error``."""
        if message.type == "error" and not any(
            text in message.text for text in expected_console_errors
        ):
            errors.append(f"console: {message.text} ({message.location['url']})")

    def on_page_error(error: Error) -> None:
        """Record uncaught exceptions."""
        errors.append(f"pageerror: {error.message}")

    page.on("console", on_console)
    page.on("pageerror", on_page_error)
    yield
    assert errors == []

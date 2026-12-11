"""Tests of the state of the copy of the table that a reader tells the application."""

from __future__ import annotations

import logging
import os
import threading
import time
from collections.abc import Callable
from pathlib import Path

import polars as pl
import pytest

from awesome_datatable_large import (
    CancelledResponse,
    ReadRequest,
    ReadResponse,
    View,
    ViewFilters,
    ViewSort,
)
from awesome_datatable_large.reader import COPY_SUFFIX, LargeTableReader

SORT = View(sort=ViewSort("a", descending=True))
FILTER = View(filters=ViewFilters(ranges={"a": ("3", None)}))
SORTED_ROWS = [4, 0, 2, 5, 3, 1]
LOGGER = "awesome_datatable_large"


@pytest.fixture
def cache_dir(tmp_path: Path) -> Path:
    """Return an existing, empty directory for the caches."""
    directory = tmp_path / "cache"
    directory.mkdir()
    return directory


@pytest.fixture
def files(tmp_path: Path) -> list[Path]:
    """Return two Parquet files of one column ``a``."""
    paths = [tmp_path / "data" / "part-0.parquet", tmp_path / "data" / "part-1.parquet"]
    paths[0].parent.mkdir()
    pl.DataFrame({"a": [5, 1, 4]}).write_parquet(paths[0])
    pl.DataFrame({"a": [2, 6, 3]}).write_parquet(paths[1])
    return paths


def _read(reader: LargeTableReader, view: View, seq: int = 1) -> ReadResponse:
    """Read every row of a view."""
    response = reader.read(
        ReadRequest(seq=seq, rows=(0, 100), columns=(0, 1), view=view)
    )
    assert isinstance(response, ReadResponse)
    return response


def _wait_until(condition: Callable[[], bool], seconds: float = 10.0) -> None:
    """Wait until a condition holds, failing after some seconds."""
    deadline = time.perf_counter() + seconds
    while not condition():
        assert time.perf_counter() < deadline
        time.sleep(0.02)


def _slow_frame(seconds: float) -> pl.LazyFrame:
    """Return a lazy frame whose only column takes ``seconds`` to compute."""

    def sleep(column: pl.Series) -> pl.Series:
        time.sleep(seconds)
        return column

    return pl.LazyFrame({"a": list(range(10))}).select(
        pl.col("a").map_batches(sleep, return_dtype=pl.Int64)
    )


def _warnings(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    """Return the records of the component's logger at ``WARNING``."""
    return [
        record
        for record in caplog.records
        if record.name == LOGGER and record.levelno == logging.WARNING
    ]


class _HeldReader(LargeTableReader):
    """A reader whose background copy, once being made, waits until ``gate`` is set."""

    def __init__(
        self, source: list[Path], *, cache_dir: Path, gate: threading.Event
    ) -> None:
        self.gate = gate
        self.held = threading.Event()
        super().__init__(source, cache_dir=cache_dir)

    def _background_copy_query(self, temporary: Path) -> pl.LazyFrame:
        self.held.set()
        assert self.gate.wait(10.0)
        return super()._background_copy_query(temporary)


class _FailingReader(LargeTableReader):
    """A reader whose background copy cannot be made."""

    def _background_copy_query(self, temporary: Path) -> pl.LazyFrame:
        raise RuntimeError(f"cannot write {temporary.name}")


def test_on_sort_has_no_copy_until_the_first_sorted_read(
    files: list[Path], cache_dir: Path
) -> None:
    """With ``copy_mode="on_sort"`` nothing makes the copy before a sorted read; then it is ready."""
    reader = LargeTableReader(files, cache_dir=cache_dir, copy_mode="on_sort")

    assert reader.copy_state() == "none"
    assert _read(reader, View()).copy_state == "none"
    assert _read(reader, FILTER, seq=2).copy_state == "none"

    response = _read(reader, SORT, seq=3)
    assert (response.row_numbers, response.copy_state) == (SORTED_ROWS, "ready")
    assert reader.copy_state() == "ready"


def test_never_has_no_copy_even_when_one_exists(
    files: list[Path], cache_dir: Path
) -> None:
    """With ``copy_mode="never"`` the state is ``none``: the reader never reads a copy."""
    _read(LargeTableReader(files, cache_dir=cache_dir, copy_mode="on_sort"), SORT)
    reader = LargeTableReader(files, cache_dir=cache_dir, copy_mode="never")

    assert reader.copy_path().exists()
    assert reader.copy_state() == "none"
    assert _read(reader, SORT).copy_state == "none"


def test_building_while_the_background_copy_is_made(
    files: list[Path], cache_dir: Path
) -> None:
    """The copy being made in the background is ``building``, then ``ready``."""
    gate = threading.Event()
    reader = _HeldReader(files, cache_dir=cache_dir, gate=gate)
    try:
        assert reader.held.wait(10.0)
        assert reader.copy_state() == "building"
        response = _read(reader, SORT)
        assert (response.row_numbers, response.copy_state) == (SORTED_ROWS, "building")
    finally:
        gate.set()

    _wait_until(lambda: reader.copy_state() == "ready")
    assert _read(reader, SORT, seq=2).copy_state == "ready"
    reader.close()
    assert reader.copy_state() == "ready"


def test_waiting_while_the_copy_of_another_reader_is_made(
    files: list[Path], tmp_path: Path
) -> None:
    """A background copy waits for its turn behind another reader's: ``waiting``, then ``ready``."""
    directories = [tmp_path / "first", tmp_path / "second"]
    for directory in directories:
        directory.mkdir()
    gate = threading.Event()
    first = _HeldReader(files, cache_dir=directories[0], gate=gate)
    try:
        assert first.held.wait(10.0)
        second = LargeTableReader(files, cache_dir=directories[1])
        assert second.copy_state() == "waiting"
        response = _read(second, SORT)
        assert (response.row_numbers, response.copy_state) == (SORTED_ROWS, "waiting")
    finally:
        gate.set()

    _wait_until(lambda: second.copy_state() == "ready")
    assert _read(second, SORT, seq=2).copy_state == "ready"
    first.close()
    second.close()


def test_failed_when_the_background_copy_cannot_be_made(
    files: list[Path], cache_dir: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A failed background copy is ``failed`` and a warning names it; reads use the table."""
    caplog.set_level(logging.WARNING, logger=LOGGER)
    reader = _FailingReader(files, cache_dir=cache_dir)

    _wait_until(lambda: reader.copy_state() == "failed")
    response = _read(reader, SORT)
    assert (response.row_numbers, response.copy_state) == (SORTED_ROWS, "failed")
    reader.close()

    assert reader.copy_state() == "failed"
    assert list(cache_dir.glob(f"*{COPY_SUFFIX}")) == []
    assert not list(cache_dir.glob("*.tmp"))
    (warning,) = _warnings(caplog)
    assert str(reader.copy_path()) in warning.getMessage()
    assert "cannot write" in warning.getMessage()
    assert warning.exc_info is not None


def test_failed_when_a_sorted_read_cannot_make_the_copy(
    files: list[Path],
    cache_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """With ``copy_mode="on_sort"`` a failed copy is ``failed``, warned of once, and not made again."""
    caplog.set_level(logging.WARNING, logger=LOGGER)
    replace = os.replace

    def refuse_copies(
        source: str | os.PathLike[str], target: str | os.PathLike[str]
    ) -> None:
        if str(target).endswith(COPY_SUFFIX):
            raise PermissionError(f"cannot rename {source} to {target}")
        replace(source, target)

    monkeypatch.setattr(os, "replace", refuse_copies)
    reader = LargeTableReader(files, cache_dir=cache_dir, copy_mode="on_sort")

    first = _read(reader, SORT)
    second = _read(reader, SORT, seq=2)

    assert (first.row_numbers, first.copy_state) == (SORTED_ROWS, "failed")
    assert second.copy_state == "failed"
    assert reader.copy_state() == "failed"
    (warning,) = _warnings(caplog)
    assert str(reader.copy_path()) in warning.getMessage()
    assert "cannot rename" in warning.getMessage()


def test_building_while_a_sorted_read_makes_the_copy_and_none_once_cancelled(
    cache_dir: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A sorted read making the copy is ``building``; cancelling it is no failure."""
    caplog.set_level(logging.WARNING, logger=LOGGER)
    reader = LargeTableReader(
        _slow_frame(1.5), cache_dir=cache_dir, cache_key="slow", copy_mode="on_sort"
    )
    result: list[object] = []
    thread = threading.Thread(
        target=lambda: result.append(
            reader.read(ReadRequest(seq=5, rows=(0, 10), columns=(0, 1), view=SORT))
        )
    )
    thread.start()

    _wait_until(lambda: reader.copy_state() == "building")
    assert reader.cancel(5) is True
    thread.join(timeout=5.0)

    assert result == [CancelledResponse(seq=5)]
    assert reader.copy_state() == "none"
    assert _warnings(caplog) == []


def test_a_copy_removed_from_outside_is_none_until_a_sorted_read_makes_it(
    files: list[Path], cache_dir: Path
) -> None:
    """A removed copy is ``none``; a filter alone leaves it so, a sorted read makes it again."""
    reader = LargeTableReader(files, cache_dir=cache_dir, copy_mode="on_sort")
    _read(reader, SORT)

    reader.copy_path().unlink()

    assert reader.copy_state() == "none"
    assert _read(reader, FILTER, seq=2).copy_state == "none"
    assert _read(reader, SORT, seq=3).copy_state == "ready"


def test_close_while_the_background_copy_is_made_leaves_none(cache_dir: Path) -> None:
    """A background copy stopped by ``close`` is ``none``, and no later read starts it."""
    reader = LargeTableReader(_slow_frame(1.0), cache_dir=cache_dir, cache_key="slow")
    _wait_until(lambda: reader.copy_state() == "building")

    reader.close()

    assert reader.copy_state() == "none"
    assert _read(reader, SORT).copy_state == "none"

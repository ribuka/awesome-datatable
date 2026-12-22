"""Tests of the cache of the row numbers of a sorted or filtered view."""

from __future__ import annotations

import os
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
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
from awesome_datatable_large.reader import LargeTableReader

SORT = View(sort=ViewSort("a", descending=True))
FILTER = View(filters=ViewFilters(ranges={"a": ("3", None)}))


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
    response = reader.read(ReadRequest(seq=seq, rows=(0, 100), columns=(0, 1), view=view))
    assert isinstance(response, ReadResponse)
    return response


def _caches(cache_dir: Path) -> list[Path]:
    """Return every file in the cache directory, sorted."""
    return sorted(cache_dir.iterdir())


def test_the_cache_is_one_parquet_of_row_numbers_under_cache_dir(
    files: list[Path], cache_dir: Path, tmp_path: Path
) -> None:
    """Only ``<sha256>.parquet`` appears, under cache_dir."""
    reader = LargeTableReader(files, cache_dir=cache_dir)
    before = sorted(path for path in tmp_path.rglob("*") if path.is_file())

    response = _read(reader, SORT)

    assert response.row_numbers == [4, 0, 2, 5, 3, 1]
    after = sorted(path for path in tmp_path.rglob("*") if path.is_file())
    (cache,) = set(after) - set(before)
    assert cache.parent == cache_dir
    assert cache == reader.cache_path(SORT)
    assert len(cache.stem) == 64
    assert int(cache.stem, 16) >= 0
    assert cache.suffix == ".parquet"
    written = pl.read_parquet(cache)
    assert written.width == 1
    assert written.dtypes == [pl.UInt32]
    assert written.to_series().to_list() == [4, 0, 2, 5, 3, 1]


def test_a_filter_caches_the_rows_it_keeps_in_order(files: list[Path], cache_dir: Path) -> None:
    """A filter's cache holds the row numbers it keeps, ascending."""
    reader = LargeTableReader(files, cache_dir=cache_dir)

    assert _read(reader, FILTER).row_numbers == [0, 2, 4, 5]
    assert pl.read_parquet(reader.cache_path(FILTER)).to_series().to_list() == [0, 2, 4, 5]


def test_the_same_view_uses_its_cache_without_writing_it_again(
    files: list[Path], cache_dir: Path
) -> None:
    """A second read of the same view, even by another reader, keeps the file as it is."""
    _read(LargeTableReader(files, cache_dir=cache_dir), SORT)
    (cache,) = _caches(cache_dir)
    written = cache.stat().st_mtime_ns
    time.sleep(0.05)

    _read(LargeTableReader(files, cache_dir=cache_dir), SORT, seq=2)
    _read(LargeTableReader(files, cache_dir=cache_dir), SORT, seq=3)

    assert _caches(cache_dir) == [cache]
    assert cache.stat().st_mtime_ns == written


def test_another_view_has_another_cache(files: list[Path], cache_dir: Path) -> None:
    """Each sort and filter has its own file; blank filter entries do not count."""
    reader = LargeTableReader(files, cache_dir=cache_dir)

    _read(reader, SORT)
    _read(reader, View(sort=ViewSort("a")))
    _read(reader, FILTER)
    _read(
        reader,
        View(filters=ViewFilters(ranges={"a": (" 3 ", None)}, nulls={"a": ""}, text={})),
    )

    assert len(_caches(cache_dir)) == 3


def test_reads_write_only_the_caches_of_their_views(files: list[Path], cache_dir: Path) -> None:
    """A sort, a filter, and both leave the cache of each view in cache_dir, nothing else."""
    reader = LargeTableReader(files, cache_dir=cache_dir)
    both = View(sort=SORT.sort, filters=FILTER.filters)

    assert _read(reader, SORT).cells == [["6", "5", "4", "3", "2", "1"]]
    assert _read(reader, FILTER, seq=2).cells == [["5", "4", "6", "3"]]
    assert _read(reader, both, seq=3).cells == [["6", "5", "4", "3"]]

    assert _caches(cache_dir) == sorted(reader.cache_path(view) for view in (SORT, FILTER, both))


def test_a_change_of_a_file_makes_another_cache(files: list[Path], cache_dir: Path) -> None:
    """A new modification time, or a new size, of a file of the table is another key."""
    reader = LargeTableReader(files, cache_dir=cache_dir)
    first = reader.cache_path(SORT)
    _read(reader, SORT)

    stat = files[1].stat()
    os.utime(files[1], ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))
    touched = reader.cache_path(SORT)
    pl.DataFrame({"a": [2, 6, 3, 0]}).write_parquet(files[1])
    os.utime(files[1], ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))
    resized = reader.cache_path(SORT)

    assert len({first, touched, resized}) == 3
    new = LargeTableReader(files, cache_dir=cache_dir)
    assert _read(new, SORT).row_numbers == [4, 0, 2, 5, 3, 1, 6]
    assert sorted(_caches(cache_dir)) == sorted([first, resized])


def test_a_lazy_frame_has_its_cache_by_its_key(cache_dir: Path) -> None:
    """The key of a lazy frame names its caches: another key is another file."""
    lazy = pl.LazyFrame({"a": [5, 1, 4, 2, 6, 3]})
    first = LargeTableReader(lazy, cache_dir=cache_dir, cache_key="one")
    second = LargeTableReader(lazy, cache_dir=cache_dir, cache_key="two")

    assert _read(first, SORT).row_numbers == [4, 0, 2, 5, 3, 1]
    assert _read(second, SORT).row_numbers == [4, 0, 2, 5, 3, 1]

    assert first.cache_path(SORT) != second.cache_path(SORT)
    assert sorted(_caches(cache_dir)) == sorted([first.cache_path(SORT), second.cache_path(SORT)])


def test_the_row_number_column_avoids_the_names_of_the_columns(cache_dir: Path) -> None:
    """Columns named like the row numbers are sorted and read as any other."""
    lazy = pl.LazyFrame({"__row__": [3, 1, 2], "___row__": ["c", "a", "b"]})
    reader = LargeTableReader(lazy, cache_dir=cache_dir, cache_key="rows")
    view = View(
        sort=ViewSort("__row__"), filters=ViewFilters(text={"___row__": "a"})
    )

    response = reader.read(ReadRequest(seq=1, rows=(0, 3), columns=(0, 2), view=view))

    assert isinstance(response, ReadResponse)
    assert response.row_numbers == [1]
    assert response.cells == [["1"], ["a"]]
    assert _read(reader, View(sort=ViewSort("___row__"))).row_numbers == [1, 2, 0]


def _slow_frame(seconds: float) -> pl.LazyFrame:
    """Return a lazy frame whose only column takes ``seconds`` to compute."""

    def sleep(column: pl.Series) -> pl.Series:
        time.sleep(seconds)
        return column

    return pl.LazyFrame({"a": list(range(10))}).select(
        pl.col("a").map_batches(sleep, return_dtype=pl.Int64)
    )


def _start(
    reader: LargeTableReader, seq: int, view: View
) -> tuple[threading.Thread, Callable[[], tuple[object, float]]]:
    """Start a read of a view in a thread; return it and its result and end time."""
    result: list[tuple[object, float]] = []

    def run() -> None:
        response = reader.read(ReadRequest(seq=seq, rows=(0, 10), columns=(0, 1), view=view))
        result.append((response, time.perf_counter()))

    thread = threading.Thread(target=run)
    thread.start()
    return thread, lambda: result[0]


def _wait_until(condition: Callable[[], bool], seconds: float = 10.0) -> None:
    """Wait until a condition holds, failing after some seconds."""
    deadline = time.perf_counter() + seconds
    while not condition():
        assert time.perf_counter() < deadline
        time.sleep(0.02)


def test_cancel_returns_at_once_and_leaves_no_temporary_file(cache_dir: Path) -> None:
    """A cache of 2 seconds cancelled after 0.3 seconds returns at once, then leaves nothing."""
    reader = LargeTableReader(_slow_frame(2.0), cache_dir=cache_dir, cache_key="slow")
    thread, result = _start(reader, seq=7, view=SORT)
    time.sleep(0.3)

    cancelled_at = time.perf_counter()
    assert reader.cancel(7) is True
    thread.join(timeout=1.0)

    assert not thread.is_alive()
    response, ended_at = result()
    assert response == CancelledResponse(seq=7)
    assert ended_at - cancelled_at < 1.0
    _wait_until(lambda: _caches(cache_dir) == [])
    time.sleep(2.0)
    assert _caches(cache_dir) == []


def test_two_requests_for_one_view_make_its_cache_once(cache_dir: Path) -> None:
    """Of two reads of the same view at the same time, one makes the cache."""
    calls: list[int] = []

    def counted(column: pl.Series) -> pl.Series:
        calls.append(len(column))
        time.sleep(0.5)
        return column

    lazy = pl.LazyFrame({"a": [5, 1, 4, 2, 6, 3]}).select(
        pl.col("a").map_batches(counted, return_dtype=pl.Int64)
    )
    reader = LargeTableReader(lazy, cache_dir=cache_dir, cache_key="once")
    calls.clear()

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda seq: _read(reader, SORT, seq=seq), [1, 2]))

    assert [response.row_numbers for response in responses] == [[4, 0, 2, 5, 3, 1]] * 2
    assert [path.suffix for path in _caches(cache_dir)] == [".parquet"]
    # The cache was made once, and each of the two reads took its cells from
    # the table.
    assert len(calls) == 3, calls


def test_a_request_waiting_for_another_can_be_cancelled(cache_dir: Path) -> None:
    """A read that waits for the cache another read makes stops waiting when cancelled."""
    reader = LargeTableReader(_slow_frame(1.5), cache_dir=cache_dir, cache_key="wait")
    maker, made = _start(reader, seq=1, view=SORT)
    time.sleep(0.3)
    waiter, waited = _start(reader, seq=2, view=SORT)
    time.sleep(0.2)

    cancelled_at = time.perf_counter()
    assert reader.cancel(2) is True
    waiter.join(timeout=1.0)
    maker.join(timeout=10.0)

    assert not waiter.is_alive()
    assert waited()[0] == CancelledResponse(seq=2)
    assert waited()[1] - cancelled_at < 1.0
    response = made()[0]
    assert isinstance(response, ReadResponse)
    assert response.row_numbers == list(range(9, -1, -1))


def test_a_failed_rename_leaves_no_temporary_file(
    files: list[Path], cache_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When the written cache cannot be renamed, the error is raised and its file removed."""
    reader = LargeTableReader(files, cache_dir=cache_dir)

    def refuse(source: str | os.PathLike[str], target: str | os.PathLike[str]) -> None:
        raise PermissionError(f"cannot rename {source} to {target}")

    monkeypatch.setattr(os, "replace", refuse)

    with pytest.raises(PermissionError):
        _read(reader, SORT)

    assert _caches(cache_dir) == []
    monkeypatch.undo()
    assert _read(reader, SORT).row_numbers == [4, 0, 2, 5, 3, 1]


def test_a_failed_making_leaves_no_temporary_file(cache_dir: Path) -> None:
    """When polars fails while writing the cache, the error is raised and its file removed."""
    broken = threading.Event()

    def fail(column: pl.Series) -> pl.Series:
        if broken.is_set():
            raise ValueError("broken column")
        return column

    lazy = pl.LazyFrame({"a": [5, 1, 4]}).select(
        pl.col("a").map_batches(fail, return_dtype=pl.Int64)
    )
    reader = LargeTableReader(lazy, cache_dir=cache_dir, cache_key="broken")
    broken.set()

    with pytest.raises(Exception, match="broken column"):
        _read(reader, SORT)

    assert _caches(cache_dir) == []

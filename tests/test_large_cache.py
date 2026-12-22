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
from polars.lazyframe.in_process import InProcessQuery

from awesome_datatable import TableState
from awesome_datatable_large import (
    CancelledResponse,
    ReadRequest,
    ReadResponse,
    View,
    ViewFilters,
    ViewSort,
)
from awesome_datatable_large import reader as reader_module
from awesome_datatable_large.reader import (
    COPY_SUFFIX,
    COPY_WAIT_THREADS,
    LargeTableReader,
)

SORT = View(sort=ViewSort("a", descending=True))
FILTER = View(filters=ViewFilters(ranges={"a": ("3", None)}))
# Tests of the copy made in the background in batches, with waits for the
# reads: with fewer polars threads it is written without them.
takes_batches = pytest.mark.skipif(
    pl.thread_pool_size() < COPY_WAIT_THREADS,
    reason="the background copy takes no batches with this few polars threads",
)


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
    """Return the files in the cache directory but the copies of the table, sorted."""
    return sorted(path for path in cache_dir.iterdir() if not path.name.endswith(COPY_SUFFIX))


def _copies(cache_dir: Path) -> list[Path]:
    """Return the copies of tables in the cache directory, sorted."""
    return sorted(cache_dir.glob(f"*{COPY_SUFFIX}"))


def test_the_cache_is_one_parquet_of_row_numbers_under_cache_dir(
    files: list[Path], cache_dir: Path, tmp_path: Path
) -> None:
    """Only ``<sha256>.parquet`` (and the copy of the table) appear, under cache_dir."""
    reader = LargeTableReader(files, cache_dir=cache_dir, copy_mode="on_sort")
    before = sorted(path for path in tmp_path.rglob("*") if path.is_file())

    response = _read(reader, SORT)

    assert response.row_numbers == [4, 0, 2, 5, 3, 1]
    after = sorted(path for path in tmp_path.rglob("*") if path.is_file())
    assert set(after) - set(before) == {reader.cache_path(SORT), reader.copy_path()}
    (cache,) = set(after) - set(before) - {reader.copy_path()}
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
    reader = LargeTableReader(files, cache_dir=cache_dir, copy_mode="on_sort")

    assert _read(reader, FILTER).row_numbers == [0, 2, 4, 5]
    assert pl.read_parquet(reader.cache_path(FILTER)).to_series().to_list() == [0, 2, 4, 5]


def test_the_same_view_uses_its_cache_without_writing_it_again(
    files: list[Path], cache_dir: Path
) -> None:
    """A second read of the same view, even by another reader, keeps the file as it is."""
    _read(LargeTableReader(files, cache_dir=cache_dir, copy_mode="on_sort"), SORT)
    (cache,) = _caches(cache_dir)
    written = cache.stat().st_mtime_ns
    time.sleep(0.05)

    _read(LargeTableReader(files, cache_dir=cache_dir, copy_mode="on_sort"), SORT, seq=2)
    _read(LargeTableReader(files, cache_dir=cache_dir, copy_mode="on_sort"), SORT, seq=3)

    assert _caches(cache_dir) == [cache]
    assert cache.stat().st_mtime_ns == written


def test_another_view_has_another_cache(files: list[Path], cache_dir: Path) -> None:
    """Each sort and filter has its own file; blank filter entries do not count."""
    reader = LargeTableReader(files, cache_dir=cache_dir, copy_mode="on_sort")

    _read(reader, SORT)
    _read(reader, View(sort=ViewSort("a")))
    _read(reader, FILTER)
    _read(
        reader,
        View(filters=ViewFilters(ranges={"a": (" 3 ", None)}, nulls={"a": ""}, text={})),
    )

    assert len(_caches(cache_dir)) == 3


def test_a_change_of_a_file_makes_another_cache(files: list[Path], cache_dir: Path) -> None:
    """A new modification time, or a new size, of a file of the table is another key."""
    reader = LargeTableReader(files, cache_dir=cache_dir, copy_mode="on_sort")
    first = reader.cache_path(SORT)
    _read(reader, SORT)

    stat = files[1].stat()
    os.utime(files[1], ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))
    touched = reader.cache_path(SORT)
    pl.DataFrame({"a": [2, 6, 3, 0]}).write_parquet(files[1])
    os.utime(files[1], ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))
    resized = reader.cache_path(SORT)

    assert len({first, touched, resized}) == 3
    new = LargeTableReader(files, cache_dir=cache_dir, copy_mode="on_sort")
    assert _read(new, SORT).row_numbers == [4, 0, 2, 5, 3, 1, 6]
    assert sorted(_caches(cache_dir)) == sorted([first, resized])


def test_a_lazy_frame_has_its_cache_by_its_key(cache_dir: Path) -> None:
    """The key of a lazy frame names its caches: another key is another file."""
    lazy = pl.LazyFrame({"a": [5, 1, 4, 2, 6, 3]})
    first = LargeTableReader(lazy, cache_dir=cache_dir, cache_key="one", copy_mode="on_sort")
    second = LargeTableReader(lazy, cache_dir=cache_dir, cache_key="two", copy_mode="on_sort")

    assert _read(first, SORT).row_numbers == [4, 0, 2, 5, 3, 1]
    assert _read(second, SORT).row_numbers == [4, 0, 2, 5, 3, 1]

    assert first.cache_path(SORT) != second.cache_path(SORT)
    assert sorted(_caches(cache_dir)) == sorted([first.cache_path(SORT), second.cache_path(SORT)])


def test_the_row_number_column_avoids_the_names_of_the_columns(cache_dir: Path) -> None:
    """Columns named like the row numbers are sorted and read as any other."""
    lazy = pl.LazyFrame({"__row__": [3, 1, 2], "___row__": ["c", "a", "b"]})
    reader = LargeTableReader(lazy, cache_dir=cache_dir, cache_key="rows", copy_mode="on_sort")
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
    reader = LargeTableReader(
        _slow_frame(2.0), cache_dir=cache_dir, cache_key="slow", copy_mode="on_sort"
    )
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
    reader = LargeTableReader(lazy, cache_dir=cache_dir, cache_key="once", copy_mode="on_sort")
    calls.clear()

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda seq: _read(reader, SORT, seq=seq), [1, 2]))

    assert [response.row_numbers for response in responses] == [[4, 0, 2, 5, 3, 1]] * 2
    assert [path.suffix for path in _caches(cache_dir)] == [".parquet"]
    assert len(_copies(cache_dir)) == 1
    # The cache and the copy were made once each; the reads read the copy.
    assert len(calls) == 2, calls


def test_a_request_waiting_for_another_can_be_cancelled(cache_dir: Path) -> None:
    """A read that waits for the cache another read makes stops waiting when cancelled."""
    reader = LargeTableReader(
        _slow_frame(1.5), cache_dir=cache_dir, cache_key="wait", copy_mode="on_sort"
    )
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
    reader = LargeTableReader(files, cache_dir=cache_dir, copy_mode="on_sort")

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
    reader = LargeTableReader(lazy, cache_dir=cache_dir, cache_key="broken", copy_mode="on_sort")
    broken.set()

    with pytest.raises(Exception, match="broken column"):
        _read(reader, SORT)

    assert _caches(cache_dir) == []


def test_the_copy_is_made_once_under_cache_dir_from_a_temporary_file(
    files: list[Path], cache_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A sorted read writes ``<hash>.<hash>.copy.parquet`` from a ``.tmp`` beside it, once."""
    renames: list[tuple[Path, Path]] = []
    replace = os.replace

    def spy(source: str | os.PathLike[str], target: str | os.PathLike[str]) -> None:
        renames.append((Path(source), Path(target)))
        replace(source, target)

    monkeypatch.setattr(os, "replace", spy)
    reader = LargeTableReader(files, cache_dir=cache_dir, copy_mode="on_sort")

    assert _read(reader, SORT).row_numbers == [4, 0, 2, 5, 3, 1]

    copy = reader.copy_path()
    assert _copies(cache_dir) == [copy]
    source, version, *rest = copy.name.split(".")
    assert (len(source), len(version), rest) == (64, 64, ["copy", "parquet"])
    (temporary,) = [old for old, new in renames if new == copy]
    assert temporary.parent == cache_dir
    assert temporary.name.startswith(copy.name.removesuffix(".parquet"))
    assert temporary.suffix == ".tmp"
    assert not list(cache_dir.glob("*.tmp"))
    assert pl.read_parquet(copy).equals(pl.read_parquet(files))
    written = copy.stat().st_mtime_ns
    time.sleep(0.05)

    _read(LargeTableReader(files, cache_dir=cache_dir, copy_mode="on_sort"), SORT, seq=2)
    _read(LargeTableReader(files, cache_dir=cache_dir), SORT, seq=3)

    assert _copies(cache_dir) == [copy]
    assert copy.stat().st_mtime_ns == written


def test_a_filter_without_a_sort_makes_no_copy(files: list[Path], cache_dir: Path) -> None:
    """Without the copy, a filter alone reads the table itself and does not make the copy."""
    reader = LargeTableReader(files, cache_dir=cache_dir, copy_mode="on_sort")

    response = _read(reader, FILTER)

    assert (response.row_numbers, response.cells) == ([0, 2, 4, 5], [["5", "4", "6", "3"]])
    assert _copies(cache_dir) == []


def test_a_filter_without_a_sort_does_not_start_the_copy(
    files: list[Path], cache_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With ``copy_mode="background"``, a filter alone does not start the copy; a sort does."""
    started: list[Path] = []
    monkeypatch.setattr(
        LargeTableReader, "_start_copy", lambda self: started.append(self.copy_path())
    )
    reader = LargeTableReader(files, cache_dir=cache_dir)
    assert len(started) == 1

    assert _read(reader, FILTER).row_numbers == [0, 2, 4, 5]
    assert len(started) == 1

    _read(reader, SORT, seq=2)
    assert len(started) == 2
    assert _copies(cache_dir) == []


def test_a_filter_without_a_sort_reads_the_copy_once_it_exists(
    files: list[Path], cache_dir: Path
) -> None:
    """A filter alone takes the cells from the copy that exists, and does not write it again.

    The copy here holds other values than the table, to tell where the cells come from.
    """
    reader = LargeTableReader(files, cache_dir=cache_dir, copy_mode="on_sort")
    copy = reader.copy_path()
    pl.DataFrame({"a": [50, 10, 40, 20, 60, 30]}).write_parquet(copy)
    written = copy.stat().st_mtime_ns

    response = _read(reader, FILTER)

    assert (response.row_numbers, response.cells) == ([0, 2, 4, 5], [["50", "40", "60", "30"]])
    assert _copies(cache_dir) == [copy]
    assert copy.stat().st_mtime_ns == written


def test_copy_mode_never_makes_no_copy(files: list[Path], cache_dir: Path) -> None:
    """With ``copy_mode="never"``, no read writes the copy or its temporary file.

    The reads start 50ms after the reader is made, when a copy made in the
    background would have been written (Issue #90).
    """
    reader = LargeTableReader(files, cache_dir=cache_dir, copy_mode="never")
    time.sleep(0.05)

    for seq in range(1, 6):
        assert _read(reader, SORT, seq=2 * seq).cells == [["6", "5", "4", "3", "2", "1"]]
        assert _read(reader, FILTER, seq=2 * seq + 1).row_numbers == [0, 2, 4, 5]
    reader.close()

    assert _copies(cache_dir) == []
    assert not list(cache_dir.glob(f"*{COPY_SUFFIX.removesuffix('.parquet')}*"))


def test_copy_mode_never_reads_the_table_even_with_a_copy(
    files: list[Path], cache_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With ``copy_mode="never"``, sorted and filtered reads skip a copy of the same version.

    The copy here holds other values than the table, to tell where the cells
    come from; a copy of an older version is not removed either.
    """
    reader = LargeTableReader(files, cache_dir=cache_dir, copy_mode="never")
    copy = reader.copy_path()
    pl.DataFrame({"a": [50, 10, 40, 20, 60, 30]}).write_parquet(copy)
    older = copy.with_name(f"{copy.name.split('.')[0]}.{'0' * 64}{COPY_SUFFIX}")
    pl.DataFrame({"a": [0]}).write_parquet(older)
    scanned: list[Path] = []
    scan = pl.scan_parquet

    def spy(source: Path, **kwargs: object) -> pl.LazyFrame:
        if str(source).endswith(COPY_SUFFIX):
            scanned.append(Path(source))
        return scan(source, **kwargs)

    monkeypatch.setattr(pl, "scan_parquet", spy)

    assert _read(reader, FILTER).cells == [["5", "4", "6", "3"]]
    assert _read(reader, SORT, seq=2).cells == [["6", "5", "4", "3", "2", "1"]]
    assert scanned == []
    assert _copies(cache_dir) == sorted([copy, older])


def test_an_unknown_copy_mode_is_rejected(files: list[Path], cache_dir: Path) -> None:
    """A ``copy_mode`` other than those of ``COPY_MODES`` raises ``ValueError``."""
    with pytest.raises(ValueError, match="copy_mode must be one of"):
        LargeTableReader(files, cache_dir=cache_dir, copy_mode="always")


def test_the_scan_of_the_copy_is_made_once_per_version_of_its_file(
    files: list[Path], cache_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reads keep the scan of the copy, and scan it again once its file is written again."""
    scanned: list[Path] = []
    scan = pl.scan_parquet

    def spy(source: Path, **kwargs: object) -> pl.LazyFrame:
        if str(source).endswith(COPY_SUFFIX):
            scanned.append(Path(source))
        return scan(source, **kwargs)

    reader = LargeTableReader(files, cache_dir=cache_dir, copy_mode="on_sort")
    copy = reader.copy_path()
    pl.DataFrame({"a": [50, 10, 40, 20, 60, 30]}).write_parquet(copy)
    monkeypatch.setattr(pl, "scan_parquet", spy)

    assert _read(reader, FILTER).cells == [["50", "40", "60", "30"]]
    assert _read(reader, SORT, seq=2).cells == [["60", "50", "40", "30", "20", "10"]]
    assert scanned == [copy]

    stat = copy.stat()
    pl.DataFrame({"a": [500, 100, 400, 200, 600, 300]}).write_parquet(copy)
    os.utime(copy, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))

    assert _read(reader, FILTER, seq=3).cells == [["500", "400", "600", "300"]]
    assert scanned == [copy, copy]


def test_a_copy_that_cannot_be_made_leaves_the_read_to_the_table(
    files: list[Path], cache_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When the copy cannot be renamed, the read uses the table and the copy is not tried again."""
    replace = os.replace
    refused: list[Path] = []

    def refuse_copies(source: str | os.PathLike[str], target: str | os.PathLike[str]) -> None:
        if str(target).endswith(COPY_SUFFIX):
            refused.append(Path(target))
            raise PermissionError(f"cannot rename {source} to {target}")
        replace(source, target)

    monkeypatch.setattr(os, "replace", refuse_copies)
    reader = LargeTableReader(files, cache_dir=cache_dir, copy_mode="on_sort")

    assert _read(reader, SORT).row_numbers == [4, 0, 2, 5, 3, 1]
    assert _read(reader, SORT, seq=2).cells == [["6", "5", "4", "3", "2", "1"]]

    assert len(refused) == 1
    assert _copies(cache_dir) == []
    assert not list(cache_dir.glob("*.tmp"))


def test_a_new_copy_removes_the_copies_of_older_versions_only(
    files: list[Path], cache_dir: Path, tmp_path: Path
) -> None:
    """A copy of the changed files removes the older copy of the same files, nothing else."""
    reader = LargeTableReader(files, cache_dir=cache_dir, copy_mode="on_sort")
    _read(reader, SORT)
    older = reader.copy_path()
    other_files = [tmp_path / "data" / "other.parquet"]
    pl.DataFrame({"a": [9, 8]}).write_parquet(other_files[0])
    other = LargeTableReader(other_files, cache_dir=cache_dir, copy_mode="on_sort")
    _read(other, SORT)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / older.name).write_bytes(older.read_bytes())
    caches = _caches(cache_dir)

    stat = files[1].stat()
    pl.DataFrame({"a": [2, 6, 3, 0]}).write_parquet(files[1])
    os.utime(files[1], ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))
    new = LargeTableReader(files, cache_dir=cache_dir, copy_mode="on_sort")
    assert _read(new, SORT).row_numbers == [4, 0, 2, 5, 3, 1, 6]

    newer = new.copy_path()
    assert newer != older
    assert newer.name.split(".")[0] == older.name.split(".")[0]
    assert _copies(cache_dir) == sorted([newer, other.copy_path()])
    assert set(caches) <= set(_caches(cache_dir))
    assert (outside / older.name).exists()


def test_the_copies_of_lazy_frames_with_other_keys_are_kept(cache_dir: Path) -> None:
    """Another key is other data, not a newer version: both copies stay."""
    lazy = pl.LazyFrame({"a": [5, 1, 4, 2, 6, 3]})
    first = LargeTableReader(lazy, cache_dir=cache_dir, cache_key="one", copy_mode="on_sort")
    second = LargeTableReader(lazy, cache_dir=cache_dir, cache_key="two", copy_mode="on_sort")

    _read(first, SORT)
    _read(second, SORT)

    assert _copies(cache_dir) == sorted([first.copy_path(), second.copy_path()])


def test_the_copy_is_made_in_the_background_by_default(
    files: list[Path], cache_dir: Path
) -> None:
    """A reader starts the copy when it is made; sorted reads read the same rows before and after."""
    reader = LargeTableReader(files, cache_dir=cache_dir)
    before = _read(reader, SORT)

    _wait_until(lambda: reader.copy_path().exists())
    reader.close()

    after = _read(reader, SORT, seq=2)
    assert (after.row_numbers, after.cells) == (before.row_numbers, before.cells)
    assert _copies(cache_dir) == [reader.copy_path()]
    assert not list(cache_dir.glob("*.tmp"))


def test_close_stops_the_background_copy_and_leaves_no_temporary_file(cache_dir: Path) -> None:
    """``close`` returns once polars stops the copy, leaving no file; reads then use the table."""
    reader = LargeTableReader(_slow_frame(1.0), cache_dir=cache_dir, cache_key="slow")
    time.sleep(0.3)

    started = time.perf_counter()
    reader.close()

    assert time.perf_counter() - started < 5.0
    assert list(cache_dir.iterdir()) == []
    assert _read(reader, SORT).row_numbers == list(range(9, -1, -1))
    assert _copies(cache_dir) == []
    reader.close()


def test_cancel_of_a_read_does_not_stop_the_background_copy(cache_dir: Path) -> None:
    """The copy made in the background is no read's: cancelling a read leaves it going."""
    reader = LargeTableReader(_slow_frame(0.5), cache_dir=cache_dir, cache_key="slow")
    thread, result = _start(reader, seq=4, view=SORT)
    time.sleep(0.1)

    assert reader.cancel(4) is True
    thread.join(timeout=5.0)

    assert result()[0] == CancelledResponse(seq=4)
    _wait_until(lambda: reader.copy_path().exists())
    reader.close()


def test_cancel_while_a_sorted_read_makes_the_copy_leaves_no_temporary_file(
    cache_dir: Path,
) -> None:
    """With ``copy_mode="on_sort"``, cancel stops the making of the copy as that of a cache."""
    reader = LargeTableReader(
        _slow_frame(1.5), cache_dir=cache_dir, cache_key="slow", copy_mode="on_sort"
    )
    thread, result = _start(reader, seq=5, view=SORT)
    _wait_until(lambda: reader.cache_path(SORT).exists())
    time.sleep(0.2)

    cancelled_at = time.perf_counter()
    assert reader.cancel(5) is True
    thread.join(timeout=1.0)

    response, ended_at = result()
    assert response == CancelledResponse(seq=5)
    assert ended_at - cancelled_at < 1.0
    _wait_until(lambda: not list(cache_dir.glob("*.tmp")))
    assert _copies(cache_dir) == []


def _touch(path: Path, rows: list[int]) -> None:
    """Rewrite a file of column ``a`` with a later modification time."""
    stat = path.stat()
    pl.DataFrame({"a": rows}).write_parquet(path)
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))


def test_a_copy_of_an_older_version_that_ends_last_leaves_the_newer_copy(
    files: list[Path], cache_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The older copy renamed while the newer one is made never removes the newer one."""
    reader = LargeTableReader(files, cache_dir=cache_dir, copy_mode="on_sort")
    older = reader.copy_path()
    replace = os.replace
    entered = threading.Event()
    go = threading.Event()

    def held(source: str | os.PathLike[str], target: str | os.PathLike[str]) -> None:
        if Path(target) == older:
            entered.set()
            assert go.wait(10.0)
        replace(source, target)

    monkeypatch.setattr(os, "replace", held)
    first, first_result = _start(reader, seq=1, view=SORT)
    _wait_until(entered.is_set)
    _touch(files[1], [2, 6, 3, 0])
    newer = reader.copy_path()
    second, second_result = _start(reader, seq=2, view=SORT)
    time.sleep(0.5)
    go.set()
    first.join(timeout=10.0)
    second.join(timeout=10.0)

    assert isinstance(first_result()[0], ReadResponse)
    response = second_result()[0]
    assert isinstance(response, ReadResponse)
    assert response.row_numbers == [4, 0, 2, 5, 3, 1, 6]
    assert newer != older
    assert _copies(cache_dir) == [newer]
    assert _read(reader, SORT, seq=3).row_numbers == [4, 0, 2, 5, 3, 1, 6]
    assert _copies(cache_dir) == [newer]


def test_close_while_a_background_copy_is_starting_waits_for_it(
    files: list[Path], cache_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``close`` called while the thread of a new copy starts joins it without an error."""
    reader = LargeTableReader(files, cache_dir=cache_dir)
    _wait_until(lambda: reader.copy_path().exists())
    start = threading.Thread.start
    starting = threading.Event()

    def slow_start(thread: threading.Thread) -> None:
        if thread.name == "large-table-copy":
            starting.set()
            time.sleep(0.3)
        start(thread)

    monkeypatch.setattr(threading.Thread, "start", slow_start)
    _touch(files[1], [2, 6, 3, 0])
    errors: list[BaseException] = []

    def close_when_starting() -> None:
        assert starting.wait(10.0)
        try:
            reader.close()
        except BaseException as error:  # noqa: BLE001 - the test reports it
            errors.append(error)

    closer = threading.Thread(target=close_when_starting)
    closer.start()
    assert _read(reader, SORT).row_numbers == [4, 0, 2, 5, 3, 1, 6]
    closer.join(timeout=10.0)

    assert not closer.is_alive()
    assert errors == []
    assert not list(cache_dir.glob("*.tmp"))


def test_an_older_copy_of_another_reader_that_ends_last_leaves_the_newer_copy(
    files: list[Path], cache_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two readers of the same files: the older copy, renamed last, never removes the newer."""
    older_reader = LargeTableReader(files, cache_dir=cache_dir, copy_mode="on_sort")
    older = older_reader.copy_path()
    replace = os.replace
    entered = threading.Event()
    go = threading.Event()

    def held(source: str | os.PathLike[str], target: str | os.PathLike[str]) -> None:
        if Path(target) == older:
            entered.set()
            assert go.wait(10.0)
        replace(source, target)

    monkeypatch.setattr(os, "replace", held)
    first, first_result = _start(older_reader, seq=1, view=SORT)
    _wait_until(entered.is_set)
    _touch(files[1], [2, 6, 3, 0])
    newer_reader = LargeTableReader(files, cache_dir=cache_dir, copy_mode="on_sort")
    newer = newer_reader.copy_path()
    second, second_result = _start(newer_reader, seq=1, view=SORT)
    time.sleep(0.5)
    go.set()
    first.join(timeout=10.0)
    second.join(timeout=10.0)

    assert isinstance(first_result()[0], ReadResponse)
    response = second_result()[0]
    assert isinstance(response, ReadResponse)
    assert response.row_numbers == [4, 0, 2, 5, 3, 1, 6]
    assert newer != older
    assert _copies(cache_dir) == [newer]
    for reader in (older_reader, newer_reader):
        assert _read(reader, SORT, seq=2).row_numbers == [4, 0, 2, 5, 3, 1, 6]
    assert _copies(cache_dir) == [newer]


class _HeldReader(LargeTableReader):
    """A reader whose read of ``HELD_SEQ`` waits in ``_read`` until it is let go."""

    HELD_SEQ = 99

    def __init__(
        self, source: list[Path] | pl.LazyFrame, *, cache_dir: Path, cache_key: str | None = None
    ) -> None:
        super().__init__(source, cache_dir=cache_dir, cache_key=cache_key)
        self.holding = threading.Event()
        self.let_go = threading.Event()

    def _read(
        self,
        request: ReadRequest,
        state: TableState | None,
        expression: pl.Expr | None,
        running: reader_module._Running,
    ) -> ReadResponse | None:
        if request.seq == self.HELD_SEQ:
            self.holding.set()
            assert self.let_go.wait(10.0)
        return super()._read(request, state, expression, running)


def _start_new_copy_while_a_read_runs(
    files: list[Path], cache_dir: Path
) -> tuple[_HeldReader, threading.Thread]:
    """Make the copy, change the files, and hold a read; a sorted read starts the new copy."""
    reader = _HeldReader(files, cache_dir=cache_dir)
    _wait_until(lambda: reader.copy_path().exists())
    _touch(files[1], [2, 6, 3, 0])
    held, _ = _start(reader, seq=_HeldReader.HELD_SEQ, view=View())
    assert reader.holding.wait(10.0)
    assert _read(reader, SORT).row_numbers == [4, 0, 2, 5, 3, 1, 6]
    return reader, held


@takes_batches
def test_the_background_copy_waits_while_reads_run(
    files: list[Path], cache_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The copy goes on only once no read has run for ``COPY_RESUME_DELAY`` seconds."""
    monkeypatch.setattr(reader_module, "COPY_RESUME_DELAY", 0.5)
    reader, held = _start_new_copy_while_a_read_runs(files, cache_dir)

    time.sleep(1.0)
    assert not reader.copy_path().exists()
    reader.let_go.set()
    held.join(timeout=10.0)
    ended = time.perf_counter()

    _wait_until(lambda: reader.copy_path().exists())
    assert time.perf_counter() - ended >= 0.5
    assert _copies(cache_dir) == [reader.copy_path()]
    assert _read(reader, SORT, seq=2).row_numbers == [4, 0, 2, 5, 3, 1, 6]
    reader.close()


class _CountingReader(_HeldReader):
    """A held reader that counts the batches its background copy starts reading, slowly."""

    def __init__(
        self, source: list[Path] | pl.LazyFrame, *, cache_dir: Path, cache_key: str | None = None
    ) -> None:
        self.batches_read = 0
        super().__init__(source, cache_dir=cache_dir, cache_key=cache_key)

    def _read_copy_batch(self, lazy: pl.LazyFrame, start: int) -> InProcessQuery:
        self.batches_read += 1
        time.sleep(0.05)
        return super()._read_copy_batch(lazy, start)


@takes_batches
@pytest.mark.parametrize("kind", ["files", "lazy"])
def test_the_background_copy_reads_no_batch_ahead_while_a_read_runs(
    kind: str, tmp_path: Path, cache_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A read that starts while the copy is made lets at most the batch being read go on.

    For a lazy frame, the rows it computes are counted too: polars computes
    none ahead while the read runs.
    """
    monkeypatch.setattr(reader_module, "COPY_BATCH", 2)
    computed: list[int] = []

    def count(column: pl.Series) -> pl.Series:
        computed.append(len(column))
        return column

    if kind == "files":
        path = tmp_path / "rows.parquet"
        pl.DataFrame({"a": list(range(61))}).write_parquet(path)
        reader = _CountingReader([path], cache_dir=cache_dir)
    else:
        lazy = pl.LazyFrame({"a": list(range(61))}).select(
            pl.col("a").map_batches(count, return_dtype=pl.Int64)
        )
        reader = _CountingReader(lazy, cache_dir=cache_dir, cache_key="counted")
    _wait_until(lambda: reader.batches_read >= 3)

    held, _ = _start(reader, seq=_HeldReader.HELD_SEQ, view=View())
    assert reader.holding.wait(10.0)
    started, computed_before = reader.batches_read, len(computed)
    time.sleep(1.0)

    assert reader.batches_read <= started + 1
    assert len(computed) <= computed_before + 1
    assert not reader.copy_path().exists()
    reader.let_go.set()
    held.join(timeout=10.0)
    _wait_until(lambda: reader.copy_path().exists())
    assert pl.read_parquet(reader.copy_path())["a"].to_list() == list(range(61))
    reader.close()


@takes_batches
def test_close_stops_a_background_copy_of_files_between_batches(
    tmp_path: Path, cache_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``close`` while batches of files are read stops the copy and leaves no file of it."""
    monkeypatch.setattr(reader_module, "COPY_BATCH", 2)
    path = tmp_path / "rows.parquet"
    pl.DataFrame({"a": list(range(61))}).write_parquet(path)
    reader = _CountingReader([path], cache_dir=cache_dir)
    _wait_until(lambda: reader.batches_read >= 3)

    started = time.perf_counter()
    reader.close()

    assert time.perf_counter() - started < 5.0
    assert not reader.copy_path().exists()
    assert not list(cache_dir.glob("*.tmp"))
    assert _read(reader, SORT).row_numbers[:3] == [60, 59, 58]


@takes_batches
def test_close_stops_a_background_copy_that_waits_for_reads(
    files: list[Path], cache_dir: Path
) -> None:
    """``close`` returns at once while the copy waits for a read, leaving no file of it."""
    reader, held = _start_new_copy_while_a_read_runs(files, cache_dir)

    started = time.perf_counter()
    reader.close()

    assert time.perf_counter() - started < 5.0
    assert not reader.copy_path().exists()
    assert not list(cache_dir.glob("*.tmp"))
    reader.let_go.set()
    held.join(timeout=10.0)


class _GatedReader(LargeTableReader):
    """A reader whose background copy waits at its first batch until ``gate`` is set."""

    def __init__(self, source: list[Path], *, cache_dir: Path, gate: threading.Event) -> None:
        self.gate = gate
        self.at_gate = threading.Event()
        super().__init__(source, cache_dir=cache_dir)

    def _read_copy_batch(self, lazy: pl.LazyFrame, start: int) -> InProcessQuery:
        self.at_gate.set()
        assert self.gate.wait(10.0)
        return super()._read_copy_batch(lazy, start)


@takes_batches
def test_reads_go_on_while_more_readers_than_polars_threads_make_copies(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Copies made in the background of many readers leave polars threads to the reads.

    Each copy waits on a polars thread while it is made, so the copies are
    made one at a time: a sorted read goes on while the others wait. With
    fewer than ``COPY_WAIT_THREADS`` polars threads the copy takes no
    batches (the next test).
    """
    monkeypatch.setattr(reader_module, "COPY_BATCH", 2)
    path = tmp_path / "rows.parquet"
    pl.DataFrame({"a": list(range(61))}).write_parquet(path)
    gate = threading.Event()
    readers = []
    for index in range(pl.thread_pool_size() + 2):
        directory = tmp_path / f"cache-{index}"
        directory.mkdir()
        readers.append(_GatedReader([path], cache_dir=directory, gate=gate))
    _wait_until(lambda: any(reader.at_gate.is_set() for reader in readers))
    time.sleep(0.5)

    read, result = _start(readers[-1], seq=1, view=SORT)
    read.join(timeout=10.0)
    gate.set()

    assert not read.is_alive()
    response = result()[0]
    assert isinstance(response, ReadResponse)
    assert response.row_numbers[:3] == [60, 59, 58]
    for reader in readers:
        _wait_until(lambda reader=reader: reader.copy_path().exists())
        reader.close()


def test_with_one_polars_thread_the_copy_is_made_while_a_read_runs(
    files: list[Path], cache_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With fewer than ``COPY_WAIT_THREADS`` polars threads the copy does not wait for reads.

    Its wait would hold the only thread that reads its batches.
    """
    monkeypatch.setattr(pl, "thread_pool_size", lambda: 1)
    reader, held = _start_new_copy_while_a_read_runs(files, cache_dir)

    _wait_until(lambda: reader.copy_path().exists())
    reader.let_go.set()
    held.join(timeout=10.0)
    assert _read(reader, SORT, seq=2).row_numbers == [4, 0, 2, 5, 3, 1, 6]
    reader.close()


def test_a_copy_made_in_the_background_is_made_again_when_it_is_removed(
    files: list[Path], cache_dir: Path
) -> None:
    """A copy removed from outside (for example by another process) is made again."""
    reader = LargeTableReader(files, cache_dir=cache_dir)
    _wait_until(lambda: reader.copy_path().exists())

    reader.copy_path().unlink()
    assert _read(reader, SORT).row_numbers == [4, 0, 2, 5, 3, 1]

    _wait_until(lambda: reader.copy_path().exists())
    reader.close()

"""Tests of reading ranges of rows by ranges of columns of a large table."""

from __future__ import annotations

import subprocess
import sys
import textwrap
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path

import polars as pl
import pytest
from polars.lazyframe.in_process import InProcessQuery

from awesome_datatable.formatting import dtype_label, format_value
from awesome_datatable_large import CancelledResponse, ReadRequest, ReadResponse
from awesome_datatable_large.reader import LargeTableReader

ROWS = 1_000
COLUMNS = 30
# Rows of the first of the two Parquet files; the second has the rest.
FIRST_FILE_ROWS = 600


def _column(kind: int, index: int) -> pl.Series:
    """Return column ``index`` of the table, of one of five kinds of values.

    Every column has missing values (every seventh row, shifted by column).
    """
    values: list[object]
    if kind == 0:
        values = [index * 10_000 + row for row in range(ROWS)]
    elif kind == 1:
        values = [(row + 1) / (index + 3) for row in range(ROWS)]
    elif kind == 2:
        values = [f"s{index}-{row % 13}" for row in range(ROWS)]
    elif kind == 3:
        # Naive datetimes: a time zone needs the tzdata package on Windows.
        start = datetime(2024, 1, 1, tzinfo=UTC).replace(tzinfo=None)
        values = [start + timedelta(minutes=row * (index + 1)) for row in range(ROWS)]
    else:
        values = [row % (index + 2) == 0 for row in range(ROWS)]
    values = [
        None if (row + index) % 7 == 0 else value for row, value in enumerate(values)
    ]
    return pl.Series(f"c{index:02d}", values)


@pytest.fixture
def table() -> pl.DataFrame:
    """Return 1,000 rows x 30 columns of integers, floats, text, datetimes, and bools."""
    return pl.DataFrame([_column(index % 5, index) for index in range(COLUMNS)])


@pytest.fixture
def files(table: pl.DataFrame, tmp_path: Path) -> list[Path]:
    """Return two Parquet files that hold the table's rows in order."""
    paths = [tmp_path / "part-0.parquet", tmp_path / "part-1.parquet"]
    table.head(FIRST_FILE_ROWS).write_parquet(paths[0])
    table.tail(ROWS - FIRST_FILE_ROWS).write_parquet(paths[1])
    return paths


@pytest.fixture
def cache_dir(tmp_path: Path) -> Path:
    """Return an existing directory for the reader's caches."""
    directory = tmp_path / "cache"
    directory.mkdir()
    return directory


@pytest.fixture(params=["lazy", "files"])
def reader(
    request: pytest.FixtureRequest,
    table: pl.DataFrame,
    files: list[Path],
    cache_dir: Path,
) -> LargeTableReader:
    """Return a reader of the table, from a LazyFrame or from the two files."""
    if request.param == "lazy":
        return LargeTableReader(table.lazy(), cache_dir=cache_dir, cache_key="table")
    return LargeTableReader(files, cache_dir=cache_dir)


def _expected(
    table: pl.DataFrame, rows: tuple[int, int], columns: tuple[int, int]
) -> list:
    """Return the cells the data table shows for a range, missing values as None."""
    return [
        [None if value is None else format_value(value) for value in column.to_list()]
        for column in table[rows[0] : rows[1], columns[0] : columns[1]].iter_columns()
    ]


def _read(
    reader: LargeTableReader, rows: tuple[int, int], columns: tuple[int, int]
) -> ReadResponse:
    """Read a range that is not cancelled."""
    response = reader.read(ReadRequest(seq=3, rows=rows, columns=columns))
    assert isinstance(response, ReadResponse)
    return response


def test_info_has_the_rows_and_every_column(
    reader: LargeTableReader, table: pl.DataFrame
) -> None:
    """The table information has every row and every column's name and type."""
    info = reader.info()

    assert info.total_rows == ROWS
    assert info.total_columns == COLUMNS
    assert [(column.name, column.type) for column in info.columns] == [
        (name, dtype_label(dtype)) for name, dtype in table.schema.items()
    ]


@pytest.mark.parametrize(
    ("rows", "columns"),
    [
        ((0, 100), (0, 30)),
        ((550, 650), (3, 17)),  # across the boundary of the two files
        ((999, 1000), (29, 30)),
    ],
)
def test_read_returns_the_cells_of_the_range(
    reader: LargeTableReader,
    table: pl.DataFrame,
    rows: tuple[int, int],
    columns: tuple[int, int],
) -> None:
    """The cells are the data table's text of each value of the range, by column."""
    response = _read(reader, rows, columns)

    assert response.seq == 3
    assert (response.total_rows, response.total_columns) == (ROWS, COLUMNS)
    assert response.rows == rows
    assert response.columns == reader.info().columns[columns[0] : columns[1]]
    assert response.cells == _expected(table, rows, columns)


def test_read_writes_values_as_the_data_table_and_missing_values_as_null(
    reader: LargeTableReader,
) -> None:
    """Integers, floats, datetimes, and bools are text; missing values are None."""
    response = _read(reader, (0, 2), (0, 5))

    assert [column.type for column in response.columns] == [
        "i64",
        "f64",
        "str",
        "datetime[μs]",
        "bool",
    ]
    assert response.cells == [
        [None, "1"],
        ["0.25", "0.5"],
        ["s2-0", "s2-1"],
        ["2024-01-01 00:00:00", "2024-01-01 00:04:00"],
        ["True", "False"],
    ]
    assert response.to_json()["cells"][0] == [None, "1"]


def test_read_cuts_the_ranges_at_the_end_of_the_table(
    reader: LargeTableReader, table: pl.DataFrame
) -> None:
    """Rows and columns past the end of the table are left out of the response."""
    response = _read(reader, (990, 2_000), (25, 80))

    assert response.rows == (990, ROWS)
    assert [column.name for column in response.columns] == table.columns[25:]
    assert response.cells == _expected(table, (990, ROWS), (25, COLUMNS))


@pytest.mark.parametrize(
    ("rows", "columns", "returned_rows", "cells"),
    [
        ((10, 10), (0, 2), (10, 10), [[], []]),
        ((1_500, 1_600), (0, 2), (ROWS, ROWS), [[], []]),
        ((0, 10), (4, 4), (0, 10), []),
        ((0, 10), (40, 50), (0, 10), []),
    ],
)
def test_read_of_no_rows_or_no_columns_is_empty(
    reader: LargeTableReader,
    rows: tuple[int, int],
    columns: tuple[int, int],
    returned_rows: tuple[int, int],
    cells: list,
) -> None:
    """No rows give an empty list per column, and no columns give no lists."""
    response = _read(reader, rows, columns)

    assert response.rows == returned_rows
    assert len(response.columns) == len(cells)
    assert response.cells == cells


def test_reads_from_threads_at_the_same_time_return_their_ranges(
    reader: LargeTableReader, table: pl.DataFrame
) -> None:
    """Reads of different seq numbers from several threads do not mix."""
    starts = range(0, ROWS, 50)

    def read(start: int) -> ReadResponse | CancelledResponse:
        return reader.read(
            ReadRequest(seq=start, rows=(start, start + 50), columns=(0, COLUMNS))
        )

    with ThreadPoolExecutor(max_workers=8) as pool:
        responses = list(pool.map(read, starts))

    for start, response in zip(starts, responses, strict=True):
        assert isinstance(response, ReadResponse)
        assert response.seq == start
        assert response.cells == _expected(table, (start, start + 50), (0, COLUMNS))


def _slow_frame(seconds: float) -> pl.LazyFrame:
    """Return a lazy frame whose only column takes ``seconds`` to compute."""

    def sleep(column: pl.Series) -> pl.Series:
        time.sleep(seconds)
        return column

    return pl.LazyFrame({"a": list(range(10))}).select(
        pl.col("a").map_batches(sleep, return_dtype=pl.Int64)
    )


def _start_read(
    reader: LargeTableReader, seq: int
) -> tuple[threading.Thread, Callable[[], tuple[object, float]]]:
    """Start a read of every cell in a thread; return it and its result and end time."""
    result: list[tuple[object, float]] = []

    def run() -> None:
        response = reader.read(ReadRequest(seq=seq, rows=(0, 10), columns=(0, 1)))
        result.append((response, time.perf_counter()))

    thread = threading.Thread(target=run)
    thread.start()
    return thread, lambda: result[0]


def test_cancel_stops_a_running_read_at_once(cache_dir: Path) -> None:
    """A read of 2 seconds cancelled after 0.2 seconds returns within 1 second."""
    reader = LargeTableReader(_slow_frame(2.0), cache_dir=cache_dir, cache_key="slow")
    thread, result = _start_read(reader, seq=7)
    time.sleep(0.2)

    cancelled_at = time.perf_counter()
    assert reader.cancel(7) is True
    thread.join(timeout=1.0)

    assert not thread.is_alive()
    response, ended_at = result()
    assert response == CancelledResponse(seq=7)
    assert ended_at - cancelled_at < 1.0
    assert reader.cancel(7) is False


def test_cancel_of_a_read_that_is_not_running_does_nothing(
    reader: LargeTableReader,
) -> None:
    """A seq that has ended or never started is not cancelled."""
    _read(reader, (0, 10), (0, 3))

    assert reader.cancel(3) is False
    assert reader.cancel(99) is False


@pytest.mark.parametrize("fails", [False, True])
def test_a_cancel_that_meets_the_result_wins(
    reader: LargeTableReader, monkeypatch: pytest.MonkeyPatch, fails: bool
) -> None:
    """A cancel right after polars ends the read cancels it: the result is dropped.

    ``cancel`` runs between ``fetch`` receiving the result (or the error) and
    ``read`` returning it, the race that the lock of the reader settles.
    """
    fetch = InProcessQuery.fetch
    cancels: list[bool] = []

    def fetch_then_cancel(query: InProcessQuery) -> pl.DataFrame | None:
        frame = fetch(query)
        if frame is None:
            return None
        cancels.append(reader.cancel(4))
        if fails:
            raise pl.exceptions.ComputeError("read failed")
        return frame

    monkeypatch.setattr(InProcessQuery, "fetch", fetch_then_cancel)

    response = reader.read(ReadRequest(seq=4, rows=(0, 10), columns=(0, 3)))

    assert cancels == [True]
    assert response == CancelledResponse(seq=4)
    assert reader.cancel(4) is False


def test_a_later_read_of_the_same_seq_replaces_the_earlier(cache_dir: Path) -> None:
    """Cancel stops the later of two reads of one seq; the earlier one ends."""
    reader = LargeTableReader(_slow_frame(1.0), cache_dir=cache_dir, cache_key="slow")
    earlier, earlier_result = _start_read(reader, seq=5)
    time.sleep(0.1)
    later, later_result = _start_read(reader, seq=5)
    time.sleep(0.1)

    assert reader.cancel(5) is True
    later.join(timeout=1.0)
    earlier.join(timeout=5.0)

    assert later_result()[0] == CancelledResponse(seq=5)
    earlier_response = earlier_result()[0]
    assert isinstance(earlier_response, ReadResponse)
    assert earlier_response.cells == [[str(value) for value in range(10)]]


def test_a_cancelled_read_survives_dropping_the_reader(cache_dir: Path) -> None:
    """The process lives on when a cancelled query ends after its reader is gone.

    Polars 2.0.0 aborts the process when a running query ends after its
    ``InProcessQuery`` was dropped, so this runs in a process of its own.
    """
    code = textwrap.dedent(
        f"""
        import gc, threading, time
        import polars as pl
        from awesome_datatable_large import ReadRequest
        from awesome_datatable_large.reader import LargeTableReader

        def sleep(column):
            time.sleep(0.5)
            return column

        lazy = pl.LazyFrame({{"a": list(range(10))}}).select(
            pl.col("a").map_batches(sleep, return_dtype=pl.Int64)
        )
        reader = LargeTableReader(lazy, cache_dir={str(cache_dir)!r}, cache_key="slow")
        threading.Timer(0.1, reader.cancel, args=(1,)).start()
        print(reader.read(ReadRequest(seq=1, rows=(0, 10), columns=(0, 1))).to_json())
        del reader, lazy
        gc.collect()
        time.sleep(1.0)
        print("alive")
        """
    )

    result = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.split("\n")[:2] == ["{'seq': 1, 'cancelled': True}", "alive"]


def test_read_raises_what_polars_raises(files: list[Path], cache_dir: Path) -> None:
    """A file that can no longer be read makes the read raise."""
    reader = LargeTableReader(files, cache_dir=cache_dir)
    files[1].write_bytes(b"not a parquet file")

    with pytest.raises(pl.exceptions.PolarsError):
        reader.read(ReadRequest(seq=1, rows=(0, ROWS), columns=(0, 1)))


def test_reader_keeps_the_cache_directory_and_key(
    table: pl.DataFrame, files: list[Path], cache_dir: Path
) -> None:
    """The reader holds cache_dir and cache_key and writes nothing there yet."""
    lazy = LargeTableReader(table.lazy(), cache_dir=str(cache_dir), cache_key="key")
    listed = LargeTableReader([str(path) for path in files], cache_dir=cache_dir)

    assert (lazy.cache_dir, lazy.cache_key) == (cache_dir, "key")
    assert (listed.cache_dir, listed.cache_key) == (cache_dir, None)
    assert list(cache_dir.iterdir()) == []


def test_reader_rejects_invalid_arguments(
    table: pl.DataFrame, files: list[Path], cache_dir: Path, tmp_path: Path
) -> None:
    """Empty file lists, missing directories, and wrong cache keys raise ValueError."""
    with pytest.raises(ValueError, match="at least one"):
        LargeTableReader([], cache_dir=cache_dir)
    with pytest.raises(ValueError, match="cache_dir"):
        LargeTableReader(files, cache_dir=tmp_path / "missing")
    with pytest.raises(ValueError, match="cache_dir"):
        LargeTableReader(files, cache_dir=files[0])
    with pytest.raises(ValueError, match="cache_key"):
        LargeTableReader(table.lazy(), cache_dir=cache_dir)
    with pytest.raises(ValueError, match="cache_key"):
        LargeTableReader(table.lazy(), cache_dir=cache_dir, cache_key="")
    with pytest.raises(ValueError, match="cache_key"):
        LargeTableReader(files, cache_dir=cache_dir, cache_key="key")
    with pytest.raises(TypeError, match="source"):
        LargeTableReader(str(files[0]), cache_dir=cache_dir)  # type: ignore[arg-type]

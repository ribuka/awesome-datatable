"""Tests of reading ranges of rows by ranges of columns, and column summaries, of a large table."""

from __future__ import annotations

import subprocess
import sys
import textwrap
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import polars as pl
import pytest
from polars.lazyframe.in_process import InProcessQuery

from awesome_datatable import ColumnConfig, Histogram, TableConfig
from awesome_datatable.formatting import dtype_label, format_value
from awesome_datatable.histograms import count_histograms, mark_histograms
from awesome_datatable.state import TableState, parse_bound
from awesome_datatable_large import (
    CancelledResponse,
    ColumnInfo,
    ColumnStatsRequest,
    ColumnStatsResponse,
    ReadRequest,
    ReadResponse,
    StatsBin,
    StatsHistogram,
    StatsValue,
    View,
    ViewFilters,
    ViewSort,
)
from awesome_datatable_large import reader as reader_module
from awesome_datatable_large.reader import MAX_VALUES, LargeTableReader, filter_kind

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
    reader = LargeTableReader(
        _slow_frame(2.0), cache_dir=cache_dir, cache_key="slow", prebuild_copy=False
    )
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
    reader = LargeTableReader(
        _slow_frame(1.0), cache_dir=cache_dir, cache_key="slow", prebuild_copy=False
    )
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
        reader = LargeTableReader(
            lazy, cache_dir={str(cache_dir)!r}, cache_key="slow", prebuild_copy=False
        )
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


@pytest.mark.parametrize("descending", [False, True])
@pytest.mark.parametrize(
    "filters",
    [
        ViewFilters(),
        ViewFilters(ranges={"c01": ("0.05", None)}, nulls={"c03": "is_not_null"}),
    ],
    ids=["no-filter", "filters"],
)
def test_a_sorted_read_from_the_copy_is_that_of_the_table(
    files: list[Path],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    descending: bool,
    filters: ViewFilters,
) -> None:
    """Rows, row numbers, and cells read from the copy are those read from the table.

    The sort columns hold equal values and missing values; the copy has row
    groups of 64 rows, so the rows of a range come from many of them.
    """
    monkeypatch.setattr(reader_module, "COPY_ROW_GROUP", 64)
    monkeypatch.setattr(LargeTableReader, "_start_copy", lambda _self: None)
    directories = [tmp_path / "without", tmp_path / "with"]
    for directory in directories:
        directory.mkdir()
    without = LargeTableReader(files, cache_dir=directories[0])
    with_copy = LargeTableReader(files, cache_dir=directories[1], prebuild_copy=False)

    for column in ("c02", "c04", "c01"):
        view = View(sort=ViewSort(column, descending=descending), filters=filters)
        for seq, rows in enumerate([(0, 100), (450, 600), (650, 1000)], 1):
            request = ReadRequest(seq=seq, rows=rows, columns=(0, COLUMNS), view=view)
            expected = without.read(request)
            response = with_copy.read(request)
            assert isinstance(expected, ReadResponse)
            assert isinstance(response, ReadResponse)
            assert expected.row_numbers
            assert (response.rows, response.total_rows) == (expected.rows, expected.total_rows)
            assert response.row_numbers == expected.row_numbers
            assert response.cells == expected.cells

    assert with_copy.copy_path().exists()
    assert not without.copy_path().exists()
    assert pl.scan_parquet(with_copy.copy_path()).collect().equals(pl.read_parquet(files))


@pytest.mark.parametrize(
    "filters",
    [
        ViewFilters(ranges={"c01": ("0.05", None)}, nulls={"c03": "is_not_null"}),
        ViewFilters(ranges={"c00": (None, "40")}),
    ],
    ids=["filters", "few-rows"],
)
def test_a_filtered_read_from_the_copy_is_that_of_the_table(
    files: list[Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch, filters: ViewFilters
) -> None:
    """A filter with no sort reads from the copy, once it exists, what it reads from the table.

    The copy has row groups of 64 rows, so the rows of a range come from many of them.
    """
    monkeypatch.setattr(reader_module, "COPY_ROW_GROUP", 64)
    monkeypatch.setattr(LargeTableReader, "_start_copy", lambda _self: None)
    directories = [tmp_path / "without", tmp_path / "with"]
    for directory in directories:
        directory.mkdir()
    without = LargeTableReader(files, cache_dir=directories[0])
    with_copy = LargeTableReader(files, cache_dir=directories[1], prebuild_copy=False)
    with_copy.read(ReadRequest(seq=0, rows=(0, 1), columns=(0, 1), view=View(sort=ViewSort("c00"))))
    assert with_copy.copy_path().exists()

    view = View(filters=filters)
    for seq, rows in enumerate([(0, 100), (450, 600), (650, 1000)], 1):
        request = ReadRequest(seq=seq, rows=rows, columns=(0, COLUMNS), view=view)
        expected = without.read(request)
        response = with_copy.read(request)
        assert isinstance(expected, ReadResponse)
        assert isinstance(response, ReadResponse)
        assert (response.rows, response.total_rows) == (expected.rows, expected.total_rows)
        assert response.row_numbers == expected.row_numbers
        assert response.cells == expected.cells
    assert not without.copy_path().exists()


def test_read_raises_what_polars_raises(files: list[Path], cache_dir: Path) -> None:
    """A file that can no longer be read makes the read raise."""
    reader = LargeTableReader(files, cache_dir=cache_dir)
    files[1].write_bytes(b"not a parquet file")

    with pytest.raises(pl.exceptions.PolarsError):
        reader.read(ReadRequest(seq=1, rows=(0, ROWS), columns=(0, 1)))


def test_reader_keeps_the_cache_directory_and_key(
    table: pl.DataFrame, files: list[Path], cache_dir: Path
) -> None:
    """The reader holds cache_dir and cache_key and, without the copy, writes nothing there."""
    lazy = LargeTableReader(
        table.lazy(), cache_dir=str(cache_dir), cache_key="key", prebuild_copy=False
    )
    listed = LargeTableReader(
        [str(path) for path in files], cache_dir=cache_dir, prebuild_copy=False
    )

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


# Values of the category column of the summary table, and their rows.
STATS_VALUES = {"v0": 4, "v1": 3, "v2": 3, "v3": 1}
# Distinct values of a categorical column with more values than a summary lists.
MANY_VALUES = 1_500


@pytest.fixture
def stats_table() -> pl.DataFrame:
    """Return 11 rows of each kind of column that a column summary tells apart."""
    categories = [value for value, rows in STATS_VALUES.items() for _ in range(rows)]
    start = datetime(2024, 1, 1, tzinfo=UTC).replace(tzinfo=None)
    return pl.DataFrame(
        {
            "int": [3, -7, None, 12, 40, 0, 5, 5, None, 18, 1],
            "float": [0.5, float("nan"), 2.25, None, float("inf"), -1.0, 3.5, 0.0, 9.75, 1.0, None],
            "time": [start + timedelta(hours=row * 7) for row in range(10)] + [None],
            "date": [start.date() + timedelta(days=row) for row in range(11)],
            "cat": pl.Series([*categories[:10], None], dtype=pl.Categorical),
            "enum": pl.Series(["b", "a", "b", None, "c", "b", "a", "b", "c", "c", "b"], dtype=pl.Enum(["c", "b", "a"])),
            "bool": [True, False, True, None, True, True, False, None, True, False, True],
            "text": ["x", "y", None, "x", "z", "x", "y", "x", "z", "x", "y"],
            "nothing": pl.Series([None] * 11, dtype=pl.Float64),
            "nan": [float("nan")] * 10 + [None],
            "nulls": pl.Series([None] * 11, dtype=pl.Categorical),
            "huge": pl.Series([2**100] * 11, dtype=pl.Int128),
        }
    )


@pytest.fixture(params=["lazy", "files"])
def stats_reader(
    request: pytest.FixtureRequest, stats_table: pl.DataFrame, tmp_path: Path, cache_dir: Path
) -> LargeTableReader:
    """Return a reader of the summary table, from a LazyFrame or from a Parquet file."""
    if request.param == "lazy":
        return LargeTableReader(stats_table.lazy(), cache_dir=cache_dir, cache_key="stats")
    path = tmp_path / "stats.parquet"
    stats_table.write_parquet(path)
    return LargeTableReader([path], cache_dir=cache_dir)


def _stats(reader: LargeTableReader, column: int, seq: int = 8) -> ColumnStatsResponse:
    """Return the summary of a column that is not cancelled."""
    response = reader.column_stats(ColumnStatsRequest(seq=seq, column=column))
    assert isinstance(response, ColumnStatsResponse)
    return response


def _position(table: pl.DataFrame, name: str) -> int:
    """Return the position of a column in the input."""
    return table.columns.index(name)


@pytest.mark.parametrize("name", ["int", "float", "time", "date"])
def test_column_stats_of_a_histogram_column_is_that_of_the_data_table(
    stats_reader: LargeTableReader, stats_table: pl.DataFrame, name: str
) -> None:
    """Numbers, datetimes, and dates have the bins and texts of the htmx table's histogram."""
    config = TableConfig(
        table_id="t",
        key="int",
        columns=tuple(ColumnConfig(column) for column in stats_table.columns),
        url="/t",
        histograms=True,
    )
    expected = count_histograms(stats_table, config)[name]
    assert isinstance(expected, Histogram)

    response = _stats(stats_reader, _position(stats_table, name))

    assert response.seq == 8
    dtype = stats_table.schema[name]
    assert response.column == ColumnInfo(
        name=name, type=dtype_label(dtype), filter=filter_kind(dtype)
    )
    assert response.rows == 11
    assert response.nulls == stats_table.get_column(name).null_count()
    assert response.histogram == StatsHistogram(
        kind=expected.kind,
        minimum=expected.minimum,
        maximum=expected.maximum,
        bins=tuple(StatsBin(item.lower, item.upper, item.count, True) for item in expected.bins),
    )
    assert 0 < len(response.histogram.bins) <= 20
    assert (response.values, response.others) == (None, 0)


def test_column_stats_of_floats_skips_nan_and_infinity(
    stats_reader: LargeTableReader, stats_table: pl.DataFrame
) -> None:
    """NaN and infinite floats are in no bin; only missing values count as nulls."""
    response = _stats(stats_reader, _position(stats_table, "float"))

    assert response.histogram is not None
    assert (response.histogram.minimum, response.histogram.maximum) == ("-1", "9.75")
    assert sum(item.count for item in response.histogram.bins) == 7
    assert response.nulls == 2


@pytest.mark.parametrize(
    ("name", "values", "nulls"),
    [
        ("cat", [("v0", 4), ("v1", 3), ("v2", 3)], 1),
        ("enum", [("b", 5), ("c", 3), ("a", 2)], 1),
        ("bool", [("true", 6), ("false", 3)], 2),
    ],
)
def test_column_stats_of_a_category_column_counts_its_values(
    stats_reader: LargeTableReader,
    stats_table: pl.DataFrame,
    name: str,
    values: list[tuple[str, int]],
    nulls: int,
) -> None:
    """Categories, enums, and bools list their values, the most frequent first, ties by value."""
    response = _stats(stats_reader, _position(stats_table, name))

    assert response.histogram is None
    assert response.values == tuple(StatsValue(value, count, True) for value, count in values)
    assert (response.rows, response.nulls, response.others) == (11, nulls, 0)


@pytest.mark.parametrize(
    ("name", "values"),
    [("text", None), ("huge", None), ("nothing", None), ("nan", None), ("nulls", ())],
)
def test_column_stats_of_other_columns_has_only_the_counts(
    stats_reader: LargeTableReader,
    stats_table: pl.DataFrame,
    name: str,
    values: tuple[()] | None,
) -> None:
    """Text, Int128, and columns without a value to count have no histogram."""
    response = _stats(stats_reader, _position(stats_table, name))

    assert response.histogram is None
    assert response.values == values
    assert response.rows == 11
    assert response.nulls == stats_table.get_column(name).null_count()
    assert response.others == 0


def test_column_stats_lists_at_most_1000_values_and_sums_the_others(cache_dir: Path) -> None:
    """Of 1,500 values, the 1,000 most frequent are listed and the rest summed in others."""
    # Value i has i + 1 rows, so the order is v1499, v1498, ... down to v500.
    names = [f"v{index:04d}" for index in range(MANY_VALUES) for _ in range(index + 1)]
    frame = pl.DataFrame({"cat": pl.Series(names, dtype=pl.Categorical)})
    reader = LargeTableReader(frame.lazy(), cache_dir=cache_dir, cache_key="many")

    response = _stats(reader, 0)

    assert response.values is not None
    assert len(response.values) == MAX_VALUES == 1000
    assert response.values[0] == StatsValue("v1499", 1500, True)
    assert response.values[-1] == StatsValue("v0500", 501, True)
    assert response.others == sum(range(1, 501))
    assert response.rows == len(names)


def test_column_stats_rejects_a_column_past_the_end(
    stats_reader: LargeTableReader, stats_table: pl.DataFrame
) -> None:
    """A column at or after the number of columns raises ValueError."""
    with pytest.raises(ValueError, match="column"):
        stats_reader.column_stats(ColumnStatsRequest(seq=1, column=stats_table.width))


def _count_histogram_calls(monkeypatch: pytest.MonkeyPatch, seconds: float = 0.0) -> list[str]:
    """Count the reader's calls of ``count_column_histograms``, each made to last ``seconds``."""
    calls: list[str] = []
    count = reader_module.count_column_histograms

    def counted(frame: pl.LazyFrame, names: list[str], schema: object) -> object:
        calls.append(names[0])
        time.sleep(seconds)
        return count(frame, names, schema)

    monkeypatch.setattr(reader_module, "count_column_histograms", counted)
    return calls


def test_column_stats_counts_a_column_once(
    stats_reader: LargeTableReader, stats_table: pl.DataFrame, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A second request for a column returns the kept summary with its own seq."""
    calls = _count_histogram_calls(monkeypatch)
    column = _position(stats_table, "float")

    first = _stats(stats_reader, column, seq=1)
    second = _stats(stats_reader, column, seq=2)
    _stats(stats_reader, _position(stats_table, "int"), seq=3)

    assert calls == ["float", "int"]
    assert (first.seq, second.seq) == (1, 2)
    assert replace(first, seq=2) == second


def test_requests_for_a_column_at_the_same_time_count_it_once(
    stats_reader: LargeTableReader, stats_table: pl.DataFrame, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Requests for a column being counted wait for that counting."""
    calls = _count_histogram_calls(monkeypatch, seconds=0.3)
    column = _position(stats_table, "time")

    with ThreadPoolExecutor(max_workers=4) as pool:
        responses = list(pool.map(lambda seq: _stats(stats_reader, column, seq), range(4)))

    assert calls == ["time"]
    assert [response.seq for response in responses] == [0, 1, 2, 3]
    assert len({replace(response, seq=0) for response in responses}) == 1


def test_cancel_stops_waiting_for_a_column_at_once_and_keeps_its_summary(
    stats_reader: LargeTableReader, stats_table: pl.DataFrame, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A summary of 2 seconds cancelled after 0.2 seconds returns within 1 second; it is kept."""
    calls = _count_histogram_calls(monkeypatch, seconds=2.0)
    column = _position(stats_table, "int")
    result: list[tuple[object, float]] = []

    def run() -> None:
        response = stats_reader.column_stats(ColumnStatsRequest(seq=9, column=column))
        result.append((response, time.perf_counter()))

    thread = threading.Thread(target=run)
    thread.start()
    time.sleep(0.2)

    cancelled_at = time.perf_counter()
    assert stats_reader.cancel(9) is True
    thread.join(timeout=1.0)

    assert not thread.is_alive()
    response, ended_at = result[0]
    assert response == CancelledResponse(seq=9)
    assert ended_at - cancelled_at < 1.0
    assert stats_reader.cancel(9) is False
    # The counting went on: the next request waits for it and counts nothing more.
    assert _stats(stats_reader, column, seq=10).histogram is not None
    assert calls == ["int"]


def test_cancel_of_a_kept_summary_does_nothing(
    stats_reader: LargeTableReader, stats_table: pl.DataFrame
) -> None:
    """A summary that has been returned is no longer running."""
    _stats(stats_reader, _position(stats_table, "cat"), seq=5)

    assert stats_reader.cancel(5) is False


def test_column_stats_and_reads_share_the_seq_of_cancel(
    stats_reader: LargeTableReader, stats_table: pl.DataFrame, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A cancel of a summary's seq leaves a read of another seq running."""
    _count_histogram_calls(monkeypatch, seconds=0.5)
    column = _position(stats_table, "date")
    with ThreadPoolExecutor(max_workers=2) as pool:
        stats = pool.submit(stats_reader.column_stats, ColumnStatsRequest(seq=20, column=column))
        time.sleep(0.1)
        assert stats_reader.cancel(20) is True
        read = pool.submit(stats_reader.read, ReadRequest(seq=21, rows=(0, 2), columns=(0, 1)))

        assert stats.result(timeout=1.0) == CancelledResponse(seq=20)
        assert isinstance(read.result(timeout=5.0), ReadResponse)


def test_column_stats_raises_what_polars_raises_and_counts_again(
    stats_reader: LargeTableReader, stats_table: pl.DataFrame, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failed counting is raised and forgotten: the next request counts the column again."""
    count = reader_module.count_column_histograms
    failures = [pl.exceptions.ComputeError("counting failed")]

    def failing(frame: pl.LazyFrame, names: list[str], schema: object) -> object:
        if failures:
            raise failures.pop()
        return count(frame, names, schema)

    monkeypatch.setattr(reader_module, "count_column_histograms", failing)
    column = _position(stats_table, "int")

    with pytest.raises(pl.exceptions.ComputeError, match="counting failed"):
        stats_reader.column_stats(ColumnStatsRequest(seq=1, column=column))

    assert _stats(stats_reader, column, seq=2).histogram is not None


@pytest.mark.parametrize(
    ("name", "bounds"),
    [
        ("int", ("4", "18")),
        ("int", (None, "-7")),
        ("float", ("2.25", None)),
        ("float", ("100", None)),
        ("time", ("2024-01-02T00:00", "2024-01-02T12:00:00")),
        ("date", (None, "2024-01-03")),
    ],
)
def test_column_stats_marks_the_bins_in_the_range_as_the_data_table(
    stats_reader: LargeTableReader,
    stats_table: pl.DataFrame,
    name: str,
    bounds: tuple[str | None, str | None],
) -> None:
    """``in_filter`` of each bin is that of ``mark_histograms`` for the same range."""
    config = TableConfig(
        table_id="t",
        key="int",
        columns=tuple(ColumnConfig(column) for column in stats_table.columns),
        url="/t",
        histograms=True,
    )
    kind = "number" if name in {"int", "float"} else "datetime"
    state = TableState(
        ranges={name: tuple(None if text is None else parse_bound(text, kind) for text in bounds)}  # type: ignore[dict-item]
    )
    expected = mark_histograms(count_histograms(stats_table, config), state, stats_table.schema)[name]
    assert isinstance(expected, Histogram)
    view = View(filters=ViewFilters(ranges={name: bounds}))

    response = stats_reader.column_stats(
        ColumnStatsRequest(seq=9, column=_position(stats_table, name), view=view)
    )

    assert isinstance(response, ColumnStatsResponse)
    assert response.histogram is not None
    assert [item.in_filter for item in response.histogram.bins] == [
        item.in_filter for item in expected.bins
    ]
    unmarked = _stats(stats_reader, _position(stats_table, name))
    assert all(item.in_filter for item in unmarked.histogram.bins)  # type: ignore[union-attr]
    assert [item.count for item in response.histogram.bins] == [
        item.count for item in unmarked.histogram.bins  # type: ignore[union-attr]
    ]


@pytest.mark.parametrize(
    ("name", "chosen", "kept"),
    [
        ("cat", ("v1", "v2"), ["v1", "v2"]),
        ("enum", ("a",), ["a"]),
        ("bool", ("false",), ["false"]),
        ("cat", (), ["v0", "v1", "v2"]),
    ],
)
def test_column_stats_marks_the_chosen_values(
    stats_reader: LargeTableReader,
    stats_table: pl.DataFrame,
    name: str,
    chosen: tuple[str, ...],
    kept: list[str],
) -> None:
    """The values chosen are in the filter, or every value when none is chosen."""
    view = View(filters=ViewFilters(equals={name: chosen}, text={"text": "x"}))

    response = stats_reader.column_stats(
        ColumnStatsRequest(seq=9, column=_position(stats_table, name), view=view)
    )

    assert isinstance(response, ColumnStatsResponse)
    assert response.values is not None
    assert [item.value for item in response.values if item.in_filter] == [
        value for value in [item.value for item in response.values] if value in kept
    ]
    assert {item.value for item in response.values if item.in_filter} == set(kept)


def test_column_stats_rejects_a_view_that_does_not_fit(
    stats_reader: LargeTableReader, stats_table: pl.DataFrame
) -> None:
    """A filter of the wrong kind raises ValueError, as for a read."""
    view = View(filters=ViewFilters(ranges={"text": ("a", None)}))

    with pytest.raises(ValueError, match="does not fit"):
        stats_reader.column_stats(ColumnStatsRequest(seq=1, column=0, view=view))

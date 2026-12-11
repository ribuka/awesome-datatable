"""Read random ranges of a filtered view through ``LargeTableReader.read`` and time each read.

Run ``uv run -m benchmarks.large_table.read_filter_view --mode copy
--fraction 0.001 --variant R0 --seed 1 --out
tmp/large_table/results/filter_view_copy_0.001_R0_seed1.json`` after
``uv run -m benchmarks.large_table.generate --data tall``.

The state is the range filter ``f00 <= <fraction>`` with no sort
(``View(filters=ViewFilters(ranges={"f00": (None, "<fraction>")}))``).
``f00`` is a uniform value in [0, 1) made from a hash of the row's position,
so the rows it keeps are scattered over the whole file, and about
``<fraction>`` of them are kept.

One run makes a new, empty cache directory, reads once to make the cache of
the state (not timed, ``build_seconds``), then reads 200 ranges at
``read_ranges.positions(seed, <rows of the state>, 60)`` with the read-ahead
``R0`` (100 rows by 50 columns) or ``R3`` (1,000 rows above and below and 50
columns left and right added, cut at the edges of the table), and writes the
time of each read (around the read) to the JSON file. The cache directory is
removed at the end. The mode says where the rows are read from (Issue #75):

- ``table``: ``LargeTableReader`` with ``copy_mode="on_sort"`` and no copy,
  so it reads the rows from the file itself (the reads of #61).
- ``copy``: ``LargeTableReader`` with ``copy_mode="on_sort"``, with the copy
  of the table (``copy_path``) in the cache directory before it is made, so
  it reads the rows from the copy. The copy is made once (not timed) in
  ``<cache parent>/copy`` and linked (``os.link``) into the cache directory
  of each run.
- ``building``: ``LargeTableReader`` with ``copy_mode="background"``, so the
  reads run while the copy is made in the background. Each read records
  whether the copy was missing when it started (``pending_before``) and
  when it ended (``pending``); the p95 of the reads that started while the
  copy was missing is the one recorded (``building_p95``). After the reads
  it waits until the copy exists, and records the seconds from making the
  reader until the last read ended and until the copy exists. It reads all
  200 ranges (no stopping).
- ``result``: the prototype of keeping the whole result (no reader): it
  writes the rows the filter keeps, every column and the row number, to one
  Parquet file (``sink_parquet``, zstd, row groups of ``COPY_ROW_GROUP``
  rows; ``build_seconds`` and ``disk_bytes``), and reads each range as one
  ``slice`` of that file, turning the cells to text as the reader does.

As ``read_view``, when the first 10 reads all take over 1 second the run
stops there and records ``stopped``, and it also stops as soon as 11 reads
have taken over 1 second: the p95 (the 190th of the 200 sorted times) is then
over 1 second whatever the other reads take.
"""

import argparse
import json
import math
import os
import platform
import shutil
import statistics
import sys
import tempfile
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import NamedTuple

import polars as pl

from awesome_datatable_large import ReadRequest, ReadResponse, View, ViewFilters
from awesome_datatable_large.reader import (
    COPY_ROW_GROUP,
    COPY_SUFFIX,
    LargeTableReader,
    _cell_texts,
)
from benchmarks.large_table.generate import DATA_DIR, data_path
from benchmarks.large_table.read_ranges import (
    READ_COLUMNS,
    READ_ROWS,
    VARIANTS,
    p95,
    positions,
)
from benchmarks.large_table.read_sorted_view import cache_bytes, pending
from benchmarks.large_table.read_view import STOP_READS, STOP_SECONDS, SURE_OVER

CACHE_PARENT = DATA_DIR / "filter_view_cache"
"""Directory under which each run makes its empty cache directory."""

COPY_DIRECTORY = "copy"
"""Directory under ``CACHE_PARENT`` that keeps the copy linked into the runs."""

FILTER_COLUMN = "f00"
"""Column whose upper bound filters the rows."""

FRACTIONS = ("0.5", "0.1", "0.01", "0.001", "0.0001")
"""Upper bounds of ``f00``: about 50%, 10%, 1%, 0.1%, and 0.01% of the rows."""

READ_AHEADS = ("R0", "R3")
"""Read-aheads measured (``read_ranges.VARIANTS``)."""

MODES = ("table", "copy", "building", "result")
"""Where the rows are read from (see the module's docstring)."""

ROW = "__row"
"""Column of the row number in the file of the whole result (``result``)."""

WAIT_INTERVAL = 0.05
"""Seconds between two looks at the copy being made."""


class Read(NamedTuple):
    """What a run keeps of one read.

    Attributes
    ----------
    total_rows : int
        Rows of the state.
    rows : tuple[int, int]
        Rows read, ``[start, end)``.
    columns : int
        Columns read.
    """

    total_rows: int
    rows: tuple[int, int]
    columns: int


def filter_view(fraction: str) -> View:
    """Return the state that keeps the rows with ``f00`` at most ``fraction``.

    Parameters
    ----------
    fraction : str
        Upper bound of ``f00``, as text.

    Returns
    -------
    View
        A range filter on ``f00`` with no lower bound, and no sort.
    """
    return View(filters=ViewFilters(ranges={FILTER_COLUMN: (None, fraction)}))


def read_once(reader: LargeTableReader, request: ReadRequest) -> Read:
    """Read a request through the reader.

    Parameters
    ----------
    reader : LargeTableReader
        The reader of the table.
    request : ReadRequest
        The ranges and the state.

    Returns
    -------
    Read
        The rows of the state, and the rows and columns read.

    Raises
    ------
    TypeError
        If the read answered that it was cancelled (nothing cancels it here).
    """
    response = reader.read(request)
    if not isinstance(response, ReadResponse):
        raise TypeError(f"read {request.seq} was cancelled")
    return Read(response.total_rows, response.rows, len(response.columns))


def kept_copy(path: Path, cache_parent: Path) -> Path:
    """Return the copy of the table kept for the ``copy`` runs, making it first if missing.

    Parameters
    ----------
    path : Path
        The Parquet file of the table.
    cache_parent : Path
        Directory of the kept copy's directory (``COPY_DIRECTORY``).

    Returns
    -------
    Path
        The copy (``copy_path`` of a reader of the file), made by a reader
        with ``copy_mode="background"`` (not timed).
    """
    directory = cache_parent / COPY_DIRECTORY
    directory.mkdir(parents=True, exist_ok=True)
    reader = LargeTableReader([path], cache_dir=directory, copy_mode="background")
    try:
        while not reader.copy_path().exists():
            time.sleep(WAIT_INTERVAL)
    finally:
        reader.close()
    return reader.copy_path()


def make_result(path: Path, fraction: str, directory: Path) -> Path:
    """Write the whole result of the filter (the ``result`` prototype).

    Parameters
    ----------
    path : Path
        The Parquet file of the table.
    fraction : str
        Upper bound of ``f00``.
    directory : Path
        Directory to write the file to.

    Returns
    -------
    Path
        ``result.parquet``: the row number (``ROW``, ``UInt32``) and every
        column of the rows kept, in the table's order.
    """
    out = directory / "result.parquet"
    (
        pl.scan_parquet(path)
        .with_row_index(ROW)
        .filter(pl.col(FILTER_COLUMN) <= float(fraction))
        .sink_parquet(out, compression="zstd", row_group_size=COPY_ROW_GROUP)
    )
    return out


def result_reader(result: Path, names: list[str]) -> Callable[[ReadRequest], Read]:
    """Return the read of the ``result`` prototype.

    Parameters
    ----------
    result : Path
        The file of the whole result (``make_result``).
    names : list[str]
        Names of the table's columns.

    Returns
    -------
    Callable[[ReadRequest], Read]
        Reads the rows of a request as one ``slice`` of the file, with
        their row numbers, and turns the cells to text (as the reader
        does), cut to the rows of the result.
    """
    lazy = pl.scan_parquet(result, parallel="none")
    total = lazy.select(pl.len()).collect().item()

    def read(request: ReadRequest) -> Read:
        start, end = min(request.rows[0], total), min(request.rows[1], total)
        wanted = names[request.columns[0] : request.columns[1]]
        frame = lazy.select(ROW, *wanted).slice(start, end - start).collect()
        frame.get_column(ROW).to_list()
        for name in wanted:
            _cell_texts(frame.get_column(name))
        return Read(total, (start, end), len(wanted))

    return read


def reader_read(reader: LargeTableReader) -> Callable[[ReadRequest], Read]:
    """Return the read of a reader (``read_once``).

    Parameters
    ----------
    reader : LargeTableReader
        The reader of the table.

    Returns
    -------
    Callable[[ReadRequest], Read]
        ``read_once`` of the reader.
    """
    return lambda request: read_once(reader, request)


def read_ranges(
    read: Callable[[ReadRequest], Read],
    reader: LargeTableReader | None,
    request: tuple[str, str, int, int, int],
    *,
    stop: bool,
) -> tuple[list[dict[str, object]], bool]:
    """Read the 200 ranges of a run and time each read.

    Parameters
    ----------
    read : Callable[[ReadRequest], Read]
        The read of the run.
    reader : LargeTableReader or None
        The reader whose copy is being made in the background, to record
        whether it was missing around each read (``building``); ``None``
        otherwise.
    request : tuple[str, str, int, int, int]
        The fraction, the read-ahead, the seed, the rows of the state, and
        the columns of the table.
    stop : bool
        Stop early when the p95 is surely over 1 second.

    Returns
    -------
    tuple[list[dict[str, object]], bool]
        Each read (and ``pending_before`` and ``pending`` with a reader),
        and whether it stopped early.
    """
    fraction, variant, seed, view_rows, total_columns = request
    ahead = VARIANTS[variant]
    assert ahead is not None
    view = filter_view(fraction)
    reads: list[dict[str, object]] = []
    for seq, (row, column) in enumerate(positions(seed, view_rows, total_columns), 1):
        ranges = ReadRequest(
            seq=seq,
            rows=(max(0, row - ahead.rows), min(view_rows, row + READ_ROWS + ahead.rows)),
            columns=(
                max(0, column - ahead.columns),
                min(total_columns, column + READ_COLUMNS + ahead.columns),
            ),
            view=view,
        )
        before = pending(reader) if reader is not None else 0
        start = time.perf_counter()
        response = read(ranges)
        seconds = time.perf_counter() - start
        record: dict[str, object] = {
            "row": row,
            "column": column,
            "seconds": seconds,
            "shape": [response.rows[1] - response.rows[0], response.columns],
        }
        if reader is not None:
            record["pending_before"] = before
            record["pending"] = pending(reader)
        reads.append(record)
        over = sum(float(done["seconds"]) > STOP_SECONDS for done in reads)
        if stop and ((len(reads) == STOP_READS and over == STOP_READS) or over == SURE_OVER):
            return reads, True
    return reads, False


def wait_for_copy(
    reader: LargeTableReader, reads: list[dict[str, object]], made: float
) -> dict[str, object]:
    """Wait until the copy made in the background exists (``building``).

    Parameters
    ----------
    reader : LargeTableReader
        The reader making the copy.
    reads : list[dict[str, object]]
        The reads of the run (``read_ranges`` with the reader).
    made : float
        ``time.perf_counter()`` when the reader was made.

    Returns
    -------
    dict[str, object]
        ``reads_end_seconds`` and ``copy_seconds`` (from making the reader),
        ``building_reads`` (the reads that started while the copy was
        missing), and ``building_p95`` (their ``ceil(0.95 x n)``-th time, or
        ``None`` without one).
    """
    reads_end = time.perf_counter() - made
    while pending(reader):
        time.sleep(WAIT_INTERVAL)
    during = sorted(float(read["seconds"]) for read in reads if read["pending_before"])
    return {
        "reads_end_seconds": reads_end,
        "copy_seconds": time.perf_counter() - made,
        "building_reads": len(during),
        "building_p95": during[math.ceil(0.95 * len(during)) - 1] if during else None,
    }


def run(
    mode: str,
    fraction: str,
    variant: str,
    seed: int,
    path: Path,
    cache_parent: Path = CACHE_PARENT,
    *,
    all_reads: bool = False,
) -> dict[str, object]:
    """Make the cache (or the result), read the 200 ranges, and return the record.

    Parameters
    ----------
    mode : str
        One of ``MODES``.
    fraction : str
        Upper bound of ``f00`` (one of ``FRACTIONS``).
    variant : str
        ``"R0"`` or ``"R3"``.
    seed : int
        Seed of the positions.
    path : Path
        The Parquet file of the table.
    cache_parent : Path
        Directory under which the empty cache directory of the run is made.
    all_reads : bool
        Read all 200 ranges without stopping early, to know the p95 itself
        (always so in ``building``).

    Returns
    -------
    dict[str, object]
        The conditions, the rows of the state, the seconds that the first
        read (which makes the cache) or the making of the result took, the
        bytes of the files in the cache directory after it (``disk_bytes``
        without the copy of the table), each read, p50, p95, and max
        (``None`` when stopped), and ``stopped``. In ``building``, also
        ``wait_for_copy``'s values.
    """
    cache_parent.mkdir(parents=True, exist_ok=True)
    copy = kept_copy(path, cache_parent) if mode == "copy" else None
    building = mode == "building"
    extra: dict[str, object] = {}
    directory = Path(tempfile.mkdtemp(dir=cache_parent))
    reader: LargeTableReader | None = None
    try:
        made = time.perf_counter()
        if mode == "result":
            names = list(pl.scan_parquet(path).collect_schema())
            total_rows = pl.scan_parquet(path).select(pl.len()).collect().item()
            total_columns = len(names)
            start = time.perf_counter()
            read = result_reader(make_result(path, fraction, directory), names)
        else:
            if copy is not None:
                os.link(copy, directory / copy.name)
            reader = LargeTableReader(
                [path],
                cache_dir=directory,
                copy_mode="background" if building else "on_sort",
            )
            if copy is not None:
                assert reader.copy_path() == directory / copy.name
            info = reader.info()
            total_rows, total_columns = info.total_rows, info.total_columns
            start = time.perf_counter()
            read = reader_read(reader)
        first = read(
            ReadRequest(
                seq=0, rows=(0, READ_ROWS), columns=(0, READ_COLUMNS), view=filter_view(fraction)
            )
        )
        build_seconds = time.perf_counter() - start
        files = cache_bytes(directory)
        view_rows = first.total_rows
        reads, stopped = read_ranges(
            read,
            reader if building else None,
            (fraction, variant, seed, view_rows, total_columns),
            stop=not (all_reads or building),
        )
        if building and reader is not None:
            extra = wait_for_copy(reader, reads, made)
    finally:
        if reader is not None:
            reader.close()
        shutil.rmtree(directory, ignore_errors=True)
    times = [float(record["seconds"]) for record in reads]
    return {
        "mode": mode,
        "fraction": fraction,
        "variant": variant,
        "seed": seed,
        "path": str(path),
        "total_rows": total_rows,
        "view_rows": view_rows,
        "build_seconds": build_seconds,
        "files": files,
        "disk_bytes": sum(
            size for name, size in files.items() if not name.endswith(COPY_SUFFIX)
        ),
        "python": platform.python_version(),
        "polars": pl.__version__,
        "stopped": stopped,
        "p50": None if stopped else statistics.median(times),
        "p95": None if stopped else p95(times),
        "max": max(times),
        **extra,
        "reads": reads,
    }


def main(argv: Sequence[str] | None = None) -> int:
    """Run one measurement and write its JSON file.

    Parameters
    ----------
    argv : Sequence[str] | None
        Command-line arguments; ``None`` reads ``sys.argv``.

    Returns
    -------
    int
        Exit status 0.
    """
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--mode", choices=MODES, required=True)
    parser.add_argument("--fraction", choices=FRACTIONS, required=True)
    parser.add_argument("--variant", choices=READ_AHEADS, required=True)
    parser.add_argument("--seed", type=int, choices=[1, 2, 3], required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--cache-parent", type=Path, default=CACHE_PARENT)
    parser.add_argument(
        "--all-reads", action="store_true", help="read all 200 ranges without stopping early"
    )
    parser.add_argument(
        "--file", type=Path, help="Parquet file to read instead of the generated one"
    )
    args = parser.parse_args(argv)
    path = args.file if args.file is not None else data_path("tall")
    record = run(
        args.mode,
        args.fraction,
        args.variant,
        args.seed,
        path,
        args.cache_parent,
        all_reads=args.all_reads,
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(record, indent=2))
    if record["stopped"]:
        summary = (
            f"stopped after {len(record['reads'])} reads, p95 over 1 s "
            f"(max {record['max']:.3f} s)"
        )
    else:
        summary = (
            f"p50 {record['p50'] * 1000:.1f} ms, p95 {record['p95'] * 1000:.1f} ms, "
            f"max {record['max'] * 1000:.1f} ms"
        )
    if record.get("building_p95") is not None:
        summary += (
            f", {record['building_reads']} reads while the copy was made "
            f"(p95 {record['building_p95'] * 1000:.1f} ms), copy at {record['copy_seconds']:.1f} s"
        )
    print(
        f"{args.mode} f00 <= {args.fraction} ({record['view_rows']} rows) {args.variant} "
        f"seed {args.seed}: {summary}",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())

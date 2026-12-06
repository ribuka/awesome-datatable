"""Read random ranges of a sorted or filtered view by row numbers and time each read.

Run ``uv run -m benchmarks.large_table.read_view --state a --method M2
--variant R3 --seed 1 --out tmp/large_table/results/view_a_M2_R3_seed1.json``.
One run makes the cache of the state's row numbers if it is missing (the
cache form A of ``docs/spec.md``: ``with_row_index`` ... ``sink_parquet``
with zstd), opens the file, reads 200 ranges, and writes the time of each
read to the JSON file. The states are:

- ``a``: sorted by ``f00`` ascending (the rows are scattered over the file).
- ``b``: filtered by ``f00 < 0.5`` (the row numbers ascend; about half).

A read takes the row numbers of the range from the cache
(``pl.scan_parquet(<cache>).slice(start, n)``) and the cells of those rows
from the table, in the order of the row numbers. The methods are:

- M1: ``lazy.with_row_index(<row>).filter(pl.col(<row>).is_in(<rows>))``,
  then put back in the order of the row numbers.
- M2: split the sorted row numbers into runs of consecutive rows, read each
  run with ``lazy.select(<columns>).slice(start, n)`` (``pl.collect_all`` of
  the runs), concatenate them, then put back in order. ``pl.concat`` of the
  lazy runs is not used: with polars 2.0.0 its ``collect()`` on the tall data
  stops with ``query aborted, raise POLARS_OOC_DISK_BUDGET_MB``.
- M3: as M2, but runs less than ``GAP`` rows apart are read as one slice
  (the rows not asked for are dropped by their row numbers), and each slice
  is collected on its own in a pool of ``os.cpu_count()`` threads.

The time of a read runs from reading the row numbers of the cache until the
frame is in the order of the row numbers. When the first 10 reads all take
over 1 second, the run stops there and records ``stopped``. It also stops
as soon as 11 reads have taken over 1 second: the p95 (the 190th of the 200
sorted times) is then over 1 second whatever the other reads take.
"""

import argparse
import json
import os
import platform
import statistics
import sys
import time
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import polars as pl

from benchmarks.large_table.generate import DATA_DIR, data_path
from benchmarks.large_table.read_ranges import (
    READ_COLUMNS,
    READ_ROWS,
    READS,
    VARIANTS,
    p95,
    positions,
)

CACHE_DIR = DATA_DIR / "view_cache"
"""Directory of the caches of the two states (``tmp/`` is ignored by git)."""

ROW = "__row__"
"""Name of the row number column."""

GAP = 1_024
"""Rows between two runs that M3 still reads as one slice."""

STOP_READS = 10
"""Reads after which a run stops when every one took over ``STOP_SECONDS``."""

STOP_SECONDS = 1.0

SURE_OVER = READS - 189
"""Reads over ``STOP_SECONDS`` that make the p95 (the 190th time) over it."""
"""Time of a read over which the first reads stop the run."""

STATES = ("a", "b")
METHODS = ("M1", "M2", "M3")
READ_AHEADS = ("R0", "R1", "R2", "R3")


def state_query(lazy: pl.LazyFrame, state: str) -> pl.LazyFrame:
    """Return the query of the row numbers of a state (cache form A).

    Parameters
    ----------
    lazy : pl.LazyFrame
        ``pl.scan_parquet`` of the table.
    state : str
        ``"a"`` (sort by ``f00``) or ``"b"`` (filter ``f00 < 0.5``).

    Returns
    -------
    pl.LazyFrame
        One ``UInt32`` column ``ROW``.
    """
    numbered = lazy.select("f00").with_row_index(ROW)
    if state == "a":
        numbered = numbered.sort("f00", maintain_order=True, nulls_last=True)
    else:
        numbered = numbered.filter(pl.col("f00") < 0.5)
    return numbered.select(pl.col(ROW).cast(pl.UInt32))


def ensure_cache(lazy: pl.LazyFrame, state: str, cache_dir: Path = CACHE_DIR) -> tuple[Path, float]:
    """Make the cache of a state's row numbers unless it exists.

    Parameters
    ----------
    lazy : pl.LazyFrame
        ``pl.scan_parquet`` of the table.
    state : str
        ``"a"`` or ``"b"``.
    cache_dir : Path
        Directory of the caches.

    Returns
    -------
    tuple[Path, float]
        The cache file and the seconds it took to make (0 when it existed).
    """
    path = cache_dir / f"{state}.parquet"
    if path.exists():
        return path, 0.0
    cache_dir.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    start = time.perf_counter()
    state_query(lazy, state).sink_parquet(temporary, compression="zstd")
    seconds = time.perf_counter() - start
    temporary.replace(path)
    return path, seconds


def runs(rows: Sequence[int], gap: int) -> list[tuple[int, int]]:
    """Split sorted row numbers into slices.

    Parameters
    ----------
    rows : Sequence[int]
        Row numbers in ascending order.
    gap : int
        Largest number of rows between two row numbers still read as one
        slice; 1 keeps only consecutive rows together.

    Returns
    -------
    list[tuple[int, int]]
        ``(start, length)`` of each slice, in order.
    """
    slices: list[tuple[int, int]] = []
    for row in rows:
        if slices and row - (slices[-1][0] + slices[-1][1]) < gap:
            start, _ = slices[-1]
            slices[-1] = (start, row - start + 1)
        else:
            slices.append((row, 1))
    return slices


def in_order(found: pl.DataFrame, rows: pl.Series) -> pl.DataFrame:
    """Put the rows read back in the order of the row numbers asked for.

    Parameters
    ----------
    found : pl.DataFrame
        The rows read, with their row numbers in ``ROW``.
    rows : pl.Series
        The row numbers asked for, in the order of the view.

    Returns
    -------
    pl.DataFrame
        The cells, one row per row number, without ``ROW``.
    """
    order = pl.DataFrame({ROW: rows.cast(pl.UInt64)})
    return order.join(
        found.with_columns(pl.col(ROW).cast(pl.UInt64)), on=ROW, how="left", maintain_order="left"
    ).drop(ROW)


def read_m1(lazy: pl.LazyFrame, names: list[str], rows: pl.Series) -> pl.DataFrame:
    """Read rows by their numbers with a filter on the row index (M1).

    Parameters
    ----------
    lazy : pl.LazyFrame
        ``pl.scan_parquet`` of the table.
    names : list[str]
        Columns to read.
    rows : pl.Series
        Row numbers in the order of the view.

    Returns
    -------
    pl.DataFrame
        The cells in the order of ``rows``.
    """
    found = (
        lazy.with_row_index(ROW)
        .filter(pl.col(ROW).is_in(rows.cast(pl.UInt32).implode()))
        .select(ROW, *names)
        .collect()
    )
    return in_order(found, rows)


_POOL = ThreadPoolExecutor(os.cpu_count() or 1)
"""Threads that collect the slices of M3."""


def _read_slices(
    lazy: pl.LazyFrame, names: list[str], rows: pl.Series, gap: int, *, threads: bool
) -> pl.DataFrame:
    """Read rows by their numbers as slices of the table (M2 and M3).

    Parameters
    ----------
    lazy : pl.LazyFrame
        ``pl.scan_parquet`` of the table.
    names : list[str]
        Columns to read.
    rows : pl.Series
        Row numbers in the order of the view.
    gap : int
        See ``runs``.
    threads : bool
        Collect each slice on its own in ``_POOL`` instead of with
        ``pl.collect_all``.

    Returns
    -------
    pl.DataFrame
        The cells in the order of ``rows``.
    """
    ordered = rows.sort()
    parts = [
        lazy.select(names).slice(start, length).with_row_index(ROW, offset=start)
        for start, length in runs(ordered.to_list(), gap)
    ]
    if threads:
        frames = list(_POOL.map(pl.LazyFrame.collect, parts))
    else:
        frames = pl.collect_all(parts)
    found = pl.concat(frames)
    if gap > 1:
        found = found.filter(pl.col(ROW).is_in(ordered.cast(pl.UInt32).implode()))
    return in_order(found, rows)


def read_m2(lazy: pl.LazyFrame, names: list[str], rows: pl.Series) -> pl.DataFrame:
    """Read the runs of consecutive rows as slices with ``collect_all`` (M2).

    Parameters
    ----------
    lazy : pl.LazyFrame
        ``pl.scan_parquet`` of the table.
    names : list[str]
        Columns to read.
    rows : pl.Series
        Row numbers in the order of the view.

    Returns
    -------
    pl.DataFrame
        The cells in the order of ``rows``.
    """
    return _read_slices(lazy, names, rows, 1, threads=False)


def read_m3(lazy: pl.LazyFrame, names: list[str], rows: pl.Series) -> pl.DataFrame:
    """Read rows less than ``GAP`` apart as one slice, each in a thread (M3).

    Parameters
    ----------
    lazy : pl.LazyFrame
        ``pl.scan_parquet`` of the table.
    names : list[str]
        Columns to read.
    rows : pl.Series
        Row numbers in the order of the view.

    Returns
    -------
    pl.DataFrame
        The cells in the order of ``rows``.
    """
    return _read_slices(lazy, names, rows, GAP, threads=True)


READERS: dict[str, Callable[[pl.LazyFrame, list[str], pl.Series], pl.DataFrame]] = {
    "M1": read_m1,
    "M2": read_m2,
    "M3": read_m3,
}


def run(
    state: str,
    method: str,
    variant: str,
    seed: int,
    path: Path,
    cache_dir: Path,
    *,
    all_reads: bool = False,
) -> dict[str, object]:
    """Open the file and the cache, read the 200 ranges, and return the record.

    Parameters
    ----------
    state : str
        ``"a"`` or ``"b"``.
    method : str
        ``"M1"``-``"M3"``.
    variant : str
        ``"R0"``-``"R3"``.
    seed : int
        Seed of the positions.
    path : Path
        The Parquet file of the table.
    cache_dir : Path
        Directory of the caches.
    all_reads : bool
        Read all 200 ranges without stopping early, to know the p95 itself.

    Returns
    -------
    dict[str, object]
        The conditions, each read, p50, p95, and max (``None`` when stopped),
        and ``stopped``.
    """
    lazy = pl.scan_parquet(path)
    names = lazy.collect_schema().names()
    cache, build_seconds = ensure_cache(lazy, state, cache_dir)
    numbers = pl.scan_parquet(cache)
    view_rows = numbers.select(pl.len()).collect().item()
    ahead = VARIANTS[variant]
    assert ahead is not None
    reader = READERS[method]
    reads = []
    stopped = False
    for row, column in positions(seed, view_rows, len(names)):
        first_row = max(0, row - ahead.rows)
        stop_row = min(view_rows, row + READ_ROWS + ahead.rows)
        first_column = max(0, column - ahead.columns)
        stop_column = min(len(names), column + READ_COLUMNS + ahead.columns)
        start = time.perf_counter()
        rows = numbers.slice(first_row, stop_row - first_row).collect().to_series()
        frame = reader(lazy, names[first_column:stop_column], rows)
        seconds = time.perf_counter() - start
        reads.append(
            {"row": row, "column": column, "seconds": seconds, "shape": list(frame.shape)}
        )
        over = sum(read["seconds"] > STOP_SECONDS for read in reads)
        if not all_reads and (
            (len(reads) == STOP_READS and over == STOP_READS) or over == SURE_OVER
        ):
            stopped = True
            break
    times = [read["seconds"] for read in reads]
    return {
        "state": state,
        "method": method,
        "variant": variant,
        "seed": seed,
        "path": str(path),
        "view_rows": view_rows,
        "build_seconds": build_seconds,
        "python": platform.python_version(),
        "polars": pl.__version__,
        "stopped": stopped,
        "p50": None if stopped else statistics.median(times),
        "p95": None if stopped else p95(times),
        "max": max(times),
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
    parser.add_argument("--state", choices=STATES, required=True)
    parser.add_argument("--method", choices=METHODS, required=True)
    parser.add_argument("--variant", choices=READ_AHEADS, required=True)
    parser.add_argument("--seed", type=int, choices=[1, 2, 3], required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--cache-dir", type=Path, default=CACHE_DIR)
    parser.add_argument(
        "--all-reads", action="store_true", help="read all 200 ranges without stopping early"
    )
    parser.add_argument(
        "--file", type=Path, help="Parquet file to read instead of the generated one"
    )
    args = parser.parse_args(argv)
    path = args.file if args.file is not None else data_path("tall")
    record = run(
        args.state,
        args.method,
        args.variant,
        args.seed,
        path,
        args.cache_dir,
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
    print(f"{args.state} {args.method} {args.variant} seed {args.seed}: {summary}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())

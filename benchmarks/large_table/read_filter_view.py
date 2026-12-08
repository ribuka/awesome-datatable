"""Read random ranges of a filtered view through ``LargeTableReader.read`` and time each read.

Run ``uv run -m benchmarks.large_table.read_filter_view --fraction 0.01
--variant R3 --seed 1 --out
tmp/large_table/results/filter_view_0.01_R3_seed1.json`` after
``uv run -m benchmarks.large_table.generate --data tall``.

The state is the range filter ``f00 <= <fraction>`` with no sort
(``View(filters=ViewFilters(ranges={"f00": (None, "<fraction>")}))``).
``f00`` is a uniform value in [0, 1) made from a hash of the row's position,
so the rows it keeps are scattered over the whole file, and about
``<fraction>`` of them are kept.

One run makes one ``LargeTableReader`` of the file with a new, empty cache
directory, reads once to make the cache of the state (not timed), then reads
200 ranges at ``read_ranges.positions(seed, <rows of the state>, 60)`` with
the read-ahead ``R0`` (100 rows by 50 columns) or ``R3`` (1,000 rows above
and below and 50 columns left and right added, cut at the edges of the
table), and writes the time of each read (around the call of ``read``) to
the JSON file. The cache directory is removed at the end.

As ``read_view``, when the first 10 reads all take over 1 second the run
stops there and records ``stopped``, and it also stops as soon as 11 reads
have taken over 1 second: the p95 (the 190th of the 200 sorted times) is then
over 1 second whatever the other reads take.
"""

import argparse
import json
import platform
import statistics
import sys
import tempfile
import time
from collections.abc import Sequence
from pathlib import Path

import polars as pl

from awesome_datatable_large import ReadRequest, ReadResponse, View, ViewFilters
from awesome_datatable_large.reader import LargeTableReader
from benchmarks.large_table.generate import DATA_DIR, data_path
from benchmarks.large_table.read_ranges import (
    READ_COLUMNS,
    READ_ROWS,
    VARIANTS,
    p95,
    positions,
)
from benchmarks.large_table.read_view import STOP_READS, STOP_SECONDS, SURE_OVER

CACHE_PARENT = DATA_DIR / "filter_view_cache"
"""Directory under which each run makes its empty cache directory."""

FILTER_COLUMN = "f00"
"""Column whose upper bound filters the rows."""

FRACTIONS = ("0.5", "0.1", "0.01", "0.001", "0.0001")
"""Upper bounds of ``f00``: about 50%, 10%, 1%, 0.1%, and 0.01% of the rows."""

READ_AHEADS = ("R0", "R3")
"""Read-aheads measured (``read_ranges.VARIANTS``)."""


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


def read_once(reader: LargeTableReader, request: ReadRequest) -> ReadResponse:
    """Read a request and return its response.

    Parameters
    ----------
    reader : LargeTableReader
        The reader of the table.
    request : ReadRequest
        The ranges and the state.

    Returns
    -------
    ReadResponse
        The cells.

    Raises
    ------
    TypeError
        If the read answered that it was cancelled (nothing cancels it here).
    """
    response = reader.read(request)
    if not isinstance(response, ReadResponse):
        raise TypeError(f"read {request.seq} was cancelled")
    return response


def run(
    fraction: str,
    variant: str,
    seed: int,
    path: Path,
    cache_parent: Path = CACHE_PARENT,
    *,
    all_reads: bool = False,
) -> dict[str, object]:
    """Make the reader and the cache, read the 200 ranges, and return the record.

    Parameters
    ----------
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
        Read all 200 ranges without stopping early, to know the p95 itself.

    Returns
    -------
    dict[str, object]
        The conditions, the rows of the state, the seconds that the first
        read (which makes the cache) took, each read, p50, p95, and max
        (``None`` when stopped), and ``stopped``.
    """
    ahead = VARIANTS[variant]
    assert ahead is not None
    view = filter_view(fraction)
    cache_parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=cache_parent) as cache_dir:
        reader = LargeTableReader([path], cache_dir=cache_dir)
        info = reader.info()
        total_columns = info.total_columns
        start = time.perf_counter()
        first = read_once(
            reader, ReadRequest(seq=0, rows=(0, READ_ROWS), columns=(0, READ_COLUMNS), view=view)
        )
        build_seconds = time.perf_counter() - start
        view_rows = first.total_rows
        reads = []
        stopped = False
        for seq, (row, column) in enumerate(positions(seed, view_rows, total_columns), 1):
            request = ReadRequest(
                seq=seq,
                rows=(max(0, row - ahead.rows), min(view_rows, row + READ_ROWS + ahead.rows)),
                columns=(
                    max(0, column - ahead.columns),
                    min(total_columns, column + READ_COLUMNS + ahead.columns),
                ),
                view=view,
            )
            start = time.perf_counter()
            response = read_once(reader, request)
            seconds = time.perf_counter() - start
            shape = [response.rows[1] - response.rows[0], len(response.columns)]
            reads.append({"row": row, "column": column, "seconds": seconds, "shape": shape})
            over = sum(read["seconds"] > STOP_SECONDS for read in reads)
            if not all_reads and (
                (len(reads) == STOP_READS and over == STOP_READS) or over == SURE_OVER
            ):
                stopped = True
                break
    times = [read["seconds"] for read in reads]
    return {
        "fraction": fraction,
        "variant": variant,
        "seed": seed,
        "path": str(path),
        "total_rows": info.total_rows,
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
    print(
        f"f00 <= {args.fraction} ({record['view_rows']} rows) {args.variant} seed {args.seed}: "
        f"{summary}",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())

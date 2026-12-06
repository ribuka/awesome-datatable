"""Read random 100-row x 50-column ranges of a Parquet file and time each read.

Run ``uv run -m benchmarks.large_table.read_ranges --data tall --variant R0
--seed 1 --out tmp/large_table/results/tall_R0_seed1.json``.
One run opens the file, times the opening, reads 200 ranges, and writes the
time of each read to the JSON file. The variants are those of the reading API
in ``docs/spec.md``:

- R0-R3 read the range and its read-ahead with
  ``lazy.select(<columns>).slice(start, length).collect()``.
- B reads every block (262,144 rows x 50 columns, aligned) that holds the
  range with ``lazy.select(<columns of the block>).slice(<first row>, 262144)``,
  joins them, and cuts out the range. No block is kept between reads.
"""

import argparse
import json
import platform
import random
import statistics
import sys
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import polars as pl

from benchmarks.large_table.generate import ROW_GROUP_SIZE, data_path

READ_ROWS = 100
READ_COLUMNS = 50
READS = 200
BLOCK_ROWS = ROW_GROUP_SIZE
BLOCK_COLUMNS = 50


@dataclass(frozen=True)
class ReadAhead:
    """Rows and columns read on each side of the visible range.

    Attributes
    ----------
    rows : int
        Rows read above and below.
    columns : int
        Columns read on the left and on the right.
    """

    rows: int
    columns: int


VARIANTS: dict[str, ReadAhead | None] = {
    "R0": ReadAhead(0, 0),
    "R1": ReadAhead(100, 0),
    "R2": ReadAhead(100, 50),
    "R3": ReadAhead(1_000, 50),
    "B": None,
}
"""Read-ahead of the range variants; ``None`` is the block variant B."""


def positions(seed: int, rows: int, columns: int) -> list[tuple[int, int]]:
    """Return the first row and first column of each of the 200 reads.

    Parameters
    ----------
    seed : int
        Seed of ``random.Random``; the same seed gives the same positions for
        every variant.
    rows : int
        Rows of the table.
    columns : int
        Columns of the table.

    Returns
    -------
    list[tuple[int, int]]
        ``(row, column)`` drawn uniformly from ``[0, rows - 100]`` and
        ``[0, columns - 50]``.
    """
    rng = random.Random(seed)
    return [
        (rng.randint(0, rows - READ_ROWS), rng.randint(0, columns - READ_COLUMNS))
        for _ in range(READS)
    ]


def read_range(
    lazy: pl.LazyFrame, names: list[str], rows: int, row: int, column: int, ahead: ReadAhead
) -> tuple[pl.DataFrame, float]:
    """Read the range with its read-ahead, cut at the edges of the table.

    Parameters
    ----------
    lazy : pl.LazyFrame
        ``pl.scan_parquet`` of the file, made once when it was opened.
    names : list[str]
        Column names of the table.
    rows : int
        Rows of the table.
    row : int
        First row of the visible range.
    column : int
        First column of the visible range.
    ahead : ReadAhead
        Read-ahead on each side.

    Returns
    -------
    tuple[pl.DataFrame, float]
        The frame read and the seconds of ``collect()``.
    """
    first_row = max(0, row - ahead.rows)
    stop_row = min(rows, row + READ_ROWS + ahead.rows)
    first_column = max(0, column - ahead.columns)
    stop_column = min(len(names), column + READ_COLUMNS + ahead.columns)
    query = lazy.select(names[first_column:stop_column]).slice(
        first_row, stop_row - first_row
    )
    start = time.perf_counter()
    frame = query.collect()
    return frame, time.perf_counter() - start


def read_blocks(
    lazy: pl.LazyFrame, names: list[str], row: int, column: int
) -> tuple[pl.DataFrame, float, int]:
    """Read the aligned blocks that hold the range and cut out the range.

    Parameters
    ----------
    lazy : pl.LazyFrame
        ``pl.scan_parquet`` of the file, made once when it was opened.
    names : list[str]
        Column names of the table.
    row : int
        First row of the range.
    column : int
        First column of the range.

    Returns
    -------
    tuple[pl.DataFrame, float, int]
        The 100-row x 50-column frame, the seconds from the first
        ``collect()`` until it is cut out, and the number of blocks read.
    """
    row_blocks = range(row // BLOCK_ROWS, (row + READ_ROWS - 1) // BLOCK_ROWS + 1)
    column_blocks = range(
        column // BLOCK_COLUMNS, (column + READ_COLUMNS - 1) // BLOCK_COLUMNS + 1
    )
    start = time.perf_counter()
    stripes = []
    for column_block in column_blocks:
        block_names = names[column_block * BLOCK_COLUMNS : (column_block + 1) * BLOCK_COLUMNS]
        blocks = [
            lazy.select(block_names).slice(row_block * BLOCK_ROWS, BLOCK_ROWS).collect()
            for row_block in row_blocks
        ]
        stripes.append(pl.concat(blocks, how="vertical"))
    joined = pl.concat(stripes, how="horizontal")
    first_row = row - row_blocks.start * BLOCK_ROWS
    first_column = column - column_blocks.start * BLOCK_COLUMNS
    frame = joined.slice(first_row, READ_ROWS)[:, first_column : first_column + READ_COLUMNS]
    return frame, time.perf_counter() - start, len(row_blocks) * len(column_blocks)


def p95(seconds: Sequence[float]) -> float:
    """Return the 95th percentile as the measurements define it.

    Parameters
    ----------
    seconds : Sequence[float]
        The 200 read times.

    Returns
    -------
    float
        The 190th value (counted from 1) of the sorted times.
    """
    return sorted(seconds)[189]


def run(data: str, variant: str, seed: int, path: Path) -> dict[str, object]:
    """Open the file, read the 200 ranges, and return the record.

    Parameters
    ----------
    data : str
        ``"tall"`` or ``"wide"``.
    variant : str
        ``"R0"``-``"R3"`` or ``"B"``.
    seed : int
        Seed of the positions.
    path : Path
        The Parquet file.

    Returns
    -------
    dict[str, object]
        The conditions, the opening time, each read, and p50, p95, and max.
    """
    start = time.perf_counter()
    lazy = pl.scan_parquet(path)
    names = lazy.collect_schema().names()
    rows = lazy.select(pl.len()).collect().item()
    open_seconds = time.perf_counter() - start
    ahead = VARIANTS[variant]
    reads = []
    for row, column in positions(seed, rows, len(names)):
        if ahead is None:
            frame, seconds, blocks = read_blocks(lazy, names, row, column)
        else:
            frame, seconds = read_range(lazy, names, rows, row, column, ahead)
            blocks = 0
        reads.append(
            {
                "row": row,
                "column": column,
                "seconds": seconds,
                "shape": list(frame.shape),
                "blocks": blocks,
            }
        )
    times = [read["seconds"] for read in reads]
    return {
        "data": data,
        "variant": variant,
        "seed": seed,
        "path": str(path),
        "rows": rows,
        "columns": len(names),
        "python": platform.python_version(),
        "polars": pl.__version__,
        "open_seconds": open_seconds,
        "p50": statistics.median(times),
        "p95": p95(times),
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
    parser.add_argument("--data", choices=["tall", "wide"], required=True)
    parser.add_argument("--variant", choices=list(VARIANTS), required=True)
    parser.add_argument("--seed", type=int, choices=[1, 2, 3], required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--file", type=Path, help="Parquet file to read instead of the generated one"
    )
    args = parser.parse_args(argv)
    path = args.file if args.file is not None else data_path(args.data)
    record = run(args.data, args.variant, args.seed, path)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(record, indent=2))
    print(
        f"{args.data} {args.variant} seed {args.seed}: open {record['open_seconds']:.3f} s, "
        f"p50 {record['p50'] * 1000:.1f} ms, p95 {record['p95'] * 1000:.1f} ms, "
        f"max {record['max'] * 1000:.1f} ms"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())

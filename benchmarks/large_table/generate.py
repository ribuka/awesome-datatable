"""Generate the tall and the wide Parquet files of the large-table measurements.

Run ``uv run -m benchmarks.large_table.generate`` to write
``tmp/large_table/tall.parquet`` (100,000,000 rows x 60 columns) and
``tmp/large_table/wide.parquet`` (10,000 rows x 100,000 columns).
A file that already exists is kept unless ``--force`` is given.
``--check`` compares the schema and the shape of the written files with the
measurement conditions in ``docs/spec.md``.

The values come from ``pl.int_range(...).hash(seed=<seed of the column>)``
only, so the files are the same on every run of the same polars version and
no NumPy is needed.
"""

import argparse
import json
import sys
import time
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import polars as pl

DATA_DIR = Path(__file__).resolve().parents[2] / "tmp" / "large_table"
"""Directory of the generated files (``tmp/`` is ignored by git)."""

ROW_GROUP_SIZE = 512**2
"""Rows per row group: the default of ``DataFrame.write_parquet`` in polars."""

TALL_ROWS = 100_000_000
WIDE_ROWS = 10_000
WIDE_COLUMNS = 100_000

_START_US = 1_577_836_800_000_000
"""2020-01-01 00:00:00 in microseconds since the epoch."""

_SPAN_US = 1_767_225_600_000_000 - _START_US
"""Microseconds from 2020-01-01 to 2026-01-01."""

_INDEX = "_i"


@dataclass(frozen=True)
class Expected:
    """Shape and column types that a generated file must have.

    Attributes
    ----------
    rows : int
        Number of rows.
    columns : list[str]
        Column names in order.
    dtypes : dict[str, int]
        Number of columns per dtype name (``str(dtype)`` without the time unit).
    """

    rows: int
    columns: list[str]
    dtypes: dict[str, int]


def tall_column_names() -> list[str]:
    """Return the 60 column names of the tall file in order.

    Returns
    -------
    list[str]
        ``i00``-``i09``, ``f00``-``f29``, ``s00``-``s09``, ``t00``-``t04``,
        ``b00``-``b04``.
    """
    counts = (("i", 10), ("f", 30), ("s", 10), ("t", 5), ("b", 5))
    return [f"{prefix}{k:02d}" for prefix, n in counts for k in range(n)]


def wide_column_names(columns: int = WIDE_COLUMNS) -> list[str]:
    """Return the column names of the wide file in order.

    Parameters
    ----------
    columns : int
        Number of columns.

    Returns
    -------
    list[str]
        ``c000000``, ``c000001``, ...
    """
    return [f"c{k:06d}" for k in range(columns)]


def _unit_float(seed: int) -> pl.Expr:
    """Return a float64 in ``[0, 1)`` made from the hash of the row index.

    Parameters
    ----------
    seed : int
        Seed of the hash; each column has its own.

    Returns
    -------
    pl.Expr
        The expression (53 high bits of the hash divided by 2**53).
    """
    return (pl.col(_INDEX).hash(seed=seed) // 2048).cast(pl.Float64) / 2.0**53


def _tall_value(name: str, seed: int) -> pl.Expr:
    """Return the expression of one column of the tall file.

    Parameters
    ----------
    name : str
        Column name; its first letter selects the dtype.
    seed : int
        Seed of the hash of the column.

    Returns
    -------
    pl.Expr
        The column, aliased to ``name``.
    """
    h = pl.col(_INDEX).hash(seed=seed)
    kind = name[0]
    if kind == "i":
        expr = (h % 1_000_000).cast(pl.Int64)
    elif kind == "f":
        expr = _unit_float(seed)
    elif kind == "s":
        expr = pl.format("v{}", (h % 20).cast(pl.String).str.zfill(2))
    elif kind == "t":
        expr = (pl.lit(_START_US) + (h % _SPAN_US).cast(pl.Int64)).cast(
            pl.Datetime("us")
        )
    else:
        expr = (h % 2) == 1
    return expr.alias(name)


def tall_frame(rows: int = TALL_ROWS) -> pl.LazyFrame:
    """Return the tall table as a lazy frame that can be streamed to a file.

    Parameters
    ----------
    rows : int
        Number of rows.

    Returns
    -------
    pl.LazyFrame
        ``rows`` rows x 60 columns without missing values.

    Notes
    -----
    The rows are made in chunks of 10 row groups that are concatenated in
    order. One ``pl.int_range`` over all rows makes the peak memory of the
    sink grow with the rows (6.0 GiB at 30,000,000 rows); the chunks keep it
    flat (3.4 GiB). The values do not depend on the chunks.
    """
    names = tall_column_names()
    step = 10 * ROW_GROUP_SIZE
    parts = [
        pl.LazyFrame()
        .select(pl.int_range(start, min(start + step, rows), dtype=pl.Int64).alias(_INDEX))
        .select(_tall_value(name, seed) for seed, name in enumerate(names))
        for start in range(0, rows, step)
    ]
    return pl.concat(parts)


def wide_frame(rows: int = WIDE_ROWS, columns: int = WIDE_COLUMNS) -> pl.DataFrame:
    """Return the wide table.

    Parameters
    ----------
    rows : int
        Number of rows.
    columns : int
        Number of float64 columns.

    Returns
    -------
    pl.DataFrame
        ``rows`` rows x ``columns`` float64 columns in ``[0, 1)``.
    """
    base = pl.DataFrame({_INDEX: pl.int_range(0, rows, dtype=pl.Int64, eager=True)})
    names = wide_column_names(columns)
    chunk = 1_000
    parts = [
        base.select(
            _unit_float(1_000_000 + k).alias(names[k])
            for k in range(start, min(start + chunk, columns))
        )
        for start in range(0, columns, chunk)
    ]
    return pl.concat(parts, how="horizontal")


def expected(data: str) -> Expected:
    """Return the shape and column types that the measurement conditions require.

    Parameters
    ----------
    data : str
        ``"tall"`` or ``"wide"``.

    Returns
    -------
    Expected
        The expected rows, column names, and counts of dtypes.
    """
    if data == "tall":
        dtypes = {"Int64": 10, "Float64": 30, "String": 10, "Datetime": 5, "Boolean": 5}
        return Expected(TALL_ROWS, tall_column_names(), dtypes)
    return Expected(WIDE_ROWS, wide_column_names(), {"Float64": WIDE_COLUMNS})


def data_path(data: str) -> Path:
    """Return the path of a generated file.

    Parameters
    ----------
    data : str
        ``"tall"`` or ``"wide"``.

    Returns
    -------
    Path
        ``tmp/large_table/<data>.parquet``.
    """
    return DATA_DIR / f"{data}.parquet"


def generate(data: str, *, force: bool) -> dict[str, object] | None:
    """Write one file and record its generation time and size.

    Parameters
    ----------
    data : str
        ``"tall"`` or ``"wide"``.
    force : bool
        Write the file again even if it exists.

    Returns
    -------
    dict[str, object] | None
        The record written to ``tmp/large_table/generate_<data>.json``, or
        ``None`` when the file existed and was kept.
    """
    path = data_path(data)
    if path.exists() and not force:
        print(f"{data}: kept {path} (use --force to write it again)")
        return None
    path.parent.mkdir(parents=True, exist_ok=True)
    start = time.perf_counter()
    if data == "tall":
        tall_frame().sink_parquet(
            path, compression="zstd", row_group_size=ROW_GROUP_SIZE
        )
    else:
        wide_frame().write_parquet(path)
    seconds = time.perf_counter() - start
    record: dict[str, object] = {
        "data": data,
        "path": str(path),
        "seconds": seconds,
        "bytes": path.stat().st_size,
        "polars": pl.__version__,
    }
    (DATA_DIR / f"generate_{data}.json").write_text(json.dumps(record, indent=2))
    print(f"{data}: wrote {path} in {seconds:.1f} s, {path.stat().st_size:,} bytes")
    return record


def _dtype_name(dtype: pl.DataType) -> str:
    """Return the dtype name used by :class:`Expected`.

    Parameters
    ----------
    dtype : pl.DataType
        A column dtype.

    Returns
    -------
    str
        The class name, e.g. ``"Datetime"`` for any time unit.
    """
    return dtype.base_type().__name__


def check(data: str) -> list[str]:
    """Compare a generated file with the measurement conditions.

    Parameters
    ----------
    data : str
        ``"tall"`` or ``"wide"``.

    Returns
    -------
    list[str]
        The differences; empty when the file matches.
    """
    path = data_path(data)
    if not path.exists():
        return [f"{data}: {path} does not exist"]
    lazy = pl.scan_parquet(path)
    schema = lazy.collect_schema()
    rows = lazy.select(pl.len()).collect().item()
    dtypes = dict(Counter(_dtype_name(dtype) for dtype in schema.dtypes()))
    want = expected(data)
    print(
        f"{data}: {rows:,} rows x {len(schema):,} columns, dtypes {dtypes}, "
        f"{path.stat().st_size:,} bytes"
    )
    problems = []
    if rows != want.rows:
        problems.append(f"{data}: {rows} rows, expected {want.rows}")
    if schema.names() != want.columns:
        problems.append(f"{data}: column names differ from the conditions")
    if dtypes != want.dtypes:
        problems.append(f"{data}: dtypes {dtypes}, expected {want.dtypes}")
    if data == "tall" and schema["t00"] != pl.Datetime("us"):
        problems.append(f"tall: t00 is {schema['t00']}, expected Datetime(us)")
    return problems


def main(argv: Sequence[str] | None = None) -> int:
    """Generate or check the files.

    Parameters
    ----------
    argv : Sequence[str] | None
        Command-line arguments; ``None`` reads ``sys.argv``.

    Returns
    -------
    int
        Exit status: 0 on success, 1 when ``--check`` finds a difference.
    """
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data", choices=["tall", "wide", "both"], default="both")
    parser.add_argument("--force", action="store_true", help="write existing files again")
    parser.add_argument(
        "--check", action="store_true", help="compare the files with the conditions"
    )
    args = parser.parse_args(argv)
    names = ["tall", "wide"] if args.data == "both" else [args.data]
    if args.check:
        problems = [problem for name in names for problem in check(name)]
        for problem in problems:
            print(f"NG {problem}")
        print("OK" if not problems else "NG")
        return 1 if problems else 0
    for name in names:
        generate(name, force=args.force)
    return 0


if __name__ == "__main__":
    sys.exit(main())

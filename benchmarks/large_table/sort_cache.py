"""Build one sort cache of a column of the tall data, time it, and check it.

Run ``uv run -m benchmarks.large_table.sort_cache --column f00 --form A --run 1
--out tmp/large_table/results/sort_f00_A_run1.json``.
One run sorts one column of ``tmp/large_table/tall.parquet`` in ascending,
stable order and writes the row numbers in that order (the cache) to
``tmp/large_table/cache/<form>-<column>-<run>/``. The forms are those of the
sort and filter cache in ``docs/spec.md``:

- A: only the row numbers, Parquet (zstd), written by ``sink_parquet``.
- B: only the row numbers, Arrow IPC (uncompressed), ``collect()`` and then
  ``write_ipc``.
- C: the sorted values and the row numbers, Parquet (zstd), ``sink_parquet``.

The build time runs from before ``scan_parquet`` until the cache file is
written and closed (``time.perf_counter``); starting Python and importing
polars are not in it. After the build the run records the rows, the type of
the row numbers, and the size of the cache file; in run 1 it also checks that
the first and the last 1,000 row numbers point at values of the source in
ascending order (row numbers ascending among equal values). Then it deletes
the cache directory and writes the JSON file.
"""

import argparse
import json
import platform
import shutil
import sys
import time
from collections.abc import Sequence
from pathlib import Path

import polars as pl

from benchmarks.large_table.generate import DATA_DIR, TALL_ROWS, data_path

CACHE_DIR = DATA_DIR / "cache"
"""Directory of the cache directories (``tmp/`` is ignored by git)."""

COLUMNS = ("f00", "s00")
"""Columns sorted: float64 ``f00`` (judged by gate 1) and string ``s00``."""

FORMS = ("A", "B", "C")
"""Forms of the cache in ``docs/spec.md``."""

RUNS = (1, 2, 3)
"""Runs of each column and form."""

ROW = "row"
"""Name of the row-number column (``with_row_index``)."""

CHECKED_ROWS = 1_000
"""Rows checked for the order at the start and at the end of the cache."""


def cache_file(form: str, column: str, run: int, cache_dir: Path = CACHE_DIR) -> Path:
    """Return the cache file of one run.

    Parameters
    ----------
    form : str
        ``"A"``, ``"B"``, or ``"C"``.
    column : str
        The sorted column.
    run : int
        The run (1-3).
    cache_dir : Path
        Directory of the cache directories.

    Returns
    -------
    Path
        ``<cache_dir>/<form>-<column>-<run>/cache.parquet`` (``cache.arrow``
        for B).
    """
    suffix = "arrow" if form == "B" else "parquet"
    return cache_dir / f"{form}-{column}-{run}" / f"cache.{suffix}"


def build(source: Path, column: str, form: str, path: Path) -> float:
    """Sort ``column`` of ``source`` and write the cache of ``form`` to ``path``.

    Parameters
    ----------
    source : Path
        The Parquet file of the data.
    column : str
        The sorted column.
    form : str
        ``"A"``, ``"B"``, or ``"C"``.
    path : Path
        The cache file; its directory must exist.

    Returns
    -------
    float
        Seconds from before ``scan_parquet`` until the file is written and
        closed.
    """
    start = time.perf_counter()
    lazy = pl.scan_parquet(source)
    ordered = lazy.select(column).with_row_index(ROW).sort(column, maintain_order=True)
    if form == "A":
        ordered.select(ROW).sink_parquet(path, compression="zstd")
    elif form == "B":
        ordered.select(ROW).collect().write_ipc(path, compression="uncompressed")
    else:
        ordered.select(column, ROW).sink_parquet(path, compression="zstd")
    return time.perf_counter() - start


def _scan(path: Path) -> pl.LazyFrame:
    """Scan a cache file.

    Parameters
    ----------
    path : Path
        The cache file (``.parquet`` or ``.arrow``).

    Returns
    -------
    pl.LazyFrame
        The scan of the file.
    """
    return pl.scan_ipc(path) if path.suffix == ".arrow" else pl.scan_parquet(path)


def in_order(frame: pl.DataFrame, column: str) -> bool:
    """Tell whether the rows are in ascending, stable order.

    Parameters
    ----------
    frame : pl.DataFrame
        Columns ``column`` (the values) and ``row`` (the row numbers), in the
        order of the cache.
    column : str
        The column of the values.

    Returns
    -------
    bool
        ``True`` when each value is not above the next and, where two values
        are equal, the row number is below the next.
    """
    value, row = pl.col(column), pl.col(ROW)
    following = (value < value.shift(-1)) | ((value == value.shift(-1)) & (row < row.shift(-1)))
    return bool(frame.select(following.head(frame.height - 1).all()).item())


def check_order(source: Path, column: str, path: Path) -> dict[str, object]:
    """Check the order of the first and the last 1,000 rows of a cache.

    Parameters
    ----------
    source : Path
        The Parquet file of the data.
    column : str
        The sorted column.
    path : Path
        The cache file.

    Returns
    -------
    dict[str, object]
        ``ok`` and, for the start and the end, the rows checked, whether they
        are in order, and their first and last values. For the form with the
        values (C), ``values_match`` tells whether the stored values equal
        those of the source.
    """
    cache = _scan(path)
    parts = {
        "head": cache.head(CHECKED_ROWS).collect(),
        "tail": cache.tail(CHECKED_ROWS).collect(),
    }
    wanted = pl.concat([part[ROW] for part in parts.values()])
    values = (
        pl.scan_parquet(source)
        .select(column)
        .with_row_index(ROW)
        .filter(pl.col(ROW).is_in(wanted.implode()))
        .collect(engine="streaming")
    )
    record: dict[str, object] = {}
    ok = True
    for name, part in parts.items():
        joined = part.select(ROW).join(values, on=ROW, how="left", maintain_order="left")
        stored = column in part.columns
        part_ok = (
            joined[column].null_count() == 0
            and joined[ROW].n_unique() == joined.height
            and in_order(joined, column)
            and (not stored or part[column].equals(joined[column]))
        )
        ok = ok and part_ok
        record[name] = {
            "rows": joined.height,
            "ok": part_ok,
            "first": [joined[ROW][0], str(joined[column][0])],
            "last": [joined[ROW][-1], str(joined[column][-1])],
            "values_match": part[column].equals(joined[column]) if stored else None,
        }
    record["ok"] = ok
    return record


def run(
    source: Path, column: str, form: str, run_number: int, path: Path, *, keep: bool
) -> dict[str, object]:
    """Build the cache, check it, delete it, and return the record.

    Parameters
    ----------
    source : Path
        The Parquet file of the data.
    column : str
        The sorted column.
    form : str
        ``"A"``, ``"B"``, or ``"C"``.
    run_number : int
        The run (1-3); run 1 also checks the order.
    path : Path
        The cache file.
    keep : bool
        Keep the cache directory instead of deleting it.

    Returns
    -------
    dict[str, object]
        The conditions, the build time, the rows, the type, and the size of
        the cache, and the result of the order check (``None`` after run 1).
    """
    if path.parent.exists():
        shutil.rmtree(path.parent)
    path.parent.mkdir(parents=True)
    build_seconds = build(source, column, form, path)
    start = time.perf_counter()
    cache = _scan(path)
    rows = cache.select(pl.len()).collect().item()
    schema = cache.collect_schema()
    size = path.stat().st_size
    order = check_order(source, column, path) if run_number == 1 else None
    check_seconds = time.perf_counter() - start
    if not keep:
        shutil.rmtree(path.parent)
    return {
        "column": column,
        "form": form,
        "run": run_number,
        "source": str(source),
        "source_type": str(pl.scan_parquet(source).collect_schema()[column]),
        "cache_path": str(path),
        "python": platform.python_version(),
        "polars": pl.__version__,
        "build_seconds": build_seconds,
        "check_seconds": check_seconds,
        "rows": rows,
        "row_type": str(schema[ROW]),
        "cache_columns": schema.names(),
        "cache_bytes": size,
        "order": order,
        "deleted": not keep,
    }


def failures(record: dict[str, object], expected_rows: int) -> list[str]:
    """Return what is wrong with the cache of one run.

    Parameters
    ----------
    record : dict[str, object]
        The record of the run.
    expected_rows : int
        Rows the cache must have.

    Returns
    -------
    list[str]
        One message per problem; empty when the cache is right.
    """
    problems = []
    if record["rows"] != expected_rows:
        problems.append(f"rows {record['rows']} != {expected_rows}")
    if record["row_type"] != "UInt32":
        problems.append(f"row type {record['row_type']} != UInt32")
    order = record["order"]
    if isinstance(order, dict) and not order["ok"]:
        problems.append("the first or the last rows are not in order")
    return problems


def main(argv: Sequence[str] | None = None) -> int:
    """Run one measurement and write its JSON file.

    Parameters
    ----------
    argv : Sequence[str] | None
        Command-line arguments; ``None`` reads ``sys.argv``.

    Returns
    -------
    int
        Exit status: 0, or 1 when the cache is wrong (the JSON file is still
        written).
    """
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--column", choices=COLUMNS, required=True)
    parser.add_argument("--form", choices=FORMS, required=True)
    parser.add_argument("--run", type=int, choices=RUNS, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--file", type=Path, help="Parquet file to sort instead of the tall data")
    parser.add_argument("--rows", type=int, default=TALL_ROWS, help="rows the cache must have")
    parser.add_argument("--cache-dir", type=Path, default=CACHE_DIR)
    parser.add_argument("--keep", action="store_true", help="keep the cache directory")
    args = parser.parse_args(argv)
    source = args.file if args.file is not None else data_path("tall")
    path = cache_file(args.form, args.column, args.run, args.cache_dir)
    record = run(source, args.column, args.form, args.run, path, keep=args.keep)
    problems = failures(record, args.rows)
    record["problems"] = problems
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(record, indent=2))
    order = record["order"]
    checked = "not checked" if order is None else ("in order" if order["ok"] else "NOT in order")
    print(
        f"{args.column} {args.form} run {args.run}: build {record['build_seconds']:.1f} s, "
        f"{record['rows']:,} rows {record['row_type']}, "
        f"{record['cache_bytes'] / 2**20:.1f} MiB, {checked}"
    )
    for problem in problems:
        print(f"error: {problem}", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())

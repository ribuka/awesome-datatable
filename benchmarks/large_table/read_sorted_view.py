"""Time the reads of a sorted view through ``LargeTableReader.read`` (Issue #57).

Run ``uv run -m benchmarks.large_table.read_sorted_view --plan A --mode read
--seed 1 --out tmp/large_table/results/sorted_view_A_read_seed1.json`` after
``uv run -m benchmarks.large_table.generate --data tall``.

The state is state (a) of ``docs/spec.md``: ``f00`` ascending
(``View(sort=ViewSort("f00"))``), whose rows are scattered over the whole
file. The reader is ``sorted_copy.SortedCopyReader`` with the plan given
(``"A"`` is ``LargeTableReader`` as it is). Each mode is one run:

- ``build``: makes the reader with a new, empty cache directory and times
  how long it takes until a read can use the copies of the plan: the first
  read (rows 0 to 100, columns 0 to 50), which makes the cache of the row
  numbers (and the copy of plans D and F), and for plan E the wait until the
  copies of those 50 columns are made in the background. It records the
  bytes of the files in the cache directory, then removes it.
- ``read``: makes the reader with the cache directory of the plan kept under
  ``--cache-parent`` (``<plan>``), makes what is missing there without
  timing it (for plan E, the copies of every column, so that every read
  has its copies), records the bytes of its files, then reads 200 ranges of
  100 rows by 50 columns (R0) at ``read_ranges.positions(seed, <rows of the
  state>, 60)`` and times each read (around the call of ``read``). It reads
  all 200 (no stopping).
- ``building`` (plan E): as ``read``, but with a new, empty cache directory:
  after the first read (not timed), which starts the copies of its 50
  columns, it reads the 200 ranges at once, while the copies are made. Each
  read of plan E records the copies asked for and not made yet when it
  starts (``pending_before``) and when it ends (``pending``), and how many of
  its columns it took from copies (``copied``);
  ``summarize_sorted_view_reads`` takes the p95 of the reads that started
  while copies were being made.
"""

import argparse
import json
import platform
import shutil
import statistics
import sys
import tempfile
import time
from collections.abc import Sequence
from pathlib import Path

import polars as pl

from awesome_datatable_large import ReadRequest, ReadResponse, View, ViewSort
from benchmarks.large_table.generate import DATA_DIR, data_path
from benchmarks.large_table.read_ranges import READ_COLUMNS, READ_ROWS, p95, positions
from benchmarks.large_table.sorted_copy import PLANS, SortedCopyReader

CACHE_PARENT = DATA_DIR / "sorted_view_cache"
"""Directory of the kept cache directory of each plan and of the new ones."""

SORT_COLUMN = "f00"
"""Column the state sorts by, ascending."""

MODES = ("build", "read", "building")
"""Modes of a run."""

WAIT_INTERVAL = 0.05
"""Seconds between two looks at the copies of plan E being made."""


def sorted_view() -> View:
    """Return state (a): ``f00`` ascending.

    Returns
    -------
    View
        A sort on ``f00`` with no filter.
    """
    return View(sort=ViewSort(SORT_COLUMN))


def read_once(reader: SortedCopyReader, request: ReadRequest) -> ReadResponse:
    """Read a request and return its response.

    Parameters
    ----------
    reader : SortedCopyReader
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


def wait_for_copies(reader: SortedCopyReader) -> None:
    """Wait until the copies of plan E asked for are made.

    Parameters
    ----------
    reader : SortedCopyReader
        The reader of the table.
    """
    while reader.copies_pending():
        time.sleep(WAIT_INTERVAL)


def cache_bytes(directory: Path) -> dict[str, int]:
    """Return the bytes of each cache and copy file in a directory.

    Parameters
    ----------
    directory : Path
        A cache directory.

    Returns
    -------
    dict[str, int]
        File name to bytes, without the temporary files.
    """
    return {
        path.name: path.stat().st_size
        for path in sorted(directory.iterdir())
        if path.is_file() and path.suffix != ".tmp"
    }


def first_request(columns: tuple[int, int] = (0, READ_COLUMNS)) -> ReadRequest:
    """Return the first read of a run.

    Parameters
    ----------
    columns : tuple[int, int]
        Columns to read.

    Returns
    -------
    ReadRequest
        Rows 0 to 100 of state (a).
    """
    return ReadRequest(seq=0, rows=(0, READ_ROWS), columns=columns, view=sorted_view())


def build(plan: str, path: Path, cache_parent: Path) -> dict[str, object]:
    """Time how long the plan takes until a read can use its copies.

    Parameters
    ----------
    plan : str
        One of ``PLANS``.
    path : Path
        The Parquet file of the table.
    cache_parent : Path
        Directory under which the new, empty cache directory is made.

    Returns
    -------
    dict[str, object]
        ``build_seconds``, ``first_read_seconds``, ``files`` (bytes of each
        file), and ``disk_bytes`` (their sum).
    """
    cache_parent.mkdir(parents=True, exist_ok=True)
    directory = Path(tempfile.mkdtemp(dir=cache_parent))
    try:
        reader = SortedCopyReader([path], cache_dir=directory, plan=plan)
        start = time.perf_counter()
        read_once(reader, first_request())
        first = time.perf_counter() - start
        wait_for_copies(reader)
        seconds = time.perf_counter() - start
        files = cache_bytes(directory)
    finally:
        shutil.rmtree(directory, ignore_errors=True)
    return {
        "build_seconds": seconds,
        "first_read_seconds": first,
        "files": files,
        "disk_bytes": sum(files.values()),
    }


def read(
    plan: str, mode: str, seed: int, path: Path, cache_parent: Path
) -> dict[str, object]:
    """Read the 200 ranges of state (a) and time each read.

    Parameters
    ----------
    plan : str
        One of ``PLANS``.
    mode : str
        ``"read"`` (after every copy is made) or ``"building"`` (plan E,
        while its copies are made).
    seed : int
        Seed of the positions.
    path : Path
        The Parquet file of the table.
    cache_parent : Path
        Directory of the kept cache directory of the plan (``read``) or of
        the new one (``building``).

    Returns
    -------
    dict[str, object]
        ``prepare_seconds``, ``files``, ``disk_bytes``, the rows of the
        state, each read, p50, p95, and max.
    """
    cache_parent.mkdir(parents=True, exist_ok=True)
    if mode == "read":
        directory = cache_parent / plan
        directory.mkdir(exist_ok=True)
    else:
        directory = Path(tempfile.mkdtemp(dir=cache_parent))
    try:
        reader = SortedCopyReader([path], cache_dir=directory, plan=plan)
        total_columns = reader.info().total_columns
        start = time.perf_counter()
        first = read_once(reader, first_request())
        if mode == "read" and plan == "E":
            read_once(reader, first_request((total_columns - READ_COLUMNS, total_columns)))
            wait_for_copies(reader)
        prepare = time.perf_counter() - start
        files = cache_bytes(directory)
        view_rows = first.total_rows
        reads = []
        for seq, (row, column) in enumerate(positions(seed, view_rows, total_columns), 1):
            request = ReadRequest(
                seq=seq,
                rows=(row, row + READ_ROWS),
                columns=(column, column + READ_COLUMNS),
                view=sorted_view(),
            )
            pending = reader.copies_pending() if plan == "E" else 0
            start = time.perf_counter()
            response = read_once(reader, request)
            seconds = time.perf_counter() - start
            record: dict[str, object] = {
                "row": row,
                "column": column,
                "seconds": seconds,
                "shape": [response.rows[1] - response.rows[0], len(response.columns)],
            }
            if plan == "E":
                record["pending_before"] = pending
                record["copied"] = reader.last_copied
                record["pending"] = reader.copies_pending()
            reads.append(record)
        if mode == "building":
            wait_for_copies(reader)
    finally:
        if mode == "building":
            shutil.rmtree(directory, ignore_errors=True)
    times = [float(record["seconds"]) for record in reads]
    return {
        "prepare_seconds": prepare,
        "files": files,
        "disk_bytes": sum(files.values()),
        "total_rows": reader.info().total_rows,
        "view_rows": view_rows,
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
        Exit status 0, or 2 for ``building`` with a plan other than E.
    """
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--plan", choices=PLANS, required=True)
    parser.add_argument("--mode", choices=MODES, required=True)
    parser.add_argument(
        "--seed", type=int, choices=[1, 2, 3], default=1, help="seed of the positions, or run"
    )
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--cache-parent", type=Path, default=CACHE_PARENT)
    parser.add_argument(
        "--file", type=Path, help="Parquet file to read instead of the generated one"
    )
    args = parser.parse_args(argv)
    if args.mode == "building" and args.plan != "E":
        parser.error("--mode building is for plan E")
    path = args.file if args.file is not None else data_path("tall")
    if args.mode == "build":
        record = build(args.plan, path, args.cache_parent)
    else:
        record = read(args.plan, args.mode, args.seed, path, args.cache_parent)
    record = {
        "plan": args.plan,
        "mode": args.mode,
        "seed": args.seed,
        "path": str(path),
        "python": platform.python_version(),
        "polars": pl.__version__,
        **record,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(record, indent=2))
    if args.mode == "build":
        summary = (
            f"build {record['build_seconds']:.1f} s, "
            f"disk {record['disk_bytes'] / 2**30:.2f} GiB"
        )
    else:
        summary = (
            f"p50 {record['p50'] * 1000:.1f} ms, p95 {record['p95'] * 1000:.1f} ms, "
            f"max {record['max'] * 1000:.1f} ms"
        )
    print(f"plan {args.plan} {args.mode} seed {args.seed}: {summary}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())

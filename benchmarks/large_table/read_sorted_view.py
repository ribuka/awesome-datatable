"""Time the reads of a sorted view through ``LargeTableReader.read`` (Issue #57).

Run ``uv run -m benchmarks.large_table.read_sorted_view --plan reader --mode
read --seed 1 --out tmp/large_table/results/sorted_view_reader_read_seed1.json``
after ``uv run -m benchmarks.large_table.generate --data tall``.

The state is state (a) of ``docs/spec.md``: ``f00`` ascending
(``View(sort=ViewSort("f00"))``), whose rows are scattered over the whole
file. The reader is ``LargeTableReader`` itself for the plan ``reader``
(with ``copy_mode="on_sort"`` unless the mode says otherwise), and
``sorted_copy.SortedCopyReader`` with the plan given for the prototypes
(``A``, ``D``, ``E``, ``F``; since the reader reads sorted views from its
copy, ``A`` is the reader too, and its results in ``docs/spec.md`` are
those of the reader before #57). Each mode is one run:

- ``build``: makes the reader with a new, empty cache directory and times
  how long it takes until a read can use the copies of the plan: the first
  read (rows 0 to 100, columns 0 to 50), which makes the cache of the row
  numbers (and the copy of the reader and of plans D and F), and for plan E
  the wait until the copies of those 50 columns are made in the background.
  It records the bytes of the files in the cache directory, then removes it.
- ``read``: makes the reader with the cache directory of the plan kept under
  ``--cache-parent`` (``<plan>``), makes what is missing there without
  timing it (for plan E, the copies of every column, so that every read
  has its copies), records the bytes of its files, then reads 200 ranges of
  100 rows by 50 columns (R0) at ``read_ranges.positions(seed, <rows of the
  state>, 60)`` and times each read (around the call of ``read``). It reads
  all 200 (no stopping).
- ``building`` (plan E, and the reader with ``copy_mode="background"``): as
  ``read``, but with a new, empty cache directory: after the first read (not
  timed), it reads the 200 ranges at once, while the copies are made (for
  the reader, the copy it started making when it was made). Each read
  records whether copies were still being made when it started
  (``pending_before``, the copies of plan E not made yet, or 1 while the
  reader's copy is missing) and when it ended (``pending``);
  ``summarize_sorted_view_reads`` and ``summarize_sorted_reader_reads`` take
  the p95 of the reads that started while copies were being made. Plan E
  also records how many of its columns it took from copies (``copied``).
- ``unsorted`` and ``unsorted-building`` (the reader): with a new, empty
  cache directory, reads 200 ranges of R0 with no view at
  ``read_ranges.positions(seed, <rows of the table>, 60)`` at once after the
  reader is made, with ``copy_mode="on_sort"`` (nothing in the background)
  or ``True`` (while the copy is made in the background), recording
  ``pending_before`` and ``pending`` as ``building``.
- In ``building`` and ``unsorted-building``, the reader then waits until its
  copy exists, and records when the last read ended and when the copy was
  made (Issue #73: the copy waits while reads run).
- ``prebuild`` (the reader, Issue #73): makes the reader with
  ``copy_mode="background"`` and a new, empty cache directory, reads nothing,
  and times how long it takes until the copy made in the background exists
  (``build_seconds``, as ``build``).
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
from awesome_datatable_large.reader import LargeTableReader
from benchmarks.large_table.generate import DATA_DIR, data_path
from benchmarks.large_table.read_ranges import READ_COLUMNS, READ_ROWS, p95, positions
from benchmarks.large_table.sorted_copy import PLANS, SortedCopyReader

CACHE_PARENT = DATA_DIR / "sorted_view_cache"
"""Directory of the kept cache directory of each plan and of the new ones."""

SORT_COLUMN = "f00"
"""Column the state sorts by, ascending."""

READER = "reader"
"""The plan that measures ``LargeTableReader`` itself."""

ALL_PLANS = (*PLANS, READER)
"""Plans a run can measure."""

MODES = ("build", "read", "building", "unsorted", "unsorted-building", "prebuild")
"""Modes of a run."""

UNSORTED_MODES = ("unsorted", "unsorted-building")
"""Modes that read with no view (the reader only)."""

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


def make_reader(
    plan: str, path: Path, directory: Path, *, prebuild: bool = False
) -> LargeTableReader:
    """Return the reader of a plan.

    Parameters
    ----------
    plan : str
        One of ``ALL_PLANS``.
    path : Path
        The Parquet file of the table.
    directory : Path
        Its cache directory.
    prebuild : bool
        Whether ``LargeTableReader`` (the plan ``reader``) makes the copy
        in the background (``copy_mode="background"``) or in the first
        sorted read (``"on_sort"``).

    Returns
    -------
    LargeTableReader
        ``LargeTableReader`` for ``reader``, else ``SortedCopyReader``.
    """
    if plan == READER:
        return LargeTableReader(
            [path], cache_dir=directory, copy_mode="background" if prebuild else "on_sort"
        )
    return SortedCopyReader([path], cache_dir=directory, plan=plan)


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


def pending(reader: LargeTableReader) -> int:
    """Return the copies being made in the background.

    Parameters
    ----------
    reader : LargeTableReader
        The reader of the table.

    Returns
    -------
    int
        The copies of plan E asked for and not made yet; for another
        reader, 1 while its copy (``copy_path``) is missing, else 0.
    """
    if isinstance(reader, SortedCopyReader):
        return reader.copies_pending()
    return 0 if reader.copy_path().exists() else 1


def wait_for_copies(reader: LargeTableReader) -> None:
    """Wait until the copies of plan E asked for are made.

    Parameters
    ----------
    reader : LargeTableReader
        The reader of the table; nothing to wait for unless it is plan E.
    """
    if isinstance(reader, SortedCopyReader):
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
        One of ``ALL_PLANS``.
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
        reader = make_reader(plan, path, directory)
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


def prebuild(path: Path, cache_parent: Path) -> dict[str, object]:
    """Time how long the reader takes to make its copy in the background, with no read.

    Parameters
    ----------
    path : Path
        The Parquet file of the table.
    cache_parent : Path
        Directory under which the new, empty cache directory is made.

    Returns
    -------
    dict[str, object]
        ``build_seconds`` (from making the reader until the copy exists),
        ``files``, and ``disk_bytes``, as ``build``.
    """
    cache_parent.mkdir(parents=True, exist_ok=True)
    directory = Path(tempfile.mkdtemp(dir=cache_parent))
    try:
        start = time.perf_counter()
        reader = make_reader(READER, path, directory, prebuild=True)
        while pending(reader):
            time.sleep(WAIT_INTERVAL)
        seconds = time.perf_counter() - start
        reader.close()
        files = cache_bytes(directory)
    finally:
        shutil.rmtree(directory, ignore_errors=True)
    return {"build_seconds": seconds, "files": files, "disk_bytes": sum(files.values())}


def read(
    plan: str, mode: str, seed: int, path: Path, cache_parent: Path
) -> dict[str, object]:
    """Read the 200 ranges and time each read.

    Parameters
    ----------
    plan : str
        One of ``ALL_PLANS``.
    mode : str
        One of ``MODES`` but ``build``.
    seed : int
        Seed of the positions.
    path : Path
        The Parquet file of the table.
    cache_parent : Path
        Directory of the kept cache directory of the plan (``read``) or of
        the new one (the other modes).

    Returns
    -------
    dict[str, object]
        ``prepare_seconds``, ``files``, ``disk_bytes``, the rows of the
        state, each read, p50, p95, and max. For the reader in
        ``building`` and ``unsorted-building``, also ``reads_end_seconds``
        and ``copy_seconds``: the seconds from making the reader until the
        last read ended and until the copy exists (it waits for the copy
        after the reads).
    """
    cache_parent.mkdir(parents=True, exist_ok=True)
    if mode == "read":
        directory = cache_parent / plan
        directory.mkdir(exist_ok=True)
    else:
        directory = Path(tempfile.mkdtemp(dir=cache_parent))
    unsorted = mode in UNSORTED_MODES
    building = mode in ("building", "unsorted-building")
    copy: dict[str, float] = {}
    try:
        made = time.perf_counter()
        reader = make_reader(
            plan, path, directory, prebuild=mode in ("building", "unsorted-building")
        )
        total_columns = reader.info().total_columns
        start = time.perf_counter()
        if unsorted:
            view_rows = reader.info().total_rows
        else:
            view_rows = read_once(reader, first_request()).total_rows
            if mode == "read" and plan == "E":
                read_once(reader, first_request((total_columns - READ_COLUMNS, total_columns)))
                wait_for_copies(reader)
        prepare = time.perf_counter() - start
        files = cache_bytes(directory)
        reads = []
        for seq, (row, column) in enumerate(positions(seed, view_rows, total_columns), 1):
            request = ReadRequest(
                seq=seq,
                rows=(row, row + READ_ROWS),
                columns=(column, column + READ_COLUMNS),
                view=View() if unsorted else sorted_view(),
            )
            before = pending(reader)
            start = time.perf_counter()
            response = read_once(reader, request)
            seconds = time.perf_counter() - start
            record: dict[str, object] = {
                "row": row,
                "column": column,
                "seconds": seconds,
                "shape": [response.rows[1] - response.rows[0], len(response.columns)],
                "pending_before": before,
                "pending": pending(reader),
            }
            if isinstance(reader, SortedCopyReader) and plan == "E":
                record["copied"] = reader.last_copied
            reads.append(record)
        if mode == "building":
            wait_for_copies(reader)
        if building and plan == READER:
            copy["reads_end_seconds"] = time.perf_counter() - made
            while pending(reader):
                time.sleep(WAIT_INTERVAL)
            copy["copy_seconds"] = time.perf_counter() - made
    finally:
        if mode != "read":
            reader.close()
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
        **copy,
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
        Exit status 0 (2 from ``argparse`` for a mode the plan has not).
    """
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--plan", choices=ALL_PLANS, required=True)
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
    if args.mode == "building" and args.plan not in ("E", READER):
        parser.error("--mode building is for plan E and the reader")
    if args.mode in (*UNSORTED_MODES, "prebuild") and args.plan != READER:
        parser.error(f"--mode {args.mode} is for the reader")
    path = args.file if args.file is not None else data_path("tall")
    if args.mode == "build":
        record = build(args.plan, path, args.cache_parent)
    elif args.mode == "prebuild":
        record = prebuild(path, args.cache_parent)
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
    if args.mode in ("build", "prebuild"):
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

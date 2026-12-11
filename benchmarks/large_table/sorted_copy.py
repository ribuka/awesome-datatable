"""Prototypes of the copies that read a sorted view faster (Issue #57).

``SortedCopyReader`` is a ``LargeTableReader`` whose reads of a view with a
sort use one of these plans; reads without a sort are those of the reader.
Every plan keeps the cache of the row numbers of the view as the reader
makes it (decision A of ``docs/spec.md``).

- ``"A"``: the reader as it is. It was row numbers and M3 on the input when
  the plans were measured; since #57 the reader reads sorted views from its
  copy (plan F), so ``"A"`` is that reader now (``copy_mode="on_sort"``).
- ``"D"``: a copy of every column of the input in the view's order, one
  Parquet file per view, made when the cache of the row numbers is made (in
  the same read). A read is a slice of the copy, as a range of the input.
- ``"E"``: one copy per column, in the view's order, made in a background
  thread for the columns a read asks for that have none yet. A read takes
  the columns that have a copy from slices of their copies, and the others
  with M3 on the input.
- ``"F"``: a copy of every column of the input in the input's order, written
  again with row groups of ``F_ROW_GROUP`` rows, one per input (shared by
  every view), made in the first read with a sort. A read uses M3, as the
  reader, on the copy: a row decodes a small row group instead of one of the
  input (about 262,144 rows in the generated file).

The copies of D and E are made column by column: the column is read whole,
its values are put in the view's order (``Series.gather`` of the row
numbers, cut into ``GATHER_PARTS`` parts gathered by threads at the same
time), and the column is written alone. D then joins the column files and
the row numbers side by side into one file (``pl.concat(...,
how="horizontal").sink_parquet``). Sorting every column in one query
(``with_row_index().sort(...).sink_parquet``) needed over 10 GiB within 3
seconds on the generated 100,000,000 rows, so D does not.

These are prototypes for the measurement: the copies are not made under
``cancel``, and nothing removes them but the end of the benchmark.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import queue
import secrets
import threading
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from itertools import pairwise
from pathlib import Path

import polars as pl

from awesome_datatable.state import TableState
from awesome_datatable_large import ReadRequest, ReadResponse
from awesome_datatable_large.reader import (
    SLICE_GAP,
    LargeTableReader,
    _cell_texts,
    _cut,
    _free_name,
    _Running,
    runs,
)

PLANS = ("A", "D", "E", "F")
"""Plans of the prototype."""

GATHER_PARTS = 12
"""Parts of the row numbers gathered by threads at the same time (12 CPU threads)."""

F_ROW_GROUP = 16_384
"""Rows of a row group of the copy of plan F."""

COPY_FORMAT = 1
"""Version of the form of the copies, part of their names."""


def _replace_from_temporary(path: Path, write: Callable[[Path], None]) -> None:
    """Write a file to a temporary file beside it and rename it to its name.

    Parameters
    ----------
    path : Path
        The file to make.
    write : Callable[[Path], None]
        Writes the file at the path it is given.
    """
    temporary = path.with_name(f"{path.name}.{secrets.token_hex(8)}.tmp")
    try:
        write(temporary)
        os.replace(temporary, path)
    finally:
        with contextlib.suppress(OSError):
            temporary.unlink(missing_ok=True)


def write_sorted_column(
    lazy: pl.LazyFrame,
    column: str,
    numbers: pl.Series,
    path: Path,
    pool: ThreadPoolExecutor,
) -> None:
    """Write one column of a table in the order of row numbers.

    Parameters
    ----------
    lazy : pl.LazyFrame
        The table.
    column : str
        Column to write.
    numbers : pl.Series
        Row numbers of the view, in its order.
    path : Path
        The Parquet file to make (from a temporary file).
    pool : ThreadPoolExecutor
        Threads that gather the parts of the column.
    """
    values = lazy.select(column).collect().to_series()
    bounds = [part * len(numbers) // GATHER_PARTS for part in range(GATHER_PARTS + 1)]
    parts = [numbers.slice(start, stop - start) for start, stop in pairwise(bounds)]
    gathered = pl.concat(list(pool.map(values.gather, parts)), rechunk=False)
    del values
    _replace_from_temporary(
        path, lambda temporary: gathered.to_frame().write_parquet(temporary, compression="zstd")
    )


class SortedCopyReader(LargeTableReader):
    """A reader whose reads of sorted views use a plan of Issue #57.

    Parameters
    ----------
    source : Sequence[str | os.PathLike[str]]
        Parquet files of the table.
    cache_dir : str or os.PathLike[str]
        Directory of the caches and of the copies.
    plan : str
        One of ``PLANS``.

    Raises
    ------
    ValueError
        If ``plan`` is not one of ``PLANS``, or as ``LargeTableReader``.
    """

    def __init__(
        self,
        source: Sequence[str | os.PathLike[str]],
        *,
        cache_dir: str | os.PathLike[str],
        plan: str,
    ) -> None:
        if plan not in PLANS:
            raise ValueError(f"plan must be one of {PLANS}, not {plan!r}")
        super().__init__(source, cache_dir=cache_dir, copy_mode="on_sort")
        self.plan = plan
        self._pool = ThreadPoolExecutor(GATHER_PARTS, thread_name_prefix="sorted-copy-gather")
        self._copy_lock = threading.Lock()
        # Plan E: the copies asked for and not made yet, and the thread that
        # makes them one by one.
        self._wanted: queue.Queue[tuple[Path, str]] = queue.Queue()
        self._queued: set[Path] = set()
        self._builder: threading.Thread | None = None
        # Plan E: columns of the last read taken from copies.
        self.last_copied = 0

    def _read(
        self,
        request: ReadRequest,
        state: TableState | None,
        expression: pl.Expr | None,
        running: _Running,
    ) -> ReadResponse | None:
        """Read the cells of a request with the plan when its view sorts.

        Parameters
        ----------
        request : ReadRequest
            The ranges and the view.
        state : TableState or None
            The view's filters, checked; ``None`` without a sort or filter.
        expression : pl.Expr or None
            The view's expression filter, checked; ``None`` without one.
        running : _Running
            The read.

        Returns
        -------
        ReadResponse or None
            The cells, or ``None`` when the read was cancelled.
        """
        view = request.view
        if self.plan == "A" or state is None or view is None or view.sort is None:
            return super()._read(request, state, expression, running)
        cache = self._cache(view, state, expression, running)
        if cache is None:
            return None
        info = self._info
        columns = info.columns[slice(*_cut(request.columns, info.total_columns))]
        names = [column.name for column in columns]
        if self.plan == "F":
            self._make_f_copy()
        numbers = pl.scan_parquet(cache)
        total = numbers.select(pl.len()).collect().item()
        rows = _cut(request.rows, total)
        found = self._read_plan(cache, numbers, names, rows, running)
        if found is None:
            return None
        row_numbers, frame = found
        cells = (
            [_cell_texts(frame.get_column(name)) for name in names]
            if row_numbers
            else [[] for _ in names]
        )
        return ReadResponse(
            seq=request.seq,
            total_rows=total,
            total_columns=info.total_columns,
            rows=rows,
            columns=columns,
            cells=cells,
            row_numbers=row_numbers,
            copy_state=self.copy_state(),
        )

    def _read_plan(
        self,
        cache: Path,
        numbers: pl.LazyFrame,
        names: list[str],
        rows: tuple[int, int],
        running: _Running,
    ) -> tuple[list[int], pl.DataFrame] | None:
        """Read the rows of a sorted view with the plan (D, E, or F).

        Parameters
        ----------
        cache : Path
            The cache of the view's row numbers.
        numbers : pl.LazyFrame
            The same cache, scanned.
        names : list[str]
            Columns to read.
        rows : tuple[int, int]
            Positions in the view, cut to its rows.
        running : _Running
            The read.

        Returns
        -------
        tuple[list[int], pl.DataFrame] or None
            The row numbers of the positions and their columns (none for an
            empty span), or ``None`` when the read was cancelled.
        """
        if rows[0] >= rows[1]:
            return [], pl.DataFrame()
        if self.plan == "D":
            return self._read_d(cache, names, rows)
        row_numbers = numbers.slice(rows[0], rows[1] - rows[0]).collect().to_series().to_list()
        if self.plan == "F":
            return row_numbers, read_rows(pl.scan_parquet(self.f_copy_path()), names, row_numbers)
        frame = self._read_e(cache, names, rows, row_numbers, running)
        if frame is None:
            return None
        return row_numbers, frame

    def _make_f_copy(self) -> None:
        """Make the copy of plan F when it does not exist yet."""
        copy = self.f_copy_path()
        if copy.exists():
            return
        with self._copy_lock:
            if not copy.exists():
                _replace_from_temporary(
                    copy,
                    lambda temporary: self._lazy.sink_parquet(
                        temporary, compression="zstd", row_group_size=F_ROW_GROUP
                    ),
                )

    def _read_d(
        self, cache: Path, names: list[str], rows: tuple[int, int]
    ) -> tuple[list[int], pl.DataFrame]:
        """Read the rows of plan D: a slice of the view's copy, made first if needed.

        Parameters
        ----------
        cache : Path
            The cache of the view's row numbers.
        names : list[str]
            Columns to read.
        rows : tuple[int, int]
            Positions in the view, a nonempty span.

        Returns
        -------
        tuple[list[int], pl.DataFrame]
            The row numbers of the positions and their columns.
        """
        copy = self.d_copy_path(cache)
        if not copy.exists():
            with self._copy_lock:
                if not copy.exists():
                    self._write_d_copy(cache, copy)
        row = _free_name(list(self._schema))
        found = (
            pl.scan_parquet(copy)
            .select([row, *names])
            .slice(rows[0], rows[1] - rows[0])
            .collect()
        )
        return found.get_column(row).to_list(), found.drop(row)

    def f_copy_path(self) -> Path:
        """Return the copy of plan F, one per input.

        Returns
        -------
        Path
            ``<cache_dir>/<SHA-256>.f.parquet`` of the files, their sizes and
            modification times, and ``F_ROW_GROUP``.
        """
        assert self._paths is not None
        source = [[path, os.stat(path).st_size, os.stat(path).st_mtime_ns] for path in self._paths]
        key = json.dumps(
            {"format": COPY_FORMAT, "source": source, "row_group": F_ROW_GROUP},
            sort_keys=True,
            separators=(",", ":"),
        )
        return self._cache_dir / f"{hashlib.sha256(key.encode()).hexdigest()}.f.parquet"

    def d_copy_path(self, cache: Path) -> Path:
        """Return the copy of plan D of a view.

        Parameters
        ----------
        cache : Path
            The cache of the view's row numbers.

        Returns
        -------
        Path
            ``<cache stem>.d.parquet`` beside it.
        """
        return cache.with_name(f"{cache.stem}.d.parquet")

    def e_copy_path(self, cache: Path, column: str) -> Path:
        """Return the copy of plan E of a column of a view.

        Parameters
        ----------
        cache : Path
            The cache of the view's row numbers.
        column : str
            The column.

        Returns
        -------
        Path
            ``<cache stem>.e.<position of the column>.parquet`` beside it.
        """
        return cache.with_name(f"{cache.stem}.e.{list(self._schema).index(column)}.parquet")

    def _write_d_copy(self, cache: Path, copy: Path) -> None:
        """Write the copy of plan D: every column in the view's order.

        Parameters
        ----------
        cache : Path
            The cache of the view's row numbers.
        copy : Path
            The file to make.
        """
        numbers = pl.read_parquet(cache).to_series()
        row = _free_name(list(self._schema))
        parts = []
        try:
            for column in self._schema:
                part = copy.with_name(f"{copy.stem}.{list(self._schema).index(column)}.part")
                write_sorted_column(self._lazy, column, numbers, part, self._pool)
                parts.append(part)
            del numbers
            frames = [
                pl.scan_parquet(cache).select(pl.first().alias(row)),
                *(pl.scan_parquet(part) for part in parts),
            ]
            _replace_from_temporary(
                copy,
                lambda temporary: pl.concat(frames, how="horizontal").sink_parquet(
                    temporary, compression="zstd"
                ),
            )
        finally:
            for part in parts:
                with contextlib.suppress(OSError):
                    part.unlink(missing_ok=True)

    def _read_e(
        self,
        cache: Path,
        names: list[str],
        rows: tuple[int, int],
        row_numbers: list[int],
        running: _Running,
    ) -> pl.DataFrame | None:
        """Read the rows of plan E: copies where they exist, M3 for the rest.

        Parameters
        ----------
        cache : Path
            The cache of the view's row numbers.
        names : list[str]
            Columns to read.
        rows : tuple[int, int]
            Positions in the view.
        row_numbers : list[int]
            Row numbers of those positions.
        running : _Running
            The read.

        Returns
        -------
        pl.DataFrame or None
            The columns in the order of ``names``, or ``None`` when cancelled.
        """
        copies = {name: self.e_copy_path(cache, name) for name in names}
        ready = [name for name in names if copies[name].exists()]
        missing = [name for name in names if name not in ready]
        self.want_copies(cache, missing)
        queries = [
            pl.scan_parquet(copies[name]).slice(rows[0], rows[1] - rows[0]) for name in ready
        ]
        frames = self._wait(running, queries) if queries else []
        if frames is None:
            return None
        parts = list(frames)
        if missing:
            parts.append(read_rows(self._lazy, missing, row_numbers))
        self.last_copied = len(ready)
        if not parts:
            # No columns to read: ``pl.concat`` refuses an empty list.
            return pl.DataFrame()
        return pl.concat(parts, how="horizontal").select(names)

    def want_copies(self, cache: Path, names: Sequence[str]) -> None:
        """Ask the background thread of plan E for the copies of columns.

        Parameters
        ----------
        cache : Path
            The cache of the view's row numbers.
        names : Sequence[str]
            Columns whose copy is wanted; those made or asked for are skipped.
        """
        with self._copy_lock:
            for name in names:
                path = self.e_copy_path(cache, name)
                if path not in self._queued and not path.exists():
                    self._queued.add(path)
                    self._wanted.put((cache, name))
            if self._builder is None and self._queued:
                self._builder = threading.Thread(
                    target=self._build_copies, name="sorted-copy-builder", daemon=True
                )
                self._builder.start()

    def copies_pending(self) -> int:
        """Return the copies of plan E asked for and not made yet.

        Returns
        -------
        int
            Copies in the queue or being made.
        """
        with self._copy_lock:
            return len(self._queued)

    def _build_copies(self) -> None:
        """Make the copies of plan E one by one, keeping the row numbers loaded."""
        loaded: dict[Path, pl.Series] = {}
        while True:
            cache, name = self._wanted.get()
            if cache not in loaded:
                loaded = {cache: pl.read_parquet(cache).to_series()}
            path = self.e_copy_path(cache, name)
            write_sorted_column(self._lazy, name, loaded[cache], path, self._pool)
            with self._copy_lock:
                self._queued.discard(path)
                if not self._queued:
                    loaded = {}


def read_rows(lazy: pl.LazyFrame, names: list[str], row_numbers: list[int]) -> pl.DataFrame:
    """Read rows by their row numbers with M3, in the order of the row numbers.

    Parameters
    ----------
    lazy : pl.LazyFrame
        The table (the input, or the copy of plan F in the input's order).
    names : list[str]
        Columns to read.
    row_numbers : list[int]
        Rows to read, each at most once.

    Returns
    -------
    pl.DataFrame
        The columns of the rows in the order of ``row_numbers``.

    Notes
    -----
    As ``LargeTableReader._read_rows``: the row numbers are sorted and cut
    into slices of rows less than ``SLICE_GAP`` apart, read at the same time.
    """
    row = _free_name(names)
    queries = [
        lazy.select(names)
        .slice(start, length)
        .with_row_index(row, offset=start)
        .with_columns(pl.col(row).cast(pl.UInt64))
        .collect(background=True)
        for start, length in runs(sorted(row_numbers), SLICE_GAP)
    ]
    frames = [query.fetch_blocking() for query in queries]
    wanted = pl.Series(row, row_numbers, dtype=pl.UInt64)
    found = pl.concat(frames).filter(pl.col(row).is_in(wanted.implode()))
    return wanted.to_frame().join(found, on=row, how="left", maintain_order="left").drop(row)


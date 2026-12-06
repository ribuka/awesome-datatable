"""Reading ranges of rows by ranges of columns of a large table with polars.

This is the only module of the package that imports polars and
``awesome_datatable``; the package does not re-export it.
"""

from __future__ import annotations

import contextlib
import os
import threading
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

import polars as pl
from polars.lazyframe.in_process import InProcessQuery

from awesome_datatable.formatting import dtype_label, format_value

from .messages import (
    CancelledResponse,
    ColumnInfo,
    ReadRequest,
    ReadResponse,
    TableInfo,
)

# Seconds between two looks at a running read and its cancel mark.
POLL_INTERVAL = 0.005


@dataclass(eq=False)
class _RunningRead:
    """A read in progress and its cancel mark.

    Parameters
    ----------
    query : InProcessQuery
        The polars query running in the background.
    cancelled : threading.Event
        Set when the read is cancelled.
    """

    query: InProcessQuery
    cancelled: threading.Event = field(default_factory=threading.Event)


def _cut(span: tuple[int, int], total: int) -> tuple[int, int]:
    """Return a range ``[start, stop)`` cut at the end of the table.

    Parameters
    ----------
    span : tuple[int, int]
        Requested range.
    total : int
        Rows or columns of the table.

    Returns
    -------
    tuple[int, int]
        ``(min(start, total), min(stop, total))``.
    """
    return min(span[0], total), min(span[1], total)


def _wait_for_end(query: InProcessQuery) -> None:
    """Wait for a query nobody waits for to end, and drop its result or error.

    Parameters
    ----------
    query : InProcessQuery
        A query that may still be running.
    """
    # The read was given up, so its error has nobody to go to.
    with contextlib.suppress(Exception):
        query.fetch_blocking()


def _keep_until_ended(query: InProcessQuery) -> None:
    """Hold a query that the read stopped waiting for until polars ends it.

    Parameters
    ----------
    query : InProcessQuery
        A cancelled query (or one whose wait was interrupted).

    Notes
    -----
    Polars 2.0.0 aborts the whole process when a query that is still running
    ends after its ``InProcessQuery`` was dropped (a panic in
    ``exitable.rs`` on sending the result to the dropped receiver, which
    rayon turns into an abort). ``cancel`` stops a query only "at the
    earliest convenience", so a cancelled read hands its query to a daemon
    thread that holds it until it ends, and returns at once.
    """
    threading.Thread(
        target=_wait_for_end,
        args=(query,),
        name="large-table-cancelled-read",
        daemon=True,
    ).start()


def _cell_texts(column: pl.Series) -> list[str | None]:
    """Return the cells of a column as the data table shows them.

    Parameters
    ----------
    column : pl.Series
        Cells of one column.

    Returns
    -------
    list[str | None]
        ``format_value`` of each value, and ``None`` for a missing value.
    """
    return [
        None if value is None else format_value(value) for value in column.to_list()
    ]


class LargeTableReader:
    """Reads ranges of rows by ranges of columns of a table as JSON values.

    ``read``, ``cancel``, and ``info`` may be called at the same time from
    different threads (such as the threads of a web server).

    Parameters
    ----------
    source : pl.LazyFrame or Sequence[str | os.PathLike[str]]
        The table: a lazy frame, or the paths of Parquet files read as one
        table in their order (``pl.scan_parquet``, made once here).
    cache_dir : str or os.PathLike[str]
        Existing directory that the application gives for the caches of
        sorts and filters. Nothing is written to it yet.
    cache_key : str or None
        Key of the data of a lazy frame, for those caches. Required with a
        lazy frame; a list of files has its key from the files themselves,
        so it must be ``None`` then.

    Raises
    ------
    TypeError
        If ``source`` is neither a lazy frame nor a sequence of paths.
    ValueError
        If the list of files is empty, ``cache_dir`` is not an existing
        directory, ``cache_key`` is ``None`` or empty with a lazy frame, or
        ``cache_key`` is given with a list of files.

    Notes
    -----
    The schema and the number of rows are read once here; ``info`` returns
    them without reading the table again.
    """

    def __init__(
        self,
        source: pl.LazyFrame | Sequence[str | os.PathLike[str]],
        *,
        cache_dir: str | os.PathLike[str],
        cache_key: str | None = None,
    ) -> None:
        if isinstance(source, pl.LazyFrame):
            if not cache_key:
                raise ValueError("cache_key is required with a LazyFrame")
            lazy = source
        elif isinstance(source, Sequence) and not isinstance(source, str | bytes):
            if not source:
                raise ValueError("source must name at least one Parquet file")
            if cache_key is not None:
                raise ValueError("cache_key must be None with a list of files")
            lazy = pl.scan_parquet([os.fspath(path) for path in source])
        else:
            raise TypeError(
                f"source must be a LazyFrame or a list of paths, not {type(source).__name__}"
            )
        directory = Path(cache_dir)
        if not directory.is_dir():
            raise ValueError(f"cache_dir must be an existing directory: {directory}")

        self._lazy = lazy
        self._cache_dir = directory
        self._cache_key = cache_key
        schema = lazy.collect_schema()
        self._info = TableInfo(
            total_rows=lazy.select(pl.len()).collect().item(),
            columns=tuple(
                ColumnInfo(name=name, type=dtype_label(dtype))
                for name, dtype in schema.items()
            ),
        )
        self._running: dict[int, _RunningRead] = {}
        self._lock = threading.Lock()

    @property
    def cache_dir(self) -> Path:
        """Directory for the caches of sorts and filters.

        Returns
        -------
        Path
            ``cache_dir`` as given.
        """
        return self._cache_dir

    @property
    def cache_key(self) -> str | None:
        """Key of the data of a lazy frame for the caches.

        Returns
        -------
        str or None
            ``cache_key`` as given; ``None`` for a list of files.
        """
        return self._cache_key

    def info(self) -> TableInfo:
        """Return the size of the table and its columns.

        Returns
        -------
        TableInfo
            Rows and every column (name and type) of the table, read once
            when the reader was made.
        """
        return self._info

    def read(self, request: ReadRequest) -> ReadResponse | CancelledResponse:
        """Read a range of rows by a range of columns.

        Parameters
        ----------
        request : ReadRequest
            The ranges to read. Ranges past the end of the table are cut.

        Returns
        -------
        ReadResponse or CancelledResponse
            The cells, or ``CancelledResponse`` as soon as ``cancel`` is
            called with ``request.seq`` while the read runs (without waiting
            for polars to stop).

        Raises
        ------
        Exception
            What polars raises while reading (a file that cannot be read,
            and so on).
        """
        info = self._info
        rows = _cut(request.rows, info.total_rows)
        columns = info.columns[slice(*_cut(request.columns, info.total_columns))]
        names = [column.name for column in columns]
        if rows[0] == rows[1] or not names:
            cells: list[list[str | None]] = [[] for _ in names]
        else:
            frame = self._collect(request.seq, names, rows)
            if frame is None:
                return CancelledResponse(seq=request.seq)
            cells = [_cell_texts(frame.get_column(name)) for name in names]
        return ReadResponse(
            seq=request.seq,
            total_rows=info.total_rows,
            total_columns=info.total_columns,
            rows=rows,
            columns=columns,
            cells=cells,
        )

    def _collect(
        self, seq: int, names: list[str], rows: tuple[int, int]
    ) -> pl.DataFrame | None:
        """Collect the columns of a range of rows in the background.

        Parameters
        ----------
        seq : int
            ``seq`` of the request, by which ``cancel`` finds the read.
        names : list[str]
            Columns to read.
        rows : tuple[int, int]
            Rows ``[start, stop)`` to read, within the table.

        Returns
        -------
        pl.DataFrame or None
            The cells, or ``None`` when the read was cancelled.
        """
        query = (
            self._lazy.select(names)
            .slice(rows[0], rows[1] - rows[0])
            .collect(background=True)
        )
        running = _RunningRead(query=query)
        with self._lock:
            self._running[seq] = running
        ended = False
        try:
            while not running.cancelled.is_set():
                try:
                    frame = query.fetch()
                except Exception:
                    ended = True
                    if self._settle(seq, running):
                        raise
                    return None
                if frame is not None:
                    ended = True
                    return frame if self._settle(seq, running) else None
                running.cancelled.wait(POLL_INTERVAL)
            return None
        finally:
            if not ended:
                self._settle(seq, running)
                _keep_until_ended(query)

    def _settle(self, seq: int, running: _RunningRead) -> bool:
        """Decide whether a read ends with its result or as cancelled.

        Parameters
        ----------
        seq : int
            ``seq`` of the request.
        running : _RunningRead
            The read.

        Returns
        -------
        bool
            ``False`` if ``cancel`` took the read first; otherwise ``True``,
            after the read is removed from the running reads so that a later
            ``cancel`` of ``seq`` finds nothing.

        Notes
        -----
        ``cancel`` takes a read and marks it under the same lock, so a read
        whose result arrives while it is cancelled is either cancelled
        (``cancel`` returns ``True``) or ended (``cancel`` returns
        ``False``), never both.
        """
        with self._lock:
            if running.cancelled.is_set():
                return False
            if self._running.get(seq) is running:
                del self._running[seq]
            return True

    def cancel(self, seq: int) -> bool:
        """Cancel the read of a ``seq`` that is running.

        Parameters
        ----------
        seq : int
            ``seq`` of the read request.

        Returns
        -------
        bool
            ``True`` if a read of ``seq`` was running and is now cancelled;
            ``False`` (doing nothing) if none was running, because it ended
            or never started.

        Notes
        -----
        Of two reads of the same ``seq`` at the same time, the later one
        replaces the earlier: this cancels the later one.
        """
        with self._lock:
            running = self._running.pop(seq, None)
            if running is None:
                return False
            running.cancelled.set()
        running.query.cancel()
        return True

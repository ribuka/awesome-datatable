"""Reading cells and column summaries of a large table with polars.

This is the only module of the package that imports polars and
``awesome_datatable``; the package does not re-export it.
"""

from __future__ import annotations

import contextlib
import os
import threading
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path

import polars as pl
from polars.lazyframe.in_process import InProcessQuery

from awesome_datatable.counts import counts_by_value, value_counts
from awesome_datatable.formatting import dtype_label, format_value
from awesome_datatable.histograms import (
    Histogram,
    bin_kind,
    count_column_histograms,
    has_top_values,
)

from .messages import (
    CancelledResponse,
    ColumnInfo,
    ColumnStatsRequest,
    ColumnStatsResponse,
    ReadRequest,
    ReadResponse,
    StatsBin,
    StatsHistogram,
    StatsValue,
    TableInfo,
)

# Seconds between two looks at a running read or summary and its cancel mark.
POLL_INTERVAL = 0.005
# Most values of a categorical, enum, or boolean column in its summary.
MAX_VALUES = 1000


@dataclass(eq=False)
class _Running:
    """A read or a column summary in progress and its cancel mark.

    Parameters
    ----------
    query : InProcessQuery or None
        The polars query of a read, running in the background; ``None`` for
        a column summary, whose counting goes on when it is cancelled.
    cancelled : threading.Event
        Set when the request is cancelled.
    """

    query: InProcessQuery | None
    cancelled: threading.Event = field(default_factory=threading.Event)


@dataclass(eq=False)
class _StatsJob:
    """The counting of a column's summary, shared by the requests for it.

    Parameters
    ----------
    done : threading.Event
        Set when the counting has ended, with a result or an error.
    result : ColumnStatsResponse or None
        The summary (its ``seq`` is 0; each request gets its own).
    error : Exception or None
        What the counting raised.
    """

    done: threading.Event = field(default_factory=threading.Event)
    result: ColumnStatsResponse | None = None
    error: Exception | None = None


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

    ``read``, ``column_stats``, ``cancel``, and ``info`` may be called at the
    same time from different threads (such as the threads of a web server).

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
        self._schema = schema
        self._running: dict[int, _Running] = {}
        self._lock = threading.Lock()
        # Summaries by column position, counted or being counted.
        self._stats: dict[int, _StatsJob] = {}
        self._stats_lock = threading.Lock()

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
        running = _Running(query=query)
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

    def column_stats(
        self, request: ColumnStatsRequest
    ) -> ColumnStatsResponse | CancelledResponse:
        """Return the summary of a column over every row.

        The summary does not depend on the filters, so each column is
        counted once in the reader's life: a later request for it returns
        the summary kept, and a request while it is being counted waits for
        that counting instead of starting another.

        Parameters
        ----------
        request : ColumnStatsRequest
            The column, by its position in the input.

        Returns
        -------
        ColumnStatsResponse or CancelledResponse
            The summary, or ``CancelledResponse`` as soon as ``cancel`` is
            called with ``request.seq`` while it is counted. The counting
            goes on in its thread to the end and its summary is kept.

        Raises
        ------
        ValueError
            If ``request.column`` is not below the number of columns.
        Exception
            What polars raised while counting (a file that cannot be read,
            and so on); a later request counts the column again.
        """
        total = self._info.total_columns
        if request.column >= total:
            raise ValueError(f"column must be below {total}, not {request.column}")
        job = self._stats_job(request.column)
        if not job.done.is_set():
            running = _Running(query=None)
            with self._lock:
                self._running[request.seq] = running
            ended = False
            try:
                while not running.cancelled.is_set():
                    if job.done.wait(POLL_INTERVAL):
                        ended = True
                        break
            finally:
                kept = self._settle(request.seq, running)
            if not (ended and kept):
                return CancelledResponse(seq=request.seq)
        if job.error is not None:
            raise job.error
        assert job.result is not None
        return replace(job.result, seq=request.seq)

    def _stats_job(self, column: int) -> _StatsJob:
        """Return the counting of a column's summary, starting it if needed.

        Parameters
        ----------
        column : int
            Column, by its position in the input.

        Returns
        -------
        _StatsJob
            The counting kept for the column, or a new one running in a
            daemon thread.
        """
        with self._stats_lock:
            job = self._stats.get(column)
            if job is None:
                job = _StatsJob()
                self._stats[column] = job
                threading.Thread(
                    target=self._count_stats,
                    args=(column, job),
                    name="large-table-column-stats",
                    daemon=True,
                ).start()
        return job

    def _count_stats(self, column: int, job: _StatsJob) -> None:
        """Count a column's summary into its job, in the job's thread.

        Parameters
        ----------
        column : int
            Column, by its position in the input.
        job : _StatsJob
            Where the summary or the error goes. A job that fails is
            forgotten, so that a later request counts the column again.
        """
        try:
            job.result = self._summarize(column)
        except Exception as error:  # noqa: BLE001 - handed to the requests waiting for it
            job.error = error
            with self._stats_lock:
                if self._stats.get(column) is job:
                    del self._stats[column]
        finally:
            job.done.set()

    def _summarize(self, column: int) -> ColumnStatsResponse:
        """Count the summary of a column over every row.

        Parameters
        ----------
        column : int
            Column, by its position in the input, within the table.

        Returns
        -------
        ColumnStatsResponse
            The summary with ``seq`` 0: the histogram of a column that
            ``bin_kind`` cuts (``count_column_histograms``, as the htmx
            table counts it), the values of one that ``has_top_values``
            (the most frequent first, ties by value, at most
            ``MAX_VALUES``), and the missing values of every column.
        """
        info = self._info.columns[column]
        name = info.name
        dtype = self._schema[name]
        lazy = self._lazy.select(name)
        topped = has_top_values(dtype)
        counted = (
            lazy.select(
                pl.col(name).null_count().alias("nulls"),
                *([value_counts(name).alias("values")] if topped else []),
            )
            .collect()
            .row(0, named=True)
        )

        histogram = None
        if bin_kind(dtype) is not None:
            found = count_column_histograms(lazy, [name], {name: dtype}).get(name)
            if isinstance(found, Histogram):
                histogram = StatsHistogram(
                    kind=found.kind,
                    minimum=found.minimum,
                    maximum=found.maximum,
                    bins=tuple(
                        StatsBin(item.lower, item.upper, item.count, in_filter=True)
                        for item in found.bins
                    ),
                )
        values = None
        others = 0
        if topped:
            pairs = sorted(
                counts_by_value(counted["values"]).items(),
                key=lambda pair: (-pair[1], pair[0]),
            )
            values = tuple(
                StatsValue(value, count, in_filter=True) for value, count in pairs[:MAX_VALUES]
            )
            others = sum(count for _, count in pairs[MAX_VALUES:])
        return ColumnStatsResponse(
            seq=0,
            column=info,
            rows=self._info.total_rows,
            nulls=counted["nulls"],
            histogram=histogram,
            values=values,
            others=others,
        )

    def _settle(self, seq: int, running: _Running) -> bool:
        """Decide whether a request ends with its result or as cancelled.

        Parameters
        ----------
        seq : int
            ``seq`` of the request.
        running : _Running
            The read or the column summary.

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
        """Cancel the read or the column summary of a ``seq`` that is running.

        Reads and summaries share the sequence of ``seq``: a cancel finds
        either.

        Parameters
        ----------
        seq : int
            ``seq`` of the read or column stats request.

        Returns
        -------
        bool
            ``True`` if a request of ``seq`` was running and is now
            cancelled; ``False`` (doing nothing) if none was running, because
            it ended or never started.

        Notes
        -----
        A cancelled read stops its polars query; a cancelled summary only
        stops waiting, and its counting goes on to keep the summary. Of two
        requests of the same ``seq`` at the same time, the later one
        replaces the earlier: this cancels the later one.
        """
        with self._lock:
            running = self._running.pop(seq, None)
            if running is None:
                return False
            running.cancelled.set()
        if running.query is not None:
            running.query.cancel()
        return True

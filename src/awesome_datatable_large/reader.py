"""Reading cells and column summaries of a large table with polars.

This is the only module of the package that imports polars and
``awesome_datatable``; the package does not re-export it.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import os
import secrets
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Literal

import polars as pl
from polars.io.plugins import register_io_source
from polars.lazyframe.in_process import InProcessQuery

from awesome_datatable.counts import counts_by_value, value_counts
from awesome_datatable.formatting import dtype_label, format_value
from awesome_datatable.histograms import (
    ColumnHistogram,
    Histogram,
    TopValue,
    TopValues,
    bin_kind,
    count_column_histograms,
    has_top_values,
    mark_histograms,
)
from awesome_datatable.query import filter_condition
from awesome_datatable.state import Bound, TableState, parse_bound

from .messages import (
    CancelledResponse,
    ColumnInfo,
    ColumnStatsRequest,
    ColumnStatsResponse,
    CopyState,
    ReadRequest,
    ReadResponse,
    StatsBin,
    StatsHistogram,
    StatsValue,
    TableInfo,
    View,
    ViewFilters,
)

# Seconds between two looks at a running read or summary and its cancel mark.
POLL_INTERVAL = 0.005
# Most values of a categorical, enum, or boolean column in its summary.
MAX_VALUES = 1000
# Version of the form of the cache files, part of their key: a new form gets
# new names instead of reading the files of the old one.
CACHE_FORMAT = 1
# Name of the row number column, and the prefix added while it collides with
# a column used.
ROW_NUMBER = "__row__"
# Name of the column of the expression filter's result, and the prefix added
# while it collides with a column of the table.
EXPRESSION_RESULT = "__expression__"
# Rows between two row numbers of a view that are still read as one slice of
# the table (docs/spec.md, "並べ替えた順の読み出し（2-6）").
SLICE_GAP = 1024
# Rows of a row group of the copy of the table that sorted and filtered views
# read their rows from (docs/spec.md, "並べ替えた順の写し（#57）").
COPY_ROW_GROUP = 16_384
# Last part of the name of a copy of the table, after its two hashes.
COPY_SUFFIX = ".copy.parquet"
# Rows of the table that the making of the copy in the background takes at a
# time; it takes the next ones only once no read has run for
# ``COPY_RESUME_DELAY`` seconds, so that reads do not share the CPU with it
# (docs/spec.md, "写しを作っている間の読み出し（#73）").
COPY_BATCH = 1_048_576
COPY_RESUME_DELAY = 0.5
# Polars threads below which the copy is made without the waits for the reads:
# the batches are taken on a polars thread (``_copy_batches``), which waits
# there, and each batch is read on another one.
COPY_WAIT_THREADS = 2
# When a reader makes the copy of the table (``LargeTableReader``'s
# ``copy_mode``): in the background from the start, in the first sorted read,
# or never (docs/spec.md, "並べ替えた順の写し（#57）").
CopyMode = Literal["background", "on_sort", "never"]
COPY_MODES: tuple[CopyMode, ...] = ("background", "on_sort", "never")

# Held while a copy is made in the background in this process: each one holds
# a polars thread while it waits, so the copies of several readers would hold
# them all and leave none for the reads and the batches.
_BACKGROUND_COPY = threading.Lock()

# The logger of the component, which warns of a copy that cannot be made.
_LOGGER = logging.getLogger("awesome_datatable_large")

# The filters each kind of column takes (``ColumnInfo.filter``), as the data
# table's ``FILTER_PREFIXES``.
_FILTER_USES: dict[str, tuple[str, ...]] = {
    "text": ("text", "choice"),
    "equals": ("choice",),
    "ranges": ("number", "datetime"),
    "nulls": ("text", "choice", "number", "datetime"),
}


class _CopyStopped(Exception):
    """Raised in the making of the copy in the background once ``close`` is called."""


@dataclass(eq=False)
class _Running:
    """A read or a column summary in progress and its cancel mark.

    Parameters
    ----------
    queries : list[InProcessQuery]
        The polars queries the request started, running in the background;
        none for a column summary, whose counting goes on when it is
        cancelled.
    cancelled : threading.Event
        Set when the request is cancelled.
    """

    queries: list[InProcessQuery] = field(default_factory=list)
    cancelled: threading.Event = field(default_factory=threading.Event)


@dataclass(frozen=True)
class _Page:
    """The rows of a read, before they are put in its response.

    Parameters
    ----------
    total : int
        Rows of the view (of the table without a sort or filter).
    rows : tuple[int, int]
        The rows read, ``[start, end)``, cut to ``total``.
    row_numbers : list[int]
        Their position in the input, in the view's order.
    cells : list[list[str or None]]
        The cells of each column read, as text.
    """

    total: int
    rows: tuple[int, int]
    row_numbers: list[int]
    cells: list[list[str | None]]


@dataclass(eq=False)
class _StatsJob:
    """The counting of a column's summary, shared by the requests for it.

    Parameters
    ----------
    done : threading.Event
        Set when the counting has ended, with a result or an error.
    result : ColumnStatsResponse or None
        The summary (its ``seq`` is 0; each request gets its own), with
        every bin and value in the filter.
    counted : ColumnHistogram or None
        The histogram or the values counted, as the data table keeps them,
        which the filters of a request mark (``mark_histograms``).
    error : Exception or None
        What the counting raised.
    """

    done: threading.Event = field(default_factory=threading.Event)
    result: ColumnStatsResponse | None = None
    counted: ColumnHistogram | None = None
    error: Exception | None = None


def filter_kind(dtype: pl.DataType) -> str | None:
    """Return the kind of filter a column type takes (``ColumnInfo.filter``).

    Parameters
    ----------
    dtype : pl.DataType
        Polars type of the column.

    Returns
    -------
    str or None
        ``"choice"`` for the types that show their values
        (``has_top_values``: categorical, enum, and boolean), ``"text"`` for
        ``pl.String``, ``"number"`` for a numeric type, ``"datetime"`` for
        ``pl.Date`` and ``pl.Datetime``, and ``None`` for the others, which
        can neither be filtered nor sorted.
    """
    if has_top_values(dtype):
        return "choice"
    if dtype == pl.String:
        return "text"
    if dtype.is_numeric():
        return "number"
    if isinstance(dtype, pl.Date | pl.Datetime):
        return "datetime"
    return None


def runs(rows: Sequence[int], gap: int) -> list[tuple[int, int]]:
    """Split ascending row numbers into the slices of the table to read.

    Parameters
    ----------
    rows : Sequence[int]
        Row numbers in ascending order.
    gap : int
        Rows two row numbers may be apart and still be read as one slice
        (with the rows between them); 1 keeps only consecutive rows
        together.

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


def _free_name(used: Sequence[str], name: str = ROW_NUMBER) -> str:
    """Return a name for an added column that no used column has.

    Parameters
    ----------
    used : Sequence[str]
        Names of the columns in the same frame.
    name : str
        Name wanted: ``ROW_NUMBER`` for the row numbers.

    Returns
    -------
    str
        ``name``, with ``_`` added in front while it is taken.
    """
    while name in used:
        name = f"_{name}"
    return name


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


# Locks of the renaming of the copies, one per table and cache directory,
# shared by every reader of the process (``_publish_lock``).
_PUBLISH_LOCKS: dict[str, threading.Lock] = {}
_PUBLISH_LOCKS_LOCK = threading.Lock()


def _publish_lock(path: Path) -> threading.Lock:
    """Return the lock of the renaming of the copies of a table.

    Parameters
    ----------
    path : Path
        A copy (``LargeTableReader.copy_path``).

    Returns
    -------
    threading.Lock
        The same lock for every copy of the same table (source hash) in the
        same directory, in every reader of the process.
    """
    key = os.path.normcase(os.path.abspath(path.parent / path.name.split(".", 1)[0]))
    with _PUBLISH_LOCKS_LOCK:
        return _PUBLISH_LOCKS.setdefault(key, threading.Lock())


def _is_current(reader: LargeTableReader, path: Path) -> bool:
    """Return whether a copy is still the copy of the reader's files.

    Parameters
    ----------
    reader : LargeTableReader
        The reader that made it.
    path : Path
        The copy.

    Returns
    -------
    bool
        Whether ``copy_path`` is ``path`` now; ``False`` when the files
        cannot be read.
    """
    try:
        return reader.copy_path() == path
    except OSError:
        return False


def _digest(value: object) -> str:
    """Return the SHA-256 of a JSON value, as the names of the caches use it.

    Parameters
    ----------
    value : object
        A value ``json.dumps`` writes.

    Returns
    -------
    str
        The hash in hex of the JSON (keys sorted, no spaces, UTF-8).
    """
    text = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode()).hexdigest()


def _temporary_of(path: Path) -> Path:
    """Return a new temporary file beside a cache or a copy.

    Parameters
    ----------
    path : Path
        The file to make.

    Returns
    -------
    Path
        ``<name without .parquet>.<16 random hex digits>.tmp`` in the same
        directory.
    """
    return path.with_name(f"{path.name.removesuffix('.parquet')}.{secrets.token_hex(8)}.tmp")


def _warn_copy_failed(path: Path, error: Exception) -> None:
    """Log that the copy of a table could not be made, at ``WARNING``.

    Parameters
    ----------
    path : Path
        The copy (``LargeTableReader.copy_path``).
    error : Exception
        What its making raised; logged with its traceback.
    """
    _LOGGER.warning(
        "could not make the copy of the table %s (reads read the table itself): %r",
        path,
        error,
        exc_info=error,
    )


def _remove_older_copies(path: Path) -> None:
    """Remove the copies of older versions of the same table beside a new copy.

    Parameters
    ----------
    path : Path
        A copy just made (``LargeTableReader.copy_path``).

    Notes
    -----
    The copies of a table share the source hash, the first part of their
    name, and differ in the version hash. Only files of that form in the
    same directory (``cache_dir``) are removed; a file that cannot be
    removed (for example one another reader still reads) is left.
    """
    source = path.name.split(".", 1)[0]
    for older in path.parent.glob(f"{source}.*{COPY_SUFFIX}"):
        if older.name != path.name and len(older.name.split(".")) == 4:
            with contextlib.suppress(OSError):
                older.unlink()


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


def _remove_when_ended(query: InProcessQuery, path: Path) -> None:
    """Wait for a query that writes a file to end, then remove the file.

    Parameters
    ----------
    query : InProcessQuery
        A cancelled query writing ``path``.
    path : Path
        The temporary file it writes.
    """
    _wait_for_end(query)
    with contextlib.suppress(OSError):
        path.unlink(missing_ok=True)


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


def _stop_unended(
    started: Sequence[InProcessQuery],
    results: Sequence[pl.DataFrame | None],
    failed: set[int],
    leftover: Path | None,
) -> None:
    """Cancel the queries of a wait that did not end, and leave them to threads.

    Parameters
    ----------
    started : Sequence[InProcessQuery]
        The queries of the wait.
    results : Sequence[pl.DataFrame or None]
        The result of each query, ``None`` for one not fetched.
    failed : set[int]
        The queries that raised: polars panics when they are fetched again,
        so they are not handed to a thread that waits for them.
    leftover : Path or None
        A file the queries write, removed once polars has stopped them
        (``_remove_when_ended``); without one, the queries are held until
        they end (``_keep_until_ended``).
    """
    for index, query in enumerate(started):
        if results[index] is not None or index in failed:
            continue
        query.cancel()
        if leftover is None:
            _keep_until_ended(query)
        else:
            threading.Thread(
                target=_remove_when_ended,
                args=(query, leftover),
                name="large-table-cancelled-cache",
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
        sorts and filters: the row numbers of each view, one Parquet file
        per view. The reader writes only under it and never removes a cache;
        the application removes the directory when it wants (for example
        when it ends).
    cache_key : str or None
        Key of the data of a lazy frame, part of the names of its caches:
        give another key when the data changes. Required with a lazy frame;
        a list of files has its key from the files themselves (their
        absolute paths, sizes, and modification times), so it must be
        ``None`` then.
    compile_expression : Callable[[str], pl.Expr] or None
        Function of the application that turns the text of a view's
        expression filter (``ViewFilters.expression``) into a polars
        expression, raising ``ValueError`` with a message for the user when
        the text is not allowed. The reader never evaluates the text itself.
        ``None`` rejects every view with an expression filter.
    copy_mode : {"background", "on_sort", "never"}
        When to make the copy of the table that sorted and filtered views
        read their rows from (``copy_path``): ``"background"`` (the default)
        starts making it in a background thread here, and sorted reads read
        the table itself until it is made (the making waits while reads
        run, and goes on ``COPY_RESUME_DELAY`` seconds after the last one
        ends); ``"on_sort"`` makes it in the first sorted read, which
        ``cancel`` stops as the making of a cache. With either, a filter
        with no sort never makes the copy: it reads the copy once it exists,
        and the table itself until then. ``"never"`` neither makes nor reads
        a copy, even one of the same version already in ``cache_dir``:
        every read reads the table itself, and no older copy is removed.

    Raises
    ------
    TypeError
        If ``source`` is neither a lazy frame nor a sequence of paths.
    ValueError
        If the list of files is empty, ``cache_dir`` is not an existing
        directory, ``cache_key`` is ``None`` or empty with a lazy frame,
        ``cache_key`` is given with a list of files, or ``copy_mode`` is
        not one of ``COPY_MODES``.

    Notes
    -----
    The schema and the number of rows are read once here; ``info`` returns
    them without reading the table again. Call ``close`` to stop the making
    of the copy in the background (for example when the application ends).
    """

    def __init__(
        self,
        source: pl.LazyFrame | Sequence[str | os.PathLike[str]],
        *,
        cache_dir: str | os.PathLike[str],
        cache_key: str | None = None,
        compile_expression: Callable[[str], pl.Expr] | None = None,
        copy_mode: CopyMode = "background",
    ) -> None:
        if copy_mode not in COPY_MODES:
            raise ValueError(f"copy_mode must be one of {COPY_MODES}, not {copy_mode!r}")
        paths: list[str] | None = None
        if isinstance(source, pl.LazyFrame):
            if not cache_key:
                raise ValueError("cache_key is required with a LazyFrame")
            lazy = source
            rows_lazy = source
        elif isinstance(source, Sequence) and not isinstance(source, str | bytes):
            if not source:
                raise ValueError("source must name at least one Parquet file")
            if cache_key is not None:
                raise ValueError("cache_key must be None with a list of files")
            paths = [os.path.abspath(os.fspath(path)) for path in source]
            lazy = pl.scan_parquet(paths)
            # Rows are read by position as many small queries at the same
            # time (``_read_rows``): each query reads its columns one by one,
            # and the queries share the CPU (docs/spec.md,
            # "写しを作っている間の読み出し（#73）").
            rows_lazy = pl.scan_parquet(paths, parallel="none")
        else:
            raise TypeError(
                f"source must be a LazyFrame or a list of paths, not {type(source).__name__}"
            )
        directory = Path(cache_dir)
        if not directory.is_dir():
            raise ValueError(f"cache_dir must be an existing directory: {directory}")

        self._lazy = lazy
        # The table as reads take rows from it by position.
        self._lazy_rows = rows_lazy
        self._paths = paths
        self._cache_dir = directory
        self._cache_key = cache_key
        self._compile_expression = compile_expression
        schema = lazy.collect_schema()
        self._info = TableInfo(
            total_rows=lazy.select(pl.len()).collect().item(),
            columns=tuple(
                ColumnInfo(name=name, type=dtype_label(dtype), filter=filter_kind(dtype))
                for name, dtype in schema.items()
            ),
        )
        self._schema = schema
        self._kinds = {column.name: column.filter for column in self._info.columns}
        self._running: dict[int, _Running] = {}
        self._lock = threading.Lock()
        # Summaries by column position, counted or being counted.
        self._stats: dict[int, _StatsJob] = {}
        self._stats_lock = threading.Lock()
        # One lock per cache file being made, so that one request makes it
        # and the others for the same view wait for it.
        self._cache_locks: dict[str, threading.Lock] = {}
        self._cache_locks_lock = threading.Lock()
        # The copy of the table: when it is made (``copy_mode``), the state
        # of each copy this reader waits to make, makes, or failed to make,
        # by its name (``copy_state``; a failed one is not made again by
        # every read), the making in the background (its query, which
        # ``close`` stops), and its threads.
        self._copy_mode = copy_mode
        self._copy_states: dict[str, CopyState] = {}
        # The scan of the copy last read, by the name, size, and
        # modification time of its file (``_scan_copy``).
        self._copy_scan: tuple[tuple[str, int, int], pl.LazyFrame] | None = None
        self._background = _Running()
        self._background_threads: list[threading.Thread] = []
        # The reads running and when the last one ended, which the making of
        # the copy in the background waits for (``_yield_to_reads``).
        self._reads = 0
        self._last_read = float("-inf")
        self._reads_changed = threading.Condition(self._lock)
        if copy_mode == "background":
            self._start_copy()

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
            Rows and every column (name, type, and filter kind) of the
            table, read once when the reader was made.
        """
        return self._info

    def table_state(self, view: View) -> TableState:
        """Check a view against the table and return its filters as the data table's.

        Parameters
        ----------
        view : View
            Sort and filters of a request.

        Returns
        -------
        TableState
            A state with the view's ``text``, ``equals``, ``ranges`` (bounds
            read with ``parse_bound`` by the column's kind), and ``nulls``;
            its other fields keep their defaults.

        Raises
        ------
        ValueError
            If the view names an unknown column, sorts by a column that
            cannot be sorted (``ColumnInfo.filter`` is ``None``), uses a
            filter that the column's kind does not take, or has a bound that
            cannot be read.
        """
        if view.sort is not None:
            self._check_sort_column(view.sort.column)
        filters = view.filters
        self._check_filter_columns(filters)
        return TableState(
            text=dict(filters.text),
            equals=dict(filters.equals),
            ranges=self._parse_ranges(filters.ranges),
            nulls=dict(filters.nulls),  # type: ignore[arg-type]
        )

    def _check_sort_column(self, name: str) -> None:
        """Check that a view can be sorted by a column.

        Parameters
        ----------
        name : str
            The column of the view's sort.

        Raises
        ------
        ValueError
            If the column is unknown or cannot be sorted
            (``ColumnInfo.filter`` is ``None``).
        """
        if name not in self._kinds:
            raise ValueError(f"unknown sort column: {name!r}")
        if self._kinds[name] is None:
            raise ValueError(f"column {name!r} cannot be sorted")

    def _check_filter_columns(self, filters: ViewFilters) -> None:
        """Check that every filter of a view names a column of a kind it takes.

        Parameters
        ----------
        filters : ViewFilters
            The view's filters.

        Raises
        ------
        ValueError
            If a filter names an unknown column, or a column whose kind it
            does not take (``_FILTER_USES``).
        """
        for kind, entries in (
            ("text", filters.text),
            ("equals", filters.equals),
            ("ranges", filters.ranges),
            ("nulls", filters.nulls),
        ):
            for name in entries:
                if name not in self._kinds:
                    raise ValueError(f"unknown filter column in {kind}: {name!r}")
                if self._kinds[name] not in _FILTER_USES[kind]:
                    raise ValueError(
                        f"filter {kind} does not fit column {name!r} of kind {self._kinds[name]}"
                    )

    def _parse_ranges(
        self, ranges: dict[str, tuple[str | None, str | None]]
    ) -> dict[str, tuple[Bound, Bound]]:
        """Read the bounds of a view's range filters by their column's kind.

        Parameters
        ----------
        ranges : dict[str, tuple[str or None, str or None]]
            The bounds of each column as text, checked by
            ``_check_filter_columns``; ``None`` for an open bound.

        Returns
        -------
        dict[str, tuple[Bound, Bound]]
            The bounds read with ``parse_bound`` as a ``"datetime"`` for a
            datetime column and as a ``"number"`` otherwise.

        Raises
        ------
        ValueError
            If a bound cannot be read.
        """
        parsed: dict[str, tuple[Bound, Bound]] = {}
        for name, bounds in ranges.items():
            kind: Literal["number", "datetime"] = (
                "datetime" if self._kinds[name] == "datetime" else "number"
            )
            values = []
            for text in bounds:
                try:
                    values.append(None if text is None else parse_bound(text, kind))
                except ValueError as error:
                    raise ValueError(f"invalid bound for ranges.{name}: {text!r}") from error
            parsed[name] = (values[0], values[1])
        return parsed

    def expression_filter(self, view: View) -> pl.Expr | None:
        """Return the polars expression of a view's expression filter, checked.

        Parameters
        ----------
        view : View
            Sort and filters of a request.

        Returns
        -------
        pl.Expr or None
            What ``compile_expression`` returns for ``view.filters.expression``,
            or ``None`` when the view has no expression filter.

        Raises
        ------
        ValueError
            With a message for the user: ``"Expression filters are not
            available."`` without ``compile_expression``; the message of the
            ``ValueError`` that ``compile_expression`` raises; ``"The
            expression filter cannot be used: <polars' message>"`` when
            polars cannot evaluate the expression over the table's columns
            (an unknown column, types that cannot be compared, and so on);
            and ``"The expression filter must give true or false (it gives
            <type>)."`` when it does not give one ``Boolean`` column.

        Notes
        -----
        The expression is checked by evaluating it over an empty frame of
        the table's schema, so the check reads no row.
        """
        text = view.filters.expression
        if text is None:
            return None
        if self._compile_expression is None:
            raise ValueError("Expression filters are not available.")
        expression = self._compile_expression(text)
        try:
            schema = pl.LazyFrame(schema=self._schema).select(expression).collect().schema
        except pl.exceptions.PolarsError as error:
            lines = str(error).strip().splitlines()
            message = lines[0] if lines else type(error).__name__
            raise ValueError(f"The expression filter cannot be used: {message}") from error
        dtypes = list(schema.values())
        if len(dtypes) != 1:
            given = f"{len(dtypes)} columns"
        elif dtypes[0] != pl.Boolean:
            given = dtype_label(dtypes[0])
        else:
            return expression
        raise ValueError(f"The expression filter must give true or false (it gives {given}).")

    def cache_path(self, view: View) -> Path:
        """Return the file that holds, or will hold, the row numbers of a view.

        Parameters
        ----------
        view : View
            A view that sorts or filters.

        Returns
        -------
        Path
            ``<cache_dir>/<SHA-256 in hex>.parquet``: the hash of the JSON
            ``{"format", "source", "sort", "filters"}`` (``filters`` holds
            the text of the expression filter as it is; keys sorted, no
            spaces, UTF-8), where ``source`` is ``[[absolute path, size,
            st_mtime_ns], ...]`` of the files in their order, or the
            ``cache_key`` of a lazy frame.

        Raises
        ------
        OSError
            If a file of the table cannot be read (``os.stat``).
        """
        source: object
        if self._paths is None:
            source = self._cache_key
        else:
            source = []
            for path in self._paths:
                stat = os.stat(path)
                source.append([path, stat.st_size, stat.st_mtime_ns])
        key = {"format": CACHE_FORMAT, "source": source, **view.to_json()}
        return self._cache_dir / f"{_digest(key)}.parquet"

    def copy_path(self) -> Path:
        """Return the file that holds, or will hold, the copy of the table.

        Sorted and filtered views read their rows from this copy: every
        column of the table in the table's order, written again with row
        groups of ``COPY_ROW_GROUP`` rows (zstd), so that reading one row
        decodes a small row group (docs/spec.md, "並べ替えた順の写し（#57）",
        "フィルタだけの写しの読み出し（#75）"). One copy serves every view of
        the table; only sorted reads make it, a filter alone reads it once
        it exists.

        Returns
        -------
        Path
            ``<cache_dir>/<source hash>.<version hash>.copy.parquet``. The
            source hash is the SHA-256 of the JSON ``{"format", "paths"}``
            (the absolute paths of the files in their order) or ``{"format",
            "cache_key"}`` of a lazy frame; the version hash is that of
            ``{"format", "source", "copy"}``, where ``source`` is that of
            ``cache_path`` (with the sizes and modification times of the
            files) and ``copy`` is ``{"row_group": COPY_ROW_GROUP}``. A
            change of a file keeps the source hash and changes the version
            hash.

        Raises
        ------
        OSError
            If a file of the table cannot be read (``os.stat``).
        """
        source: object
        if self._paths is None:
            source = self._cache_key
            owner: dict[str, object] = {"format": CACHE_FORMAT, "cache_key": self._cache_key}
        else:
            source = []
            for path in self._paths:
                stat = os.stat(path)
                source.append([path, stat.st_size, stat.st_mtime_ns])
            owner = {"format": CACHE_FORMAT, "paths": self._paths}
        version = {"format": CACHE_FORMAT, "source": source, "copy": {"row_group": COPY_ROW_GROUP}}
        return self._cache_dir / f"{_digest(owner)}.{_digest(version)}{COPY_SUFFIX}"

    def copy_state(self) -> CopyState:
        """Return the state of the copy of the table, as this reader sees it.

        It returns at once, without waiting for a read or the copy; it may
        be called at any time, from any thread, also after ``close``.

        Returns
        -------
        CopyState
            The state of the copy of the files' current version
            (``copy_path``), from what this reader knows (docs/spec.md,
            "#95 で決めたこと"):

            - ``"ready"``: the copy exists, and sorted and filtered reads
              read it (made by this reader or by any other).
            - ``"waiting"``: the copy made in the background waits for its
              turn, while the copy of another reader in the process is
              being made (``_BACKGROUND_COPY``).
            - ``"building"``: this reader writes the copy (in the
              background, also while it waits for reads, or in a sorted
              read with ``copy_mode="on_sort"``).
            - ``"failed"``: this reader could not make the copy; it does
              not make it again, and reads read the table itself.
            - ``"none"``: none of these. There is no copy, and nothing in
              this reader makes it now: ``copy_mode="never"``,
              ``copy_mode="on_sort"`` before the first sorted read, a copy
              removed from outside or one of files that changed (until the
              next sorted read starts it again), the copy stopped by
              ``close``, or files that cannot be read (``os.stat``).
        """
        if self._copy_mode == "never":
            return "none"
        try:
            path = self.copy_path()
        except OSError:
            return "none"
        # The state first: it is left only after the copy is renamed to its
        # name, so a copy that ends meanwhile is found by the look below.
        with self._lock:
            state = self._copy_states.get(path.name, "none")
        return "ready" if path.exists() else state

    def close(self) -> None:
        """Stop making the copy of the table in the background, and wait for it.

        Returns once polars has stopped and the temporary file is removed (a
        copy made already is kept). Reads go on after ``close``; a sorted
        read whose copy is missing then reads the table itself, or makes the
        copy when the reader was made with ``copy_mode="on_sort"``, and a
        filtered read with no sort reads the table itself. With
        ``copy_mode="never"`` there is nothing to stop. Calling it again
        does nothing.
        """
        with self._lock:
            self._background.cancelled.set()
            self._reads_changed.notify_all()
            queries = list(self._background.queries)
            threads = list(self._background_threads)
        for query in queries:
            query.cancel()
        for thread in threads:
            thread.join()

    def read(self, request: ReadRequest) -> ReadResponse | CancelledResponse:
        """Read a range of rows by a range of columns.

        Parameters
        ----------
        request : ReadRequest
            The ranges to read. Ranges past the end of the table (or of the
            view) are cut. With a view that sorts or filters, its row
            numbers are read from its cache, which is made first when it is
            missing.

        Returns
        -------
        ReadResponse or CancelledResponse
            The cells, or ``CancelledResponse`` as soon as ``cancel`` is
            called with ``request.seq`` while the read (or the making of its
            cache) runs, without waiting for polars to stop.

        Raises
        ------
        ValueError
            If the view does not fit the table (``table_state``) or its
            expression filter is rejected (``expression_filter``).
        Exception
            What polars raises while reading (a file that cannot be read,
            and so on).

        Notes
        -----
        The making of the copy in the background waits while reads run
        (``_yield_to_reads``).
        """
        with self._lock:
            self._reads += 1
        try:
            return self._read_request(request)
        finally:
            with self._lock:
                self._reads -= 1
                self._last_read = time.monotonic()
                self._reads_changed.notify_all()

    def _read_request(self, request: ReadRequest) -> ReadResponse | CancelledResponse:
        """Read a request, as ``read`` without counting it as running.

        Parameters
        ----------
        request : ReadRequest
            The ranges to read.

        Returns
        -------
        ReadResponse or CancelledResponse
            As ``read``.
        """
        state = self.table_state(request.view) if request.view else None
        expression = self.expression_filter(request.view)
        running = _Running()
        with self._lock:
            self._running[request.seq] = running
        try:
            response = self._read(request, state, expression, running)
        except Exception:
            if self._settle(request.seq, running):
                raise
            return CancelledResponse(seq=request.seq)
        if response is None or not self._settle(request.seq, running):
            return CancelledResponse(seq=request.seq)
        return response

    def _read(
        self,
        request: ReadRequest,
        state: TableState | None,
        expression: pl.Expr | None,
        running: _Running,
    ) -> ReadResponse | None:
        """Read the cells of a request, or return ``None`` once it is cancelled.

        Parameters
        ----------
        request : ReadRequest
            The ranges and the view.
        state : TableState or None
            The view's filters, checked; ``None`` without a sort or filter.
        expression : pl.Expr or None
            The view's expression filter, checked; ``None`` without one.
        running : _Running
            The read, by which ``cancel`` stops its queries.

        Returns
        -------
        ReadResponse or None
            The cells, or ``None`` when the read was cancelled.
        """
        info = self._info
        columns = info.columns[slice(*_cut(request.columns, info.total_columns))]
        names = [column.name for column in columns]
        if state is None:
            page = self._read_in_order(request.rows, names, running)
        else:
            page = self._read_in_view(request, state, expression, names, running)
        if page is None:
            return None
        return ReadResponse(
            seq=request.seq,
            total_rows=page.total,
            total_columns=info.total_columns,
            rows=page.rows,
            columns=columns,
            cells=page.cells,
            row_numbers=page.row_numbers,
            copy_state=self.copy_state(),
        )

    def _read_in_order(
        self, rows: tuple[int, int], names: list[str], running: _Running
    ) -> _Page | None:
        """Read rows of the table in its order, without a sort or filter.

        Parameters
        ----------
        rows : tuple[int, int]
            The rows asked for, ``[start, end)``.
        names : list[str]
            Columns to read.
        running : _Running
            The read, by which ``cancel`` stops its query.

        Returns
        -------
        _Page or None
            The rows, or ``None`` when the read was cancelled.
        """
        total = self._info.total_rows
        cut = _cut(rows, total)
        row_numbers = list(range(*cut))
        if cut[0] == cut[1] or not names:
            return _Page(total, cut, row_numbers, [[] for _ in names])
        query = self._lazy_rows.select(names).slice(cut[0], cut[1] - cut[0])
        frames = self._wait(running, [query])
        if frames is None:
            return None
        cells = [_cell_texts(frames[0].get_column(name)) for name in names]
        return _Page(total, cut, row_numbers, cells)

    def _read_in_view(
        self,
        request: ReadRequest,
        state: TableState,
        expression: pl.Expr | None,
        names: list[str],
        running: _Running,
    ) -> _Page | None:
        """Read rows of a view through the cache of its row numbers.

        Parameters
        ----------
        request : ReadRequest
            The ranges and the view.
        state : TableState
            The view's filters, checked.
        expression : pl.Expr or None
            The view's expression filter, checked; ``None`` without one.
        names : list[str]
            Columns to read.
        running : _Running
            The read, by which ``cancel`` stops its queries.

        Returns
        -------
        _Page or None
            The rows, or ``None`` when the read was cancelled.
        """
        path = self._cache(request.view, state, expression, running)
        if path is None:
            return None
        table = self._table_for_read(request.view, running)
        if table is None:
            return None
        numbers = pl.scan_parquet(path)
        counted = self._wait(running, [numbers.select(pl.len())])
        if counted is None:
            return None
        total = counted[0].item()
        rows = _cut(request.rows, total)
        row_numbers = self._view_row_numbers(numbers, rows, running)
        if row_numbers is None:
            return None
        cells = self._cells_of_rows(running, table, names, row_numbers)
        if cells is None:
            return None
        return _Page(total, rows, row_numbers, cells)

    def _table_for_read(self, view: View, running: _Running) -> pl.LazyFrame | None:
        """Return the table that a read of a view takes its cells from.

        Parameters
        ----------
        view : View
            The view read.
        running : _Running
            The read, by which ``cancel`` stops the making of the copy.

        Returns
        -------
        pl.LazyFrame or None
            The copy of the table (``_copy_for_read``) when the read can
            have it, the table itself otherwise, or ``None`` when the read
            was cancelled while it made the copy or waited for it. A view
            with no sort (a filter alone) reads the copy only when it exists,
            and never starts or makes it (docs/spec.md, "フィルタだけの写しの
            読み出し（#75）").
        """
        copy = self._copy_for_read(running, make=view.sort is not None)
        if copy is False:
            return None
        if copy is None:
            return self._lazy_rows
        return self._scan_copy(copy)

    def _scan_copy(self, path: Path) -> pl.LazyFrame:
        """Return the scan of the copy of the table, made once per version of the file.

        The copy has many row groups (one per ``COPY_ROW_GROUP`` rows), so
        its footer is large (about 30MB on 100 million rows by 60 columns),
        and a new scan reads it again at every read. A scan kept here reads
        it once (docs/spec.md, "フィルタだけの写しの読み出し（#75）").

        Parameters
        ----------
        path : Path
            The copy (``copy_path``), which existed a moment ago.

        Returns
        -------
        pl.LazyFrame
            ``pl.scan_parquet(path, parallel="none")``, kept for the name,
            size, and modification time of the file; the table itself when
            the file is gone.
        """
        try:
            stat = path.stat()
        except FileNotFoundError:
            # Removed by a copy of a newer version of the files.
            return self._lazy_rows
        key = (path.name, stat.st_size, stat.st_mtime_ns)
        with self._lock:
            if self._copy_scan is not None and self._copy_scan[0] == key:
                return self._copy_scan[1]
        scan = pl.scan_parquet(path, parallel="none")
        with self._lock:
            self._copy_scan = (key, scan)
        return scan

    def _view_row_numbers(
        self, numbers: pl.LazyFrame, rows: tuple[int, int], running: _Running
    ) -> list[int] | None:
        """Read the row numbers of a span of a view from its cache.

        Parameters
        ----------
        numbers : pl.LazyFrame
            The cache of the view's row numbers.
        rows : tuple[int, int]
            The span, ``[start, end)``, cut to the view's rows.
        running : _Running
            The read, by which ``cancel`` stops its query.

        Returns
        -------
        list[int] or None
            The row numbers in the view's order (none for an empty span),
            or ``None`` when the read was cancelled.
        """
        if rows[0] >= rows[1]:
            return []
        found = self._wait(running, [numbers.slice(rows[0], rows[1] - rows[0])])
        if found is None:
            return None
        return found[0].to_series().to_list()

    def _cells_of_rows(
        self,
        running: _Running,
        table: pl.LazyFrame,
        names: list[str],
        row_numbers: list[int],
    ) -> list[list[str | None]] | None:
        """Read the cells of rows by their row numbers, as text.

        Parameters
        ----------
        running : _Running
            The read, by which ``cancel`` stops its queries.
        table : pl.LazyFrame
            The table, or its copy (``_table_for_read``).
        names : list[str]
            Columns to read.
        row_numbers : list[int]
            Rows to read, in the view's order.

        Returns
        -------
        list[list[str or None]] or None
            The cells of each column, or ``None`` when the read was
            cancelled.
        """
        if not row_numbers or not names:
            return [[] for _ in names]
        try:
            frame = self._read_rows(running, table, names, row_numbers)
        except FileNotFoundError:
            # The copy was removed by a copy of a newer version of the files
            # since this read found it: read the table.
            if table is self._lazy_rows:
                raise
            frame = self._read_rows(running, self._lazy_rows, names, row_numbers)
        if frame is None:
            return None
        return [_cell_texts(frame.get_column(name)) for name in names]

    def _read_rows(
        self,
        running: _Running,
        table: pl.LazyFrame,
        names: list[str],
        row_numbers: list[int],
    ) -> pl.DataFrame | None:
        """Read the rows of a view by their row numbers, in the view's order.

        The row numbers are sorted and cut into slices of rows less than
        ``SLICE_GAP`` apart (``runs``); each slice is read with
        ``table.select(<columns>).slice(start, n)`` as a query of its own,
        all at the same time, and the rows not asked for are dropped
        (docs/spec.md, "並べ替えた順の読み出し（2-6）").

        Parameters
        ----------
        running : _Running
            The read, by which ``cancel`` stops its queries.
        table : pl.LazyFrame
            The table, or its copy (``copy_path``), in the table's order.
        names : list[str]
            Columns to read.
        row_numbers : list[int]
            Rows to read, by their position in the input, in the view's
            order (each at most once).

        Returns
        -------
        pl.DataFrame or None
            The columns of the rows in the order of ``row_numbers``, or
            ``None`` when the read was cancelled.
        """
        row = _free_name(names)
        ordered = sorted(row_numbers)
        queries = [
            table.select(names)
            .slice(start, length)
            .with_row_index(row, offset=start)
            .with_columns(pl.col(row).cast(pl.UInt64))
            for start, length in runs(ordered, SLICE_GAP)
        ]
        frames = self._wait(running, queries)
        if frames is None:
            return None
        wanted = pl.Series(row, row_numbers, dtype=pl.UInt64)
        found = pl.concat(frames).filter(pl.col(row).is_in(wanted.implode()))
        return (
            wanted.to_frame()
            .join(found, on=row, how="left", maintain_order="left")
            .drop(row)
        )

    def _copy_for_read(
        self, running: _Running, *, make: bool
    ) -> Path | Literal[False] | None:
        """Return the copy of the table for a read, if it can have it.

        Parameters
        ----------
        running : _Running
            The read, by which ``cancel`` stops the making of the copy.
        make : bool
            Whether the read may start or make the copy when it is missing
            (a sorted read); ``False`` only uses the copy that exists (a
            filter alone).

        Returns
        -------
        Path or False or None
            The copy when it is made (made here first with
            ``copy_mode="on_sort"`` and ``make``); ``None`` when the read
            uses the table itself (``copy_mode="never"``, or the copy is
            missing and ``make`` is ``False``, is being made in the
            background, or could not be made); ``False`` when the read was
            cancelled while it made the copy or waited for it.
        """
        if self._copy_mode == "never":
            return None
        try:
            path = self.copy_path()
        except OSError:
            return None
        if path.exists():
            return path
        if not make:
            return None
        if self._copy_mode == "background":
            # The files may have changed since the reader was made: make the
            # copy of their new version.
            self._start_copy()
            return None
        if self._copy_failed(path):
            return None
        return self._make_copy_for_read(path, running)

    def _copy_failed(self, path: Path) -> bool:
        """Return whether this reader failed to make a copy that is still missing.

        Parameters
        ----------
        path : Path
            The copy (``copy_path``).

        Returns
        -------
        bool
            ``True`` when the copy is not made again (``copy_state`` is
            ``"failed"``).
        """
        with self._lock:
            return self._copy_states.get(path.name) == "failed" and not path.exists()

    def _make_copy_for_read(self, path: Path, running: _Running) -> Path | Literal[False] | None:
        """Make the copy of the table for a sorted read, under the lock of its name.

        Parameters
        ----------
        path : Path
            The copy to make (``copy_path``).
        running : _Running
            The read, by which ``cancel`` stops the making of the copy.

        Returns
        -------
        Path or False or None
            As ``_copy_for_read``: the copy, made here or by another read
            that held the lock first; ``None`` when it could not be made or
            the files changed while it was made; ``False`` when the read was
            cancelled while it waited for the lock or made the copy.
        """
        lock = self._cache_lock(path.name)
        while not lock.acquire(timeout=POLL_INTERVAL):
            if running.cancelled.is_set():
                return False
        try:
            if path.exists():
                return path
            # Another read of this reader may have failed to make it while
            # this one waited.
            if self._copy_failed(path):
                return None
            return self._write_copy(path, running)
        finally:
            lock.release()

    def _write_copy(self, path: Path, running: _Running) -> Path | Literal[False] | None:
        """Write the copy of the table and publish it; the lock of its name is held.

        Parameters
        ----------
        path : Path
            The copy to make (``copy_path``), which does not exist.
        running : _Running
            The read, by which ``cancel`` stops the making of the copy.

        Returns
        -------
        Path or False or None
            As ``_make_copy_for_read``. The temporary file is removed when
            the copy fails or is not published; when the read is cancelled,
            ``_wait`` removes it once polars has stopped. ``copy_state`` is
            ``"building"`` meanwhile, and ``"failed"`` after a failure.
        """
        with self._lock:
            self._copy_states[path.name] = "building"
        failed = False
        temporary = _temporary_of(path)
        try:
            query = self._copy_query(temporary)
            done = self._wait(running, [query], leftover=temporary)
            if done is None:
                return False
            published = self._publish_copy(temporary, path)
        except Exception as error:  # noqa: BLE001 - the read goes on with the table itself
            with contextlib.suppress(OSError):
                temporary.unlink(missing_ok=True)
            if running.cancelled.is_set():
                # Stopped by ``cancel``, not failed: the next sorted read
                # makes it.
                return False
            # A copy that cannot be made leaves the read to the table itself,
            # and is not made again by this reader.
            failed = True
            _warn_copy_failed(path, error)
            return None
        finally:
            with self._lock:
                if failed:
                    self._copy_states[path.name] = "failed"
                else:
                    self._copy_states.pop(path.name, None)
        if not published:
            # The files changed while it was made: this read uses the table,
            # and the next one makes the copy of the new version.
            with contextlib.suppress(OSError):
                temporary.unlink(missing_ok=True)
            return None
        return path

    def _copy_query(self, temporary: Path) -> pl.LazyFrame:
        """Return the query that writes the copy of the table.

        Parameters
        ----------
        temporary : Path
            The file to write.

        Returns
        -------
        pl.LazyFrame
            ``sink_parquet(..., row_group_size=COPY_ROW_GROUP,
            compression="zstd", lazy=True)`` of the table.
        """
        return self._lazy.sink_parquet(
            temporary, compression="zstd", row_group_size=COPY_ROW_GROUP, lazy=True
        )

    def _background_copy_query(self, temporary: Path) -> pl.LazyFrame:
        """Return the query that writes the copy of the table in the background.

        Parameters
        ----------
        temporary : Path
            The file to write.

        Returns
        -------
        pl.LazyFrame
            As ``_copy_query``, but the table is taken ``COPY_BATCH`` rows
            at a time (``_copy_batches``), with a wait for the reads
            (``_yield_to_reads``) before each batch is read. The query
            fails once ``close`` is called. With fewer than
            ``COPY_WAIT_THREADS`` polars threads it is ``_copy_query``,
            which does not wait.
        """

        def batches(
            with_columns: list[str] | None,
            predicate: pl.Expr | None,
            n_rows: int | None,
            batch_size: int | None,  # noqa: ARG001 - the batches are COPY_BATCH rows
        ) -> Iterator[pl.DataFrame]:
            lazy = self._lazy
            if with_columns is not None:
                lazy = lazy.select(with_columns)
            if predicate is not None:
                lazy = lazy.filter(predicate)
            if n_rows is not None:
                lazy = lazy.head(n_rows)
            return self._copy_batches(lazy)

        if pl.thread_pool_size() < COPY_WAIT_THREADS:
            return self._copy_query(temporary)
        source = register_io_source(batches, schema=self._schema)
        return source.sink_parquet(
            temporary, compression="zstd", row_group_size=COPY_ROW_GROUP, lazy=True
        )

    def _copy_batches(self, lazy: pl.LazyFrame) -> Iterator[pl.DataFrame]:
        """Yield the rows of the table, ``COPY_BATCH`` at a time.

        Parameters
        ----------
        lazy : pl.LazyFrame
            The table. Each batch is a slice of it, as reads take their rows
            (``_read_rows``), so the reader expects a slice to be read
            without the rows before it (a scan of files does so).

        Yields
        ------
        pl.DataFrame
            Each batch, in order.

        Notes
        -----
        A batch is read (``_read_copy_batch``) only after the wait for the
        reads (``_yield_to_reads``), while the batch before it is written,
        so a read that starts during the making of the copy shares the CPU
        and the disk with at most one batch read and one batch written.
        """
        start = 0
        self._yield_to_reads()
        # The batch being read, until it is fetched.
        reading: InProcessQuery | None = self._read_copy_batch(lazy, start)
        try:
            while reading is not None:
                query, reading = reading, None
                frame = query.fetch_blocking()
                if frame.height < COPY_BATCH:
                    if frame.height:
                        yield frame
                    return
                self._yield_to_reads()
                start += COPY_BATCH
                reading = self._read_copy_batch(lazy, start)
                yield frame
        finally:
            # Polars stopped taking batches (the copy is stopped): a batch
            # still being read is held until it ends (``_keep_until_ended``).
            if reading is not None:
                reading.cancel()
                _keep_until_ended(reading)

    def _read_copy_batch(self, lazy: pl.LazyFrame, start: int) -> InProcessQuery:
        """Start reading one batch of the copy made in the background.

        Parameters
        ----------
        lazy : pl.LazyFrame
            The table.
        start : int
            The first row of the batch.

        Returns
        -------
        InProcessQuery
            ``lazy.slice(start, COPY_BATCH)``, running in the background.
        """
        return lazy.slice(start, COPY_BATCH).collect(background=True)

    def _yield_to_reads(self) -> None:
        """Wait until no read has run for ``COPY_RESUME_DELAY`` seconds.

        Raises
        ------
        _CopyStopped
            Once ``close`` is called.
        """
        with self._reads_changed:
            while not self._background.cancelled.is_set():
                if self._reads:
                    self._reads_changed.wait()
                    continue
                left = self._last_read + COPY_RESUME_DELAY - time.monotonic()
                if left <= 0:
                    return
                self._reads_changed.wait(left)
        raise _CopyStopped

    def _start_copy(self) -> None:
        """Start making the copy of the table in a background thread.

        Nothing starts when the copy exists, is waiting to be made or being
        made here, failed here, the files cannot be read, or ``close`` was
        called. ``copy_state`` is ``"waiting"`` until the thread takes its
        turn (``_make_copy_in_background``).
        """
        try:
            path = self.copy_path()
        except OSError:
            return
        with self._lock:
            if (
                self._background.cancelled.is_set()
                or path.name in self._copy_states
                or path.exists()
            ):
                return
            self._copy_states[path.name] = "waiting"
            thread = threading.Thread(
                target=self._make_copy_in_background,
                args=(path,),
                name="large-table-copy",
                daemon=True,
            )
            # Started under the lock, so that ``close`` only joins started
            # threads.
            self._background_threads.append(thread)
            thread.start()

    def _make_copy_in_background(self, path: Path) -> None:
        """Make the copy of the table, unless ``close`` stops it first.

        Parameters
        ----------
        path : Path
            The copy to make (``copy_path``).

        Notes
        -----
        The copy is written to a temporary file and renamed when it is
        whole, under the lock of its name, as a cache. It waits while reads
        run (``_background_copy_query``), and for the copies of other
        readers in this process, made one at a time (``_BACKGROUND_COPY``).
        ``cancel`` of a read does not
        stop it; ``close`` does, and the temporary file is removed once
        polars has stopped. A copy that fails is not tried again, and
        sorted and filtered reads go on reading the table itself.
        ``copy_state`` is ``"waiting"`` until it holds ``_BACKGROUND_COPY``,
        then ``"building"``. Once it ends, the state of the copy is left
        unless it failed: a copy made, stopped by ``close``, found made
        already, or of files that changed meanwhile is made again by the
        next sorted read that misses it.
        """
        try:
            while not _BACKGROUND_COPY.acquire(timeout=POLL_INTERVAL):
                if self._background.cancelled.is_set():
                    return
            try:
                self._make_copy_in_turn(path)
            finally:
                _BACKGROUND_COPY.release()
        finally:
            with self._lock:
                if self._copy_states.get(path.name) != "failed":
                    self._copy_states.pop(path.name, None)

    def _make_copy_in_turn(self, path: Path) -> None:
        """Make the copy of the table in the background; ``_BACKGROUND_COPY`` is held.

        Parameters
        ----------
        path : Path
            The copy to make (``copy_path``).
        """
        lock = self._cache_lock(path.name)
        while not lock.acquire(timeout=POLL_INTERVAL):
            if self._background.cancelled.is_set():
                return
        try:
            if path.exists() or self._background.cancelled.is_set():
                return
            with self._lock:
                self._copy_states[path.name] = "building"
            temporary = _temporary_of(path)
            try:
                query = self._background_copy_query(temporary).collect(background=True)
                with self._lock:
                    self._background.queries.append(query)
                    stopped = self._background.cancelled.is_set()
                if stopped:
                    query.cancel()
                # A cancelled query still returns; whether it was stopped is
                # told by ``close``'s mark.
                query.fetch_blocking()
                if self._background.cancelled.is_set():
                    return
                self._publish_copy(temporary, path)
            except Exception as error:  # noqa: BLE001 - nobody waits for it; reads use the table
                if self._background.cancelled.is_set():
                    # Stopped by ``close``, not failed.
                    return
                with self._lock:
                    self._copy_states[path.name] = "failed"
                _warn_copy_failed(path, error)
                return
            finally:
                with contextlib.suppress(OSError):
                    temporary.unlink(missing_ok=True)
        finally:
            lock.release()

    def _publish_copy(self, temporary: Path, path: Path) -> bool:
        """Rename a written copy to its name and remove the older versions.

        Parameters
        ----------
        temporary : Path
            The copy, written whole.
        path : Path
            Its name (``copy_path`` when it was started).

        Returns
        -------
        bool
            ``True`` when it was renamed; ``False`` (leaving ``temporary``)
            when ``path`` is no longer the copy of the files, which changed
            while it was made (or cannot be read).

        Raises
        ------
        OSError
            If the rename fails.

        Notes
        -----
        The check, the rename, and the removal of the older copies are done
        under one lock per table and cache directory, shared by every reader
        of the process (``_publish_lock``), so a copy of an older version
        that ends after a newer one never replaces nor removes it. The check
        is made again after the rename: a copy whose files changed in the
        meantime (another process may have made the newer copy) removes
        itself instead of the others.
        """
        with _publish_lock(path):
            if not _is_current(self, path):
                return False
            os.replace(temporary, path)
            if not _is_current(self, path):
                with contextlib.suppress(OSError):
                    path.unlink()
                return False
            _remove_older_copies(path)
            return True

    def _cache_lock(self, name: str) -> threading.Lock:
        """Return the lock of a cache file, made the first time it is asked for.

        Parameters
        ----------
        name : str
            File name of the cache.

        Returns
        -------
        threading.Lock
            The same lock for the same name.
        """
        with self._cache_locks_lock:
            return self._cache_locks.setdefault(name, threading.Lock())

    def _cache(
        self, view: View, state: TableState, expression: pl.Expr | None, running: _Running
    ) -> Path | None:
        """Return the cache of a view's row numbers, making it if it is missing.

        Parameters
        ----------
        view : View
            A view that sorts or filters.
        state : TableState
            Its filters, checked.
        expression : pl.Expr or None
            Its expression filter, checked; ``None`` without one.
        running : _Running
            The request, by which ``cancel`` stops the making.

        Returns
        -------
        Path or None
            The cache file, or ``None`` when the request was cancelled
            (while it waited for another request making the same file, or
            while it made the file; its temporary file is then removed when
            polars stops).

        Raises
        ------
        Exception
            What polars raises while making the file, or the ``OSError`` of
            the rename; the temporary file is removed first.

        Notes
        -----
        The row numbers are written to ``<hash>.<random>.tmp`` in
        ``cache_dir`` with ``sink_parquet`` (zstd) and renamed to the cache's
        name (``os.replace``) when they are all written, so a cache file is
        always whole. A request for the same view while one makes it waits
        for it (one lock per file) and reads the file it made.
        """
        path = self.cache_path(view)
        lock = self._cache_lock(path.name)
        while not lock.acquire(timeout=POLL_INTERVAL):
            if running.cancelled.is_set():
                return None
        try:
            if path.exists():
                return path
            temporary = path.with_name(f"{path.stem}.{secrets.token_hex(8)}.tmp")
            query = self._row_numbers(view, state, expression).sink_parquet(
                temporary, compression="zstd", lazy=True
            )
            try:
                done = self._wait(running, [query], leftover=temporary)
                if done is None:
                    return None
                os.replace(temporary, path)
            except Exception:
                # The query has ended (it raised, or it wrote the file that
                # could not be renamed), so its file is removed here.
                with contextlib.suppress(OSError):
                    temporary.unlink(missing_ok=True)
                raise
            return path
        finally:
            lock.release()

    def _row_numbers(
        self, view: View, state: TableState, expression: pl.Expr | None
    ) -> pl.LazyFrame:
        """Return the query of a view's row numbers in the view's order.

        Parameters
        ----------
        view : View
            A view that sorts or filters.
        state : TableState
            Its filters, checked.
        expression : pl.Expr or None
            Its expression filter, checked; ``None`` without one.

        Returns
        -------
        pl.LazyFrame
            One column of row numbers (``pl.UInt32``, or ``pl.UInt64`` for a
            table of 2**32 rows or more): the rows the filters keep
            (``filter_condition`` of the data table, without the search of
            the whole table, and the expression, with AND, so a row whose
            expression is null is dropped), sorted by the sort column with
            missing values last and ties in the input's order.

        Notes
        -----
        Without an expression, only the columns that the sort and the
        filters use are selected. The columns of an expression are not
        known, so with one its result is added to every column of the input
        as a column (named apart from all of them) before the row numbers,
        so that the expression sees only the input's columns (``pl.all()``
        among them) over every row, as polars' ``filter`` of the input
        would; polars reads only the columns the query uses.
        """
        if expression is None:
            used = list(
                dict.fromkeys(
                    [*([] if view.sort is None else [view.sort.column]), *view.filters.columns()]
                )
            )
            row = _free_name(used)
            lazy = self._lazy.select(used).with_row_index(row)
        else:
            result = _free_name(list(self._schema), EXPRESSION_RESULT)
            row = _free_name([*self._schema, result])
            lazy = self._lazy.with_columns(expression.alias(result)).with_row_index(row)
        if view.filters:
            condition = filter_condition(state, [], self._schema)
            if expression is not None:
                condition = condition & pl.col(result)
            lazy = lazy.filter(condition)
        if view.sort is not None:
            lazy = lazy.sort(
                view.sort.column,
                descending=view.sort.descending,
                nulls_last=True,
                maintain_order=True,
            )
        dtype = pl.UInt32 if self._info.total_rows < 2**32 else pl.UInt64
        return lazy.select(pl.col(row).cast(dtype))

    def _wait(
        self,
        running: _Running,
        queries: Sequence[pl.LazyFrame],
        *,
        leftover: Path | None = None,
    ) -> list[pl.DataFrame] | None:
        """Run queries in the background and wait for all of them.

        Parameters
        ----------
        running : _Running
            The request, by which ``cancel`` stops the queries.
        queries : Sequence[pl.LazyFrame]
            Queries to run at the same time.
        leftover : Path or None
            A file the queries write, removed when they are cancelled or
            fail, once polars has stopped them.

        Returns
        -------
        list[pl.DataFrame] or None
            The result of each query, or ``None`` once the request is
            cancelled (without waiting for polars to stop).

        Raises
        ------
        Exception
            What a query raised; the other queries are left to end in a
            daemon thread.
        """
        started = [query.collect(background=True) for query in queries]
        with self._lock:
            if not running.cancelled.is_set():
                running.queries.extend(started)
        results: list[pl.DataFrame | None] = [None] * len(started)
        # A query that raised has given its error; polars panics when it is
        # fetched again, so it is not handed to a thread that waits for it.
        failed: set[int] = set()
        ended = False
        try:
            while not running.cancelled.is_set():
                for index, query in enumerate(started):
                    if results[index] is None:
                        try:
                            results[index] = query.fetch()
                        except Exception:
                            failed.add(index)
                            raise
                if all(result is not None for result in results):
                    ended = True
                    return [result for result in results if result is not None]
                running.cancelled.wait(POLL_INTERVAL)
            return None
        finally:
            if not ended:
                _stop_unended(started, results, failed, leftover)

    def column_stats(
        self, request: ColumnStatsRequest
    ) -> ColumnStatsResponse | CancelledResponse:
        """Return the summary of a column over every row.

        The summary does not depend on the filters, so each column is
        counted once in the reader's life: a later request for it returns
        the summary kept, and a request while it is being counted waits for
        that counting instead of starting another. The filters by column of
        the request's view only mark the bins and values they keep, as the
        data table marks them (``mark_histograms``). The expression filter
        marks nothing (it is not a filter of one column) but is checked as
        a read checks it.

        Parameters
        ----------
        request : ColumnStatsRequest
            The column, by its position in the input, and the view in use.

        Returns
        -------
        ColumnStatsResponse or CancelledResponse
            The summary, or ``CancelledResponse`` as soon as ``cancel`` is
            called with ``request.seq`` while it is counted. The counting
            goes on in its thread to the end and its summary is kept.

        Raises
        ------
        ValueError
            If ``request.column`` is not below the number of columns, the
            view does not fit the table (``table_state``), or its expression
            filter is rejected (``expression_filter``).
        Exception
            What polars raised while counting (a file that cannot be read,
            and so on); a later request counts the column again.
        """
        total = self._info.total_columns
        if request.column >= total:
            raise ValueError(f"column must be below {total}, not {request.column}")
        state = self.table_state(request.view)
        self.expression_filter(request.view)
        job = self._stats_job(request.column)
        if not job.done.is_set():
            running = _Running()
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
        return replace(self._marked(job, state), seq=request.seq)

    def _marked(self, job: _StatsJob, state: TableState) -> ColumnStatsResponse:
        """Return a summary with the bins and values that the filters keep marked.

        Parameters
        ----------
        job : _StatsJob
            A counting that has ended with its summary.
        state : TableState
            The filters of the request.

        Returns
        -------
        ColumnStatsResponse
            The summary kept, with ``in_filter`` from ``mark_histograms``: a
            bin overlapping the column's range filter (every bin without
            one), and a value among those chosen (every value when none is).
        """
        result = job.result
        assert result is not None
        if job.counted is None:
            return result
        name = result.column.name
        marked = mark_histograms({name: job.counted}, state, self._schema)[name]
        if isinstance(marked, Histogram):
            assert result.histogram is not None
            return replace(
                result,
                histogram=replace(
                    result.histogram,
                    bins=tuple(
                        replace(item, in_filter=counted.in_filter)
                        for item, counted in zip(result.histogram.bins, marked.bins, strict=True)
                    ),
                ),
            )
        assert result.values is not None
        return replace(
            result,
            values=tuple(
                replace(item, in_filter=counted.in_filter)
                for item, counted in zip(result.values, marked.values, strict=True)
            ),
        )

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
            job.result, job.counted = self._summarize(column)
        except Exception as error:  # noqa: BLE001 - handed to the requests waiting for it
            job.error = error
            with self._stats_lock:
                if self._stats.get(column) is job:
                    del self._stats[column]
        finally:
            job.done.set()

    def _summarize(self, column: int) -> tuple[ColumnStatsResponse, ColumnHistogram | None]:
        """Count the summary of a column over every row.

        Parameters
        ----------
        column : int
            Column, by its position in the input, within the table.

        Returns
        -------
        tuple[ColumnStatsResponse, ColumnHistogram | None]
            The summary with ``seq`` 0: the histogram of a column that
            ``bin_kind`` cuts (``count_column_histograms``, as the htmx
            table counts it), the values of one that ``has_top_values``
            (the most frequent first, ties by value, at most
            ``MAX_VALUES``), and the missing values of every column; and the
            histogram or values as the data table keeps them, for
            ``mark_histograms`` (``None`` without either).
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

        kept: ColumnHistogram | None = None
        histogram = None
        if bin_kind(dtype) is not None:
            found = count_column_histograms(lazy, [name], {name: dtype}).get(name)
            if isinstance(found, Histogram):
                kept = found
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
            kept = TopValues(
                values=tuple(TopValue(item.value, item.count, in_filter=True) for item in values),
                others=others,
            )
        summary = ColumnStatsResponse(
            seq=0,
            column=info,
            rows=self._info.total_rows,
            nulls=counted["nulls"],
            histogram=histogram,
            values=values,
            others=others,
        )
        return summary, kept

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
        A cancelled read stops its polars queries (the making of a cache
        too); a cancelled summary only stops waiting, and its counting goes
        on to keep the summary. Of two requests of the same ``seq`` at the
        same time, the later one replaces the earlier: this cancels the
        later one.
        """
        with self._lock:
            running = self._running.pop(seq, None)
            if running is None:
                return False
            running.cancelled.set()
            queries = list(running.queries)
        for query in queries:
            query.cancel()
        return True

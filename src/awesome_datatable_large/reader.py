"""Reading cells and column summaries of a large table with polars.

This is the only module of the package that imports polars and
``awesome_datatable``; the package does not re-export it.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import secrets
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Literal

import polars as pl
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
# The filters each kind of column takes (``ColumnInfo.filter``), as the data
# table's ``FILTER_PREFIXES``.
_FILTER_USES: dict[str, tuple[str, ...]] = {
    "text": ("text", "choice"),
    "equals": ("choice",),
    "ranges": ("number", "datetime"),
    "nulls": ("text", "choice", "number", "datetime"),
}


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
    """Return a new temporary file beside a cache.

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
        compile_expression: Callable[[str], pl.Expr] | None = None,
    ) -> None:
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
            # "並べ替えとフィルタのキャッシュ").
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
            nulls=dict(filters.nulls),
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
        numbers = pl.scan_parquet(path)
        counted = self._wait(running, [numbers.select(pl.len())])
        if counted is None:
            return None
        total = counted[0].item()
        rows = _cut(request.rows, total)
        row_numbers = self._view_row_numbers(numbers, rows, running)
        if row_numbers is None:
            return None
        cells = self._cells_of_rows(running, names, row_numbers)
        if cells is None:
            return None
        return _Page(total, rows, row_numbers, cells)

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
        self, running: _Running, names: list[str], row_numbers: list[int]
    ) -> list[list[str | None]] | None:
        """Read the cells of rows by their row numbers, as text.

        Parameters
        ----------
        running : _Running
            The read, by which ``cancel`` stops its queries.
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
        frame = self._read_rows(running, names, row_numbers)
        if frame is None:
            return None
        return [_cell_texts(frame.get_column(name)) for name in names]

    def _read_rows(
        self, running: _Running, names: list[str], row_numbers: list[int]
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
            self._lazy_rows.select(names)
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
            temporary = _temporary_of(path)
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

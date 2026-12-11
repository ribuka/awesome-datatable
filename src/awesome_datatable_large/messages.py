"""The requests and responses of the large table and their JSON values.

The JSON values are what the ``json`` module reads and writes (``dict``,
``list``, ``str``, ``int``, ``bool``, ``None``), not text: the application
decides how they travel (HTTP, a pipe to a child process, and so on).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

# The state of the copy of the table that sorted and filtered reads read
# their rows from, as one reader sees it (``LargeTableReader.copy_state``).
CopyState = Literal["none", "waiting", "building", "ready", "failed"]

_READ_KEYS = ("seq", "rows", "columns")
_CANCEL_KEYS = ("seq",)
_STATS_KEYS = ("seq", "column")
# Keys a request may leave out.
_VIEW_KEYS = ("view",)
_VIEW_FIELDS = ("sort", "filters")
_SORT_KEYS = ("column", "descending")
_FILTER_KINDS = ("text", "equals", "ranges", "nulls")
_FILTER_KEYS = (*_FILTER_KINDS, "expression")
_NULL_FILTERS = ("is_null", "is_not_null")


def _count(value: object, name: str) -> int:
    """Return a field that must be a non-negative integer.

    Parameters
    ----------
    value : object
        Value of the field.
    name : str
        Name of the field, for the error message.

    Returns
    -------
    int
        ``value``.

    Raises
    ------
    ValueError
        If ``value`` is not an ``int`` (a ``bool`` is not one) or is negative.
    """
    if not isinstance(value, int) or isinstance(value, bool):
        raise ValueError(f"{name} must be an integer, not {value!r}")  # noqa: TRY004
    if value < 0:
        raise ValueError(f"{name} must not be negative, not {value!r}")
    return value


def _range(value: object, name: str) -> tuple[int, int]:
    """Return a field that must be a half-open range ``[start, stop)``.

    Parameters
    ----------
    value : object
        Value of the field: a list (or tuple) of two integers.
    name : str
        Name of the field, for the error message.

    Returns
    -------
    tuple[int, int]
        ``(start, stop)``.

    Raises
    ------
    ValueError
        If ``value`` is not two non-negative integers with ``start <= stop``.
    """
    if not isinstance(value, list | tuple) or len(value) != 2:
        raise ValueError(f"{name} must be [start, stop], not {value!r}")
    start = _count(value[0], f"{name}[0]")
    stop = _count(value[1], f"{name}[1]")
    if start > stop:
        raise ValueError(f"{name} must have start <= stop, not {value!r}")
    return start, stop


def _fields(
    data: object, keys: tuple[str, ...], message: str, optional: tuple[str, ...] = ()
) -> dict[str, object]:
    """Return a JSON object that must have exactly the given keys.

    Parameters
    ----------
    data : object
        JSON value of the message.
    keys : tuple[str, ...]
        Keys the message has.
    message : str
        Name of the message, for the error message.
    optional : tuple[str, ...]
        Keys the message may have or leave out.

    Returns
    -------
    dict[str, object]
        ``data``.

    Raises
    ------
    ValueError
        If ``data`` is not a ``dict``, lacks a key, or has another key.
    """
    if not isinstance(data, dict):
        raise ValueError(f"{message} must be an object, not {data!r}")  # noqa: TRY004
    missing = [key for key in keys if key not in data]
    if missing:
        raise ValueError(f"{message} lacks {', '.join(missing)}")
    unknown = sorted(str(key) for key in data if key not in keys and key not in optional)
    if unknown:
        raise ValueError(f"{message} has unknown keys {', '.join(unknown)}")
    return data


def _object(value: object, name: str) -> dict[object, object]:
    """Return a field that must be a JSON object.

    Parameters
    ----------
    value : object
        Value of the field.
    name : str
        Name of the field, for the error message.

    Returns
    -------
    dict[object, object]
        ``value``.

    Raises
    ------
    ValueError
        If ``value`` is not a ``dict``.
    """
    if not isinstance(value, dict):
        raise ValueError(f"{name} must be an object, not {value!r}")  # noqa: TRY004
    return value


def _text(value: object, name: str) -> str:
    """Return a field that must be a string.

    Parameters
    ----------
    value : object
        Value of the field.
    name : str
        Name of the field, for the error message.

    Returns
    -------
    str
        ``value``.

    Raises
    ------
    ValueError
        If ``value`` is not a ``str``.
    """
    if not isinstance(value, str):
        raise ValueError(f"{name} must be a string, not {value!r}")  # noqa: TRY004
    return value


def _by_column(value: object, name: str) -> dict[str, object]:
    """Return a field that must be a JSON object keyed by column names.

    Parameters
    ----------
    value : object
        Value of the field.
    name : str
        Name of the field, for the error message.

    Returns
    -------
    dict[str, object]
        ``value``; JSON object keys are always strings.
    """
    return {_text(key, f"{name} key"): item for key, item in _object(value, name).items()}


def _bound(value: object, name: str) -> str | None:
    """Return one bound of a range: its stripped text, or ``None`` when open.

    Parameters
    ----------
    value : object
        A string or ``None``.
    name : str
        Name of the field, for the error message.

    Returns
    -------
    str or None
        The text without surrounding whitespace, or ``None`` for ``None`` or
        a blank text.

    Raises
    ------
    ValueError
        If ``value`` is neither a string nor ``None`` (a number is not one:
        a JSON number loses the precision of integers above 2**53).
    """
    if value is None:
        return None
    stripped = _text(value, name).strip()
    return stripped or None


@dataclass(frozen=True)
class ViewSort:
    """The sort of a view: one column, ascending or descending.

    Parameters
    ----------
    column : str
        Name of the column to sort by.
    descending : bool
        Whether the largest value comes first. Missing values are last
        either way, and rows with the same value keep their order.

    Raises
    ------
    ValueError
        If ``column`` is not a string or ``descending`` not a ``bool``.
    """

    column: str
    descending: bool = False

    def __post_init__(self) -> None:
        """Check the fields."""
        _text(self.column, "sort.column")
        if not isinstance(self.descending, bool):
            raise ValueError(f"sort.descending must be true or false, not {self.descending!r}")  # noqa: TRY004

    @classmethod
    def from_json(cls, data: object) -> ViewSort:
        """Return the sort of a JSON object.

        Parameters
        ----------
        data : object
            ``{"column": "f00", "descending": true}``.

        Returns
        -------
        ViewSort
            The sort.

        Raises
        ------
        ValueError
            If ``data`` is not an object with exactly the keys ``column`` and
            ``descending``, or a field has the wrong type.
        """
        fields = _fields(data, _SORT_KEYS, "sort")
        return cls(column=_text(fields["column"], "sort.column"), descending=fields["descending"])  # type: ignore[arg-type]

    def to_json(self) -> dict[str, object]:
        """Return the sort as a JSON object.

        Returns
        -------
        dict[str, object]
            ``{"column": ..., "descending": ...}``.
        """
        return {"column": self.column, "descending": self.descending}


@dataclass(frozen=True)
class ViewFilters:
    """The filters of a view, all of which a row must match.

    Blank entries are left out: a blank search, no value, a range with both
    bounds open, the null filter ``""``, and a blank expression filter
    nothing. Texts are kept without their surrounding whitespace.

    Parameters
    ----------
    text : dict[str, str]
        Searches of ``"text"`` and ``"choice"`` columns: words separated by
        whitespace that a value must all contain, in any order and case.
    equals : dict[str, tuple[str, ...]]
        Values (as text) of ``"choice"`` columns, one of which a row must
        have.
    ranges : dict[str, tuple[str | None, str | None]]
        Inclusive lower and upper bounds of ``"number"`` and ``"datetime"``
        columns as text (``None`` leaves a side open), read by the reader
        as the data table reads them.
    nulls : dict[str, str]
        ``"is_null"`` keeps only the missing values of the column and
        ``"is_not_null"`` drops them.
    expression : str or None
        Expression filter of the application: a text that the reader's
        ``compile_expression`` turns into a polars expression, which a row
        must make true. ``None`` (or a blank text) filters nothing.

    Raises
    ------
    ValueError
        If a null filter is neither ``"is_null"`` nor ``"is_not_null"``.
    """

    text: dict[str, str] = field(default_factory=dict)
    equals: dict[str, tuple[str, ...]] = field(default_factory=dict)
    ranges: dict[str, tuple[str | None, str | None]] = field(default_factory=dict)
    nulls: dict[str, str] = field(default_factory=dict)
    expression: str | None = None

    def __post_init__(self) -> None:
        """Drop the blank entries, strip the texts, and check the null filters."""
        text = {name: value.strip() for name, value in self.text.items() if value.strip()}
        equals = {
            name: chosen
            for name, values in self.equals.items()
            if (chosen := tuple(dict.fromkeys(value.strip() for value in values if value.strip())))
        }
        ranges = {
            name: bounds
            for name, (lower, upper) in self.ranges.items()
            if (bounds := (_bound(lower, f"ranges.{name}"), _bound(upper, f"ranges.{name}")))
            != (None, None)
        }
        nulls = {name: value for name, value in self.nulls.items() if value != ""}
        for name, value in nulls.items():
            if value not in _NULL_FILTERS:
                raise ValueError(
                    f"nulls.{name} must be is_null, is_not_null, or empty, not {value!r}"
                )
        object.__setattr__(self, "text", text)
        object.__setattr__(self, "equals", equals)
        object.__setattr__(self, "ranges", ranges)
        object.__setattr__(self, "nulls", nulls)
        expression = None if self.expression is None else self.expression.strip() or None
        object.__setattr__(self, "expression", expression)

    def __bool__(self) -> bool:
        """Return whether any filter is set.

        Returns
        -------
        bool
            ``False`` when every entry was blank.
        """
        return bool(
            self.text or self.equals or self.ranges or self.nulls or self.expression is not None
        )

    def columns(self) -> list[str]:
        """Return the columns that some filter by column uses.

        Returns
        -------
        list[str]
            Names in the order of ``text``, ``equals``, ``ranges``, and
            ``nulls``, each once. The columns of ``expression`` are not
            among them: only the application's ``compile_expression`` knows
            them.
        """
        names = [*self.text, *self.equals, *self.ranges, *self.nulls]
        return list(dict.fromkeys(names))

    @classmethod
    def from_json(cls, data: object) -> ViewFilters:
        """Return the filters of a JSON object.

        Parameters
        ----------
        data : object
            ``{"text": {"s00": "v1"}, "equals": {"b00": ["true"]},
            "ranges": {"f01": ["0.5", null]}, "nulls": {"i00": "is_not_null"},
            "expression": "a > 1"}``; every key may be left out, and
            ``"expression"`` may be ``null``.

        Returns
        -------
        ViewFilters
            The filters, without the blank entries.

        Raises
        ------
        ValueError
            If ``data`` is not an object, has another key, or an entry has
            the wrong shape (a search or null filter that is not a string,
            values that are not a list of strings, a range that is not two
            strings or nulls, an expression that is neither a string nor
            null) or an unknown null filter; the message names the field.
        """
        fields = _fields(data, (), "filters", optional=_FILTER_KEYS)
        text = {
            name: _text(value, f"text.{name}")
            for name, value in _by_column(fields.get("text", {}), "text").items()
        }
        equals = {}
        for name, values in _by_column(fields.get("equals", {}), "equals").items():
            if not isinstance(values, list):
                raise ValueError(f"equals.{name} must be a list of strings, not {values!r}")  # noqa: TRY004
            equals[name] = tuple(_text(value, f"equals.{name}") for value in values)
        ranges = {}
        for name, bounds in _by_column(fields.get("ranges", {}), "ranges").items():
            if not isinstance(bounds, list) or len(bounds) != 2:
                raise ValueError(f"ranges.{name} must be [lower, upper], not {bounds!r}")
            ranges[name] = (
                _bound(bounds[0], f"ranges.{name}"),
                _bound(bounds[1], f"ranges.{name}"),
            )
        nulls = {
            name: _text(value, f"nulls.{name}")
            for name, value in _by_column(fields.get("nulls", {}), "nulls").items()
        }
        expression = fields.get("expression")
        if expression is not None:
            expression = _text(expression, "expression")
        return cls(text=text, equals=equals, ranges=ranges, nulls=nulls, expression=expression)

    def to_json(self) -> dict[str, object]:
        """Return the filters as a JSON object, without the empty kinds.

        Returns
        -------
        dict[str, object]
            The kinds that have an entry, such as
            ``{"ranges": {"f01": ["0.5", null]}}``, and ``"expression"``
            when it is set; ``{}`` without a filter.
        """
        kinds: dict[str, object] = {
            "text": dict(self.text),
            "equals": {name: list(values) for name, values in self.equals.items()},
            "ranges": {name: list(bounds) for name, bounds in self.ranges.items()},
            "nulls": dict(self.nulls),
        }
        result: dict[str, object] = {kind: entries for kind, entries in kinds.items() if entries}
        if self.expression is not None:
            result["expression"] = self.expression
        return result


@dataclass(frozen=True)
class View:
    """The sort and filters that a read or a column summary is asked under.

    Parameters
    ----------
    sort : ViewSort or None
        The sort, or ``None`` for the order of the input.
    filters : ViewFilters
        The filters; empty for every row.

    Notes
    -----
    The reader checks the columns: that they exist and that their kind takes
    the sort and each filter (``ColumnInfo.filter``), and makes and checks
    the expression filter with its ``compile_expression``.
    """

    sort: ViewSort | None = None
    filters: ViewFilters = field(default_factory=ViewFilters)

    def __bool__(self) -> bool:
        """Return whether the view sorts or filters.

        Returns
        -------
        bool
            ``False`` for the rows of the input in their order.
        """
        return self.sort is not None or bool(self.filters)

    @classmethod
    def from_json(cls, data: object) -> View:
        """Return the view of a JSON object.

        Parameters
        ----------
        data : object
            ``{"sort": {"column": "f00", "descending": true} | null,
            "filters": {...}}``; both keys may be left out.

        Returns
        -------
        View
            The view.

        Raises
        ------
        ValueError
            If ``data`` is not an object, has another key, or its sort or
            filters are invalid; the message names the field.
        """
        fields = _fields(data, (), "view", optional=_VIEW_FIELDS)
        sort = fields.get("sort")
        return cls(
            sort=None if sort is None else ViewSort.from_json(sort),
            filters=ViewFilters.from_json(fields.get("filters", {})),
        )

    def to_json(self) -> dict[str, object]:
        """Return the view as a JSON object.

        Returns
        -------
        dict[str, object]
            ``{"sort": {...} | None, "filters": {...}}``, the filters without
            the empty kinds.
        """
        return {
            "sort": None if self.sort is None else self.sort.to_json(),
            "filters": self.filters.to_json(),
        }


def _view(fields: dict[str, object]) -> View:
    """Return the view of a request's fields.

    Parameters
    ----------
    fields : dict[str, object]
        Fields of the request's JSON object.

    Returns
    -------
    View
        ``View.from_json`` of ``view``, or an empty view without it.
    """
    return View.from_json(fields["view"]) if "view" in fields else View()


@dataclass(frozen=True)
class ColumnInfo:
    """The name and type of a column.

    Parameters
    ----------
    name : str
        Column name.
    type : str
        Short name of the column type, as the data table shows it under the
        column name (``awesome_datatable``'s ``dtype_label``), such as
        ``i64``, ``f64``, ``str``, or ``datetime[μs]``.
    filter : str or None
        Kind of the column's filter, from its type: ``"choice"``
        (categorical, enum, and boolean), ``"text"`` (string), ``"number"``,
        or ``"datetime"`` (date and datetime); ``None`` for a column that
        can neither be filtered nor sorted.
    """

    name: str
    type: str
    filter: str | None = None

    def to_json(self) -> dict[str, object]:
        """Return the column as a JSON object.

        Returns
        -------
        dict[str, object]
            ``{"name": ..., "type": ..., "filter": ...}``.
        """
        return {"name": self.name, "type": self.type, "filter": self.filter}


@dataclass(frozen=True)
class TableInfo:
    """The size of the table and its columns, which the page reads first.

    Parameters
    ----------
    total_rows : int
        Rows of the table.
    columns : tuple[ColumnInfo, ...]
        Every column, in the order of the input.
    """

    total_rows: int
    columns: tuple[ColumnInfo, ...]

    @property
    def total_columns(self) -> int:
        """Columns of the table.

        Returns
        -------
        int
            ``len(columns)``.
        """
        return len(self.columns)

    def to_json(self) -> dict[str, object]:
        """Return the table information as a JSON object.

        Returns
        -------
        dict[str, object]
            ``{"total_rows": ..., "total_columns": ..., "columns": [...]}``.
        """
        return {
            "total_rows": self.total_rows,
            "total_columns": self.total_columns,
            "columns": [column.to_json() for column in self.columns],
        }


@dataclass(frozen=True)
class ReadRequest:
    """A request to read a range of rows by a range of columns.

    Parameters
    ----------
    seq : int
        Number that the client increases with each request; the response
        carries it back. Not negative.
    rows : tuple[int, int]
        Rows ``[start, stop)``, by their position in the input.
    columns : tuple[int, int]
        Columns ``[start, stop)``, by their position in the input.
    view : View
        Sort and filters; ``rows`` are positions in the sorted and filtered
        rows. Empty (the default) for the rows of the input in their order.

    Raises
    ------
    ValueError
        If ``seq`` is not a non-negative integer, or a range is not two
        non-negative integers with ``start <= stop``.
    """

    seq: int
    rows: tuple[int, int]
    columns: tuple[int, int]
    view: View = field(default_factory=View)

    def __post_init__(self) -> None:
        """Check the fields and store the ranges as tuples."""
        _count(self.seq, "seq")
        object.__setattr__(self, "rows", _range(self.rows, "rows"))
        object.__setattr__(self, "columns", _range(self.columns, "columns"))

    @classmethod
    def from_json(cls, data: object) -> ReadRequest:
        """Return the request of a JSON object.

        Parameters
        ----------
        data : object
            ``{"seq": 12, "rows": [1000, 1100], "columns": [20, 70]}``, and
            optionally ``"view": {"sort": ..., "filters": ...}``.

        Returns
        -------
        ReadRequest
            The request.

        Raises
        ------
        ValueError
            If ``data`` is not an object with exactly the keys ``seq``,
            ``rows``, and ``columns`` (and optionally ``view``), or a field
            is invalid; the message names the field.
        """
        fields = _fields(data, _READ_KEYS, "read request", optional=_VIEW_KEYS)
        return cls(
            seq=_count(fields["seq"], "seq"),
            rows=_range(fields["rows"], "rows"),
            columns=_range(fields["columns"], "columns"),
            view=_view(fields),
        )


@dataclass(frozen=True)
class ReadResponse:
    """The cells of a range of rows by a range of columns.

    Parameters
    ----------
    seq : int
        ``seq`` of the request.
    total_rows : int
        Rows of the view: of the table, or those the filters keep.
    total_columns : int
        Columns of the table.
    rows : tuple[int, int]
        Rows ``[start, stop)`` read, as positions in the view: the
        request's, cut at the end of the view.
    columns : tuple[ColumnInfo, ...]
        Columns read: the request's, cut at the end of the table.
    cells : list[list[str | None]]
        Cells by column: ``cells[j][i]`` is row ``rows[0] + i`` of
        ``columns[j]``, as the data table shows it (``awesome_datatable``'s
        ``format_value``), or ``None`` for a missing value.
    row_numbers : list[int]
        Position in the input (from 0) of each row read; without a sort or
        filter, ``list(range(*rows))``.
    copy_state : CopyState
        The state of the copy of the table when the read ended
        (``LargeTableReader.copy_state``), so that the application can tell
        while sorted and filtered reads are slow because the copy is not
        ready.
    """

    seq: int
    total_rows: int
    total_columns: int
    rows: tuple[int, int]
    columns: tuple[ColumnInfo, ...]
    cells: list[list[str | None]]
    row_numbers: list[int]
    copy_state: CopyState

    def to_json(self) -> dict[str, object]:
        """Return the response as a JSON object.

        Returns
        -------
        dict[str, object]
            ``{"seq", "total_rows", "total_columns", "rows", "columns",
            "cells", "row_numbers", "copy_state"}``.
        """
        return {
            "seq": self.seq,
            "total_rows": self.total_rows,
            "total_columns": self.total_columns,
            "rows": list(self.rows),
            "columns": [column.to_json() for column in self.columns],
            "cells": self.cells,
            "row_numbers": self.row_numbers,
            "copy_state": self.copy_state,
        }


@dataclass(frozen=True)
class CancelledResponse:
    """The response of a read or a column summary that was cancelled.

    Parameters
    ----------
    seq : int
        ``seq`` of the request.
    """

    seq: int

    def to_json(self) -> dict[str, object]:
        """Return the response as a JSON object.

        Returns
        -------
        dict[str, object]
            ``{"seq": ..., "cancelled": true}``.
        """
        return {"seq": self.seq, "cancelled": True}


@dataclass(frozen=True)
class CancelRequest:
    """A request to cancel the read or the column summary of a ``seq``.

    Parameters
    ----------
    seq : int
        ``seq`` of the read or column stats request. Not negative.

    Raises
    ------
    ValueError
        If ``seq`` is not a non-negative integer.
    """

    seq: int

    def __post_init__(self) -> None:
        """Check the field."""
        _count(self.seq, "seq")

    @classmethod
    def from_json(cls, data: object) -> CancelRequest:
        """Return the request of a JSON object.

        Parameters
        ----------
        data : object
            ``{"seq": 12}``.

        Returns
        -------
        CancelRequest
            The request.

        Raises
        ------
        ValueError
            If ``data`` is not an object with exactly the key ``seq``, or
            ``seq`` is not a non-negative integer.
        """
        fields = _fields(data, _CANCEL_KEYS, "cancel request")
        return cls(seq=_count(fields["seq"], "seq"))


@dataclass(frozen=True)
class ColumnStatsRequest:
    """A request for the summary of one column (its menu's histogram and counts).

    Parameters
    ----------
    seq : int
        Number from the same sequence as the reads' ``seq``, which the
        client increases with each request; the response carries it back.
        Not negative.
    column : int
        Column, by its position in the input. Not negative.
    view : View
        Sort and filters in use; the summary is still over every row, and
        the filters only mark the bins and values they keep (``in_filter``).

    Raises
    ------
    ValueError
        If ``seq`` or ``column`` is not a non-negative integer.
    """

    seq: int
    column: int
    view: View = field(default_factory=View)

    def __post_init__(self) -> None:
        """Check the fields."""
        _count(self.seq, "seq")
        _count(self.column, "column")

    @classmethod
    def from_json(cls, data: object) -> ColumnStatsRequest:
        """Return the request of a JSON object.

        Parameters
        ----------
        data : object
            ``{"seq": 31, "column": 20}``, and optionally ``"view"`` as in
            ``ReadRequest``.

        Returns
        -------
        ColumnStatsRequest
            The request.

        Raises
        ------
        ValueError
            If ``data`` is not an object with exactly the keys ``seq`` and
            ``column`` (and optionally ``view``), or a field is invalid; the
            message names the field.
        """
        fields = _fields(data, _STATS_KEYS, "column stats request", optional=_VIEW_KEYS)
        return cls(
            seq=_count(fields["seq"], "seq"),
            column=_count(fields["column"], "column"),
            view=_view(fields),
        )


@dataclass(frozen=True)
class StatsBin:
    """One bar of a column's histogram.

    Parameters
    ----------
    lower, upper : str
        First and last value of the bin as text, as the htmx table writes
        them (``awesome_datatable``'s ``HistogramBin``).
    count : int
        Rows whose value is in the bin.
    in_filter : bool
        Whether the bin overlaps the range filter of the request's view
        (every bin without one), as the htmx table marks it.
    """

    lower: str
    upper: str
    count: int
    in_filter: bool = True

    def to_json(self) -> dict[str, object]:
        """Return the bin as a JSON object.

        Returns
        -------
        dict[str, object]
            ``{"lower", "upper", "count", "in_filter"}``.
        """
        return {
            "lower": self.lower,
            "upper": self.upper,
            "count": self.count,
            "in_filter": self.in_filter,
        }


@dataclass(frozen=True)
class StatsHistogram:
    """Histogram of a number, date, or datetime column over every row.

    Parameters
    ----------
    kind : str
        How the column was cut: ``"integer"`` (integers, dates, and
        datetimes) or ``"float"``.
    minimum, maximum : str
        Smallest and largest value as text.
    bins : tuple[StatsBin, ...]
        At most 20 bins of equal width, from the smallest value up.
    """

    kind: str
    minimum: str
    maximum: str
    bins: tuple[StatsBin, ...]

    def to_json(self) -> dict[str, object]:
        """Return the histogram as a JSON object.

        Returns
        -------
        dict[str, object]
            ``{"kind", "minimum", "maximum", "bins": [...]}``.
        """
        return {
            "kind": self.kind,
            "minimum": self.minimum,
            "maximum": self.maximum,
            "bins": [item.to_json() for item in self.bins],
        }


@dataclass(frozen=True)
class StatsValue:
    """The rows of one value of a categorical, enum, or boolean column.

    Parameters
    ----------
    value : str
        Value as text.
    count : int
        Rows with the value.
    in_filter : bool
        Whether the value is among the values chosen in the request's view
        (every value when none is chosen), as the htmx table marks it.
    """

    value: str
    count: int
    in_filter: bool = True

    def to_json(self) -> dict[str, object]:
        """Return the value as a JSON object.

        Returns
        -------
        dict[str, object]
            ``{"value", "count", "in_filter"}``.
        """
        return {"value": self.value, "count": self.count, "in_filter": self.in_filter}


@dataclass(frozen=True)
class ColumnStatsResponse:
    """The summary of one column over every row, whatever the filters.

    Parameters
    ----------
    seq : int
        ``seq`` of the request.
    column : ColumnInfo
        Name and type of the column.
    rows : int
        Rows of the table.
    nulls : int
        Missing values of the column.
    histogram : StatsHistogram or None
        Histogram of a number, date, or datetime column; ``None`` for the
        other columns and for one without a value to count (only missing
        values, NaN, or infinite values).
    values : tuple[StatsValue, ...] or None
        Rows of each value of a categorical, enum, or boolean column, the
        most frequent first (ties by value), at most 1,000 (the reader's
        ``MAX_VALUES``); empty when every value is missing, and ``None``
        for the other columns.
    others : int
        Rows of the values after those in ``values`` (0 for the other
        columns).
    """

    seq: int
    column: ColumnInfo
    rows: int
    nulls: int
    histogram: StatsHistogram | None
    values: tuple[StatsValue, ...] | None
    others: int

    def to_json(self) -> dict[str, object]:
        """Return the response as a JSON object.

        Returns
        -------
        dict[str, object]
            ``{"seq", "column": {"name", "type"}, "rows", "nulls",
            "histogram", "values", "others"}``.
        """
        return {
            "seq": self.seq,
            "column": self.column.to_json(),
            "rows": self.rows,
            "nulls": self.nulls,
            "histogram": None if self.histogram is None else self.histogram.to_json(),
            "values": None if self.values is None else [item.to_json() for item in self.values],
            "others": self.others,
        }

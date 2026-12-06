"""The requests and responses of the large table and their JSON values.

The JSON values are what the ``json`` module reads and writes (``dict``,
``list``, ``str``, ``int``, ``bool``, ``None``), not text: the application
decides how they travel (HTTP, a pipe to a child process, and so on).
"""

from __future__ import annotations

from dataclasses import dataclass

_READ_KEYS = ("seq", "rows", "columns")
_CANCEL_KEYS = ("seq",)
_STATS_KEYS = ("seq", "column")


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


def _fields(data: object, keys: tuple[str, ...], message: str) -> dict[str, object]:
    """Return a JSON object that must have exactly the given keys.

    Parameters
    ----------
    data : object
        JSON value of the message.
    keys : tuple[str, ...]
        Keys the message has.
    message : str
        Name of the message, for the error message.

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
    unknown = sorted(str(key) for key in data if key not in keys)
    if unknown:
        raise ValueError(f"{message} has unknown keys {', '.join(unknown)}")
    return data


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
    """

    name: str
    type: str

    def to_json(self) -> dict[str, object]:
        """Return the column as a JSON object.

        Returns
        -------
        dict[str, object]
            ``{"name": ..., "type": ...}``.
        """
        return {"name": self.name, "type": self.type}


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

    Raises
    ------
    ValueError
        If ``seq`` is not a non-negative integer, or a range is not two
        non-negative integers with ``start <= stop``.
    """

    seq: int
    rows: tuple[int, int]
    columns: tuple[int, int]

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
            ``{"seq": 12, "rows": [1000, 1100], "columns": [20, 70]}``.

        Returns
        -------
        ReadRequest
            The request.

        Raises
        ------
        ValueError
            If ``data`` is not an object with exactly the keys ``seq``,
            ``rows``, and ``columns``, or a field is invalid; the message
            names the field.
        """
        fields = _fields(data, _READ_KEYS, "read request")
        return cls(
            seq=_count(fields["seq"], "seq"),
            rows=_range(fields["rows"], "rows"),
            columns=_range(fields["columns"], "columns"),
        )


@dataclass(frozen=True)
class ReadResponse:
    """The cells of a range of rows by a range of columns.

    Parameters
    ----------
    seq : int
        ``seq`` of the request.
    total_rows : int
        Rows of the table.
    total_columns : int
        Columns of the table.
    rows : tuple[int, int]
        Rows ``[start, stop)`` read: the request's, cut at the end of the
        table.
    columns : tuple[ColumnInfo, ...]
        Columns read: the request's, cut at the end of the table.
    cells : list[list[str | None]]
        Cells by column: ``cells[j][i]`` is row ``rows[0] + i`` of
        ``columns[j]``, as the data table shows it (``awesome_datatable``'s
        ``format_value``), or ``None`` for a missing value.
    """

    seq: int
    total_rows: int
    total_columns: int
    rows: tuple[int, int]
    columns: tuple[ColumnInfo, ...]
    cells: list[list[str | None]]

    def to_json(self) -> dict[str, object]:
        """Return the response as a JSON object.

        Returns
        -------
        dict[str, object]
            ``{"seq", "total_rows", "total_columns", "rows", "columns",
            "cells"}``.
        """
        return {
            "seq": self.seq,
            "total_rows": self.total_rows,
            "total_columns": self.total_columns,
            "rows": list(self.rows),
            "columns": [column.to_json() for column in self.columns],
            "cells": self.cells,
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

    Raises
    ------
    ValueError
        If ``seq`` or ``column`` is not a non-negative integer.
    """

    seq: int
    column: int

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
            ``{"seq": 31, "column": 20}``.

        Returns
        -------
        ColumnStatsRequest
            The request.

        Raises
        ------
        ValueError
            If ``data`` is not an object with exactly the keys ``seq`` and
            ``column``, or a field is not a non-negative integer; the message
            names the field.
        """
        fields = _fields(data, _STATS_KEYS, "column stats request")
        return cls(
            seq=_count(fields["seq"], "seq"),
            column=_count(fields["column"], "column"),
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
        Whether the bin is in the filter in use (always ``True`` for now).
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
        Whether the value is in the filter in use (always ``True`` for now).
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

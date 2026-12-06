"""The requests and responses of the large table and their JSON values.

The JSON values are what the ``json`` module reads and writes (``dict``,
``list``, ``str``, ``int``, ``bool``, ``None``), not text: the application
decides how they travel (HTTP, a pipe to a child process, and so on).
"""

from __future__ import annotations

from dataclasses import dataclass

_READ_KEYS = ("seq", "rows", "columns")
_CANCEL_KEYS = ("seq",)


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
    """The response of a read that was cancelled.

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
    """A request to cancel the read of a ``seq``.

    Parameters
    ----------
    seq : int
        ``seq`` of the read request. Not negative.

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

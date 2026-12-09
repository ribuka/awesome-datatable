"""The state of a data table (sort, filters, page) and its query parameters."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal, NamedTuple, get_args

from .config import ColumnConfig, TableConfig
from .parameter_names import (
    ABSOLUTE_PARAMETER,
    EQUALS_PREFIX,
    MAX_PREFIX,
    MIN_PREFIX,
    NULL_PREFIX,
    ORDER_PARAMETER,
    PAGE_PARAMETER,
    PAGE_SIZE_PARAMETER,
    PARTS_PARAMETER,
    SEARCH_PARAMETER,
    SORT_PARAMETER,
    TEXT_PREFIX,
)
from .parameters import Parameters, last_choice, last_value, parameter_lists

# The filter parameter prefixes and the filter kinds they fit.
FILTER_PREFIXES = {
    TEXT_PREFIX: ("text", "choice"),
    EQUALS_PREFIX: ("choice",),
    MIN_PREFIX: ("number", "datetime"),
    MAX_PREFIX: ("number", "datetime"),
    NULL_PREFIX: ("text", "choice", "number", "datetime"),
}

# The parameters that ``parse_state`` reads besides the column filters; a
# table accepts ``page_size`` and ``search`` only with ``TableConfig.page_sizes``
# and ``TableConfig.search`` (``_state_parameters``).
STATE_PARAMETERS = (
    SORT_PARAMETER,
    ORDER_PARAMETER,
    ABSOLUTE_PARAMETER,
    PAGE_PARAMETER,
    PAGE_SIZE_PARAMETER,
    SEARCH_PARAMETER,
    PARTS_PARAMETER,
)

# How a null filter treats null values: keep only them, or drop them.
type NullFilter = Literal["is_null", "is_not_null"]
NULL_FILTERS: tuple[NullFilter, ...] = get_args(NullFilter.__value__)
# The values of a null filter parameter: blank for no null filter.
NULL_CHOICES: tuple[NullFilter | Literal[""], ...] = ("", *NULL_FILTERS)

# A "number" bound kept as an int instead of a float.
INTEGER = re.compile(r"[+-]?[0-9]+")

type Bound = int | float | datetime | None


@dataclass(frozen=True)
class TableState:
    """Sort order, filters, and page of a data table.

    Attributes
    ----------
    sort_by : str | None, default None
        Column to sort by, or ``None`` for the frame's order.
    descending : bool, default False
        Whether to sort in descending order.
    absolute : bool, default False
        Whether to sort by the absolute values of the sort column, which
        applies only to the columns of ``absolute_sortable``.
    page : int, default 1
        1-based number of the shown page.
    page_size : int | None, default None
        Rows per page chosen among ``TableConfig.page_size_choices``, or
        ``None`` for ``TableConfig.page_size``.
    parts : bool, default False
        Whether the response holds only the parts that ``datatable.js``
        swaps after a reload of the table's own (``data-dt-part``), without
        the toolbar and the column menus, which the page keeps.
    search : str, default ""
        Search of the whole table (``TableConfig.search``): words separated
        by whitespace that the row's ``pl.String`` columns must all contain,
        each in any of them, in any order and case.
    text : dict[str, str]
        Searches of ``"text"`` and ``"choice"`` columns: words separated by
        whitespace that a value must all contain, in any order and case.
    equals : dict[str, tuple[str, ...]]
        Values of ``"choice"`` columns, one of which a row must have.
    ranges : dict[str, tuple[Bound, Bound]]
        Inclusive ``(lower, upper)`` bounds of ``"number"`` and
        ``"datetime"`` columns; ``None`` leaves a side open.
    nulls : dict[str, NullFilter]
        Columns whose null values are the only ones kept (``"is_null"``) or
        are dropped (``"is_not_null"``).
    """

    sort_by: str | None = None
    descending: bool = False
    absolute: bool = False
    page: int = 1
    page_size: int | None = None
    parts: bool = False
    search: str = ""
    text: dict[str, str] = field(default_factory=dict)
    equals: dict[str, tuple[str, ...]] = field(default_factory=dict)
    ranges: dict[str, tuple[Bound, Bound]] = field(default_factory=dict)
    nulls: dict[str, NullFilter] = field(default_factory=dict)

    def is_filtered(self, name: str) -> bool:
        """Return whether any filter of the state uses a column.

        Parameters
        ----------
        name : str
            Column name.

        Returns
        -------
        bool
            Whether the column has a search, values, bounds, or a null filter.
        """
        return any(name in filters for filters in (self.text, self.equals, self.ranges, self.nulls))


def parse_bound(text: str, kind: Literal["number", "datetime"]) -> Bound:
    """Parse one range bound written as text.

    Parameters
    ----------
    text : str
        Bound as text; blank (after stripping whitespace) means an open bound.
    kind : {"number", "datetime"}
        Value type of the bound: an ISO 8601 date and time for
        ``"datetime"``, a number otherwise.

    Returns
    -------
    Bound
        Parsed bound, or ``None`` for a blank text. A ``"number"`` bound
        written as an integer (``INTEGER``) stays an ``int`` so that it keeps
        its precision against integer columns; any other number is a
        ``float``.

    Raises
    ------
    ValueError
        If the text cannot be parsed, as raised by ``int``, ``float``, or
        ``datetime.fromisoformat``.
    """
    stripped = text.strip()
    if not stripped:
        return None
    if kind == "datetime":
        return datetime.fromisoformat(stripped)
    return int(stripped) if INTEGER.fullmatch(stripped) else float(stripped)


def _parse_bound(raw: str, column: ColumnConfig, key: str) -> Bound:
    """Parse one range bound from a query parameter.

    Parameters
    ----------
    raw : str
        Parameter value; blank means an open bound.
    column : ColumnConfig
        Column settings deciding the value type.
    key : str
        Parameter name used in errors.

    Returns
    -------
    Bound
        Parsed bound (``parse_bound``), or ``None`` for a blank value.

    Raises
    ------
    ValueError
        If the value cannot be parsed.
    """
    try:
        return parse_bound(raw, "datetime" if column.filter == "datetime" else "number")
    except ValueError as error:
        raise ValueError(f"invalid bound for {key!r}: {raw!r}") from error


class _Filters(NamedTuple):
    """Column filters parsed from the query parameters of a table.

    Attributes
    ----------
    text : dict[str, str]
        Searches of ``"text"`` and ``"choice"`` columns.
    equals : dict[str, tuple[str, ...]]
        Chosen values of ``"choice"`` columns.
    ranges : dict[str, tuple[Bound, Bound]]
        ``(lower, upper)`` bounds of ``"number"`` and ``"datetime"``
        columns with at least one bound.
    nulls : dict[str, NullFilter]
        Null filters of every filter kind.
    """

    text: dict[str, str]
    equals: dict[str, tuple[str, ...]]
    ranges: dict[str, tuple[Bound, Bound]]
    nulls: dict[str, NullFilter]


def _state_parameters(config: TableConfig) -> frozenset[str]:
    """Return the parameters of a table that are not column filters.

    Parameters
    ----------
    config : TableConfig
        Table settings.

    Returns
    -------
    frozenset[str]
        Names of ``STATE_PARAMETERS`` that the table accepts, without
        ``TableConfig.prefix``.
    """
    optional = {PAGE_SIZE_PARAMETER: bool(config.page_sizes), SEARCH_PARAMETER: config.search}
    return frozenset(name for name in STATE_PARAMETERS if optional.get(name, True))


def _parse_filters(  # noqa: C901
    every: Mapping[str, Sequence[str]], values: Mapping[str, str], config: TableConfig
) -> _Filters:
    """Parse the column filters among the query parameters of a table.

    Parameters
    ----------
    every : Mapping[str, Sequence[str]]
        Every value of each parameter of the table, keyed by its name without
        ``TableConfig.prefix``.
    values : Mapping[str, str]
        Last value of each parameter of ``every``.
    config : TableConfig
        Table settings.

    Returns
    -------
    _Filters
        Parsed filters; blank values are left out, and a blank bound leaves
        its side open (``None``).

    Raises
    ------
    ValueError
        If a parameter of the table is unknown (``search`` of a table
        without the search box too), names a column without that filter, or
        has an unparsable bound or null filter.
    """
    filtered = config.filtered_columns
    text: dict[str, str] = {}
    equals: dict[str, tuple[str, ...]] = {}
    ranges: dict[str, tuple[Bound, Bound]] = {}
    nulls: dict[str, NullFilter] = {}
    skipped = _state_parameters(config)
    for key, value in values.items():
        if key in skipped:
            continue
        prefix = next((prefix for prefix in FILTER_PREFIXES if key.startswith(prefix)), None)
        if prefix is None:
            raise ValueError(f"unknown parameter: {config.parameter(key)!r}")
        name = key.removeprefix(prefix)
        column = filtered.get(name)
        if column is None:
            raise ValueError(f"unknown filter column: {name!r}")
        if column.filter not in FILTER_PREFIXES[prefix]:
            raise ValueError(f"filter {config.parameter(key)!r} does not fit column type")
        if prefix == TEXT_PREFIX:
            if value.strip():
                text[name] = value.strip()
        elif prefix == EQUALS_PREFIX:
            chosen = tuple(dict.fromkeys(raw.strip() for raw in every[key] if raw.strip()))
            if chosen:
                equals[name] = chosen
        elif prefix == NULL_PREFIX:
            null_filter = last_choice(
                every[key], NULL_CHOICES, f"invalid null filter for {config.parameter(key)!r}"
            )
            if null_filter:
                nulls[name] = null_filter
        else:
            bound = _parse_bound(value, column, config.parameter(key))
            lower, upper = ranges.get(name, (None, None))
            ranges[name] = (bound, upper) if prefix == MIN_PREFIX else (lower, bound)

    ranges = {name: bounds for name, bounds in ranges.items() if bounds != (None, None)}
    return _Filters(text=text, equals=equals, ranges=ranges, nulls=nulls)


def parse_state(parameters: Parameters, config: TableConfig) -> TableState:
    """Build a ``TableState`` from query parameters.

    Only parameters named ``<table_id>.<name>`` belong to the table; others
    are ignored, so several tables can share one query string. The names are
    ``sort``, ``order`` (``asc`` or ``desc``), ``abs`` (``1`` to sort by
    the absolute values), ``page`` (a positive integer),
    ``page_size`` (one of ``TableConfig.page_size_choices``), ``parts``
    (``1`` for only the swapped parts), ``search`` (only with
    ``TableConfig.search``), and, per filtered column, ``q__<column>`` (``"text"`` and
    ``"choice"``), ``eq__<column>``
    (``"choice"``; repeated once per value), ``min__<column>`` /
    ``max__<column>`` (``"number"`` and ``"datetime"``), and
    ``null__<column>`` (``is_null`` or ``is_not_null``; every filter kind).
    Another repeated parameter uses its last value; blank values are ignored.

    Parameters
    ----------
    parameters : Parameters
        Query parameters with every value of each name: an object with
        ``getlist`` (such as Starlette's ``QueryParams`` or ``FormData``) or
        a mapping from each name to its values. Values are read as ``str``.
    config : TableConfig
        Table settings.

    Returns
    -------
    TableState
        Parsed state.

    Raises
    ------
    ValueError
        If a parameter of the table is unknown (``search`` of a table
        without the search box too), names a column without that filter, or
        has an unparsable value, sort column, order, absolute sort, page,
        page size, or parts.
    """
    every = {
        key.removeprefix(config.prefix): raw
        for key, raw in parameter_lists(parameters).items()
        if key.startswith(config.prefix)
    }
    values = {key: last_value(raw) for key, raw in every.items()}
    filters = _parse_filters(every, values, config)

    sort_by = values.get(SORT_PARAMETER, "") or config.default_sort
    if sort_by is not None and sort_by not in config.sortable_columns:
        raise ValueError(f"unknown sort column: {sort_by!r}")
    order = last_choice(every.get(ORDER_PARAMETER, ()), ("", "asc", "desc"), "invalid sort order")
    absolute = last_choice(every.get(ABSOLUTE_PARAMETER, ()), ("", "1"), "invalid absolute sort")
    page = values.get(PAGE_PARAMETER, "").strip() or "1"
    if not (page.isascii() and page.isdigit()) or int(page) < 1:
        raise ValueError(f"invalid page: {page!r}")
    page_size = values.get(PAGE_SIZE_PARAMETER, "").strip()
    if page_size and page_size not in {str(size) for size in config.page_size_choices}:
        raise ValueError(f"invalid page size: {page_size!r}")
    parts = last_choice(every.get(PARTS_PARAMETER, ()), ("", "1"), "invalid parts")

    return TableState(
        sort_by=sort_by,
        descending=order == "desc",
        absolute=absolute == "1",
        page=int(page),
        page_size=int(page_size) if page_size else None,
        parts=parts == "1",
        search=values.get(SEARCH_PARAMETER, "").strip(),
        text=filters.text,
        equals=filters.equals,
        ranges=filters.ranges,
        nulls=filters.nulls,
    )

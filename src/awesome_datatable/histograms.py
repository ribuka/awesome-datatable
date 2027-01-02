"""The distributions of a data table's columns shown under the column names."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from itertools import pairwise
from typing import Any, Literal

import polars as pl

from .bounds import bound_condition
from .config import TableConfig
from .counts import counts_by_value, value_counts
from .dtypes import physical_type
from .formatting import format_value
from .state import Bound, TableState

# Most bins of a histogram.
MAX_BINS = 20
# Most values with a bar of a category column.
TOP_VALUES = 5
# How each temporal type is written on a histogram.
TEMPORAL_FORMATS: dict[type[pl.DataType], str] = {
    pl.Date: "%Y-%m-%d",
    pl.Datetime: "%Y-%m-%d %H:%M:%S",
}

type BinKind = Literal["integer", "float"]


@dataclass(frozen=True)
class HistogramBin:
    """One bar of a histogram.

    Attributes
    ----------
    lower, upper : str
        First and last value of the bin as text. An integer or temporal bin
        holds the values from ``lower`` to ``upper``, both included; a float
        bin holds those from ``lower`` up to ``upper``, which only the last
        bin includes.
    count : int
        Rows whose value is in the bin.
    in_filter : bool
        Whether the bin overlaps the column's lower and upper bounds in use
        (always ``True`` without bounds); the others are shown faded.
    """

    lower: str
    upper: str
    count: int
    in_filter: bool


@dataclass(frozen=True)
class Histogram:
    """Distribution of a number or temporal column over every row.

    Attributes
    ----------
    bins : tuple[HistogramBin, ...]
        Bins from the smallest value to the largest, of equal width.
    minimum, maximum : str
        Smallest and largest value as text, written under the bars.
    kind : BinKind
        How the column was cut (``bin_kind``).
    edges : tuple[tuple[int, int], ...] | tuple[tuple[float, float], ...]
        ``(lower, upper)`` of each bin as the values the column is binned by
        (``integer_bins`` or ``float_bins``), which ``mark_histograms``
        compares with the bounds in use.
    """

    bins: tuple[HistogramBin, ...]
    minimum: str
    maximum: str
    kind: BinKind
    edges: tuple[tuple[int, int], ...] | tuple[tuple[float, float], ...]


@dataclass(frozen=True)
class TopValue:
    """One bar of the most frequent values of a category column.

    Attributes
    ----------
    value : str
        Value as text.
    count : int
        Rows with the value.
    in_filter : bool
        Whether the value is among the values checked in the column's filter
        (always ``True`` when none is checked); the others are shown faded.
    """

    value: str
    count: int
    in_filter: bool


@dataclass(frozen=True)
class TopValues:
    """Most frequent values of a category column over every row.

    Attributes
    ----------
    values : tuple[TopValue, ...]
        The most frequent values (``top_values``), up to the limit of the table.
    others : int
        Rows with a non-null value that is not listed.
    """

    values: tuple[TopValue, ...]
    others: int


type ColumnHistogram = Histogram | TopValues


def bin_kind(dtype: pl.DataType) -> BinKind | None:
    """Return how a column type is cut into histogram bins.

    Parameters
    ----------
    dtype : pl.DataType
        Polars type of the column.

    Returns
    -------
    BinKind | None
        ``"integer"`` for integers up to 64 bits, dates, and datetimes
        (binned by their integer physical value), ``"float"`` for floats,
        and ``None`` for types without a histogram.
    """
    if dtype in (pl.Int128, pl.UInt128):
        return None
    if dtype.is_integer() or isinstance(dtype, (pl.Date, pl.Datetime)):
        return "integer"
    if dtype.is_float():
        return "float"
    return None


def has_top_values(dtype: pl.DataType) -> bool:
    """Return whether a column type shows its most frequent values.

    Parameters
    ----------
    dtype : pl.DataType
        Polars type of the column.

    Returns
    -------
    bool
        Whether the type is ``pl.Categorical``, ``pl.Enum``, or
        ``pl.Boolean``.
    """
    return isinstance(dtype, (pl.Categorical, pl.Enum, pl.Boolean))


def integer_bins(minimum: int, maximum: int) -> list[tuple[int, int]]:
    """Cut a range of integers into bins of equal width.

    Parameters
    ----------
    minimum, maximum : int
        Smallest and largest value, ``minimum <= maximum``.

    Returns
    -------
    list[tuple[int, int]]
        Inclusive ``(first, last)`` of each bin: one bin per value when the
        range has at most ``MAX_BINS`` values, otherwise bins of
        ``ceil(values / MAX_BINS)`` values (at most ``MAX_BINS`` of them, the
        last one ending at ``maximum``).
    """
    # Integer division keeps every digit of a 64-bit range.
    width = -(-(maximum - minimum + 1) // MAX_BINS)
    return [
        (first, min(first + width - 1, maximum))
        for first in range(minimum, maximum + 1, width)
    ]


def float_bins(minimum: float, maximum: float) -> list[tuple[float, float]]:
    """Cut a range of floats into bins of equal width.

    Parameters
    ----------
    minimum, maximum : float
        Smallest and largest finite value, ``minimum <= maximum``.

    Returns
    -------
    list[tuple[float, float]]
        ``(lower, upper)`` edges of ``MAX_BINS`` bins from ``minimum`` to
        ``maximum``, or of one bin when they are equal. The edges are
        interpolated without computing ``maximum - minimum``, so that they
        stay finite over the whole float range, and never decrease.
    """
    if minimum == maximum:
        return [(minimum, maximum)]
    edges = [minimum]
    for index in range(1, MAX_BINS):
        share = index / MAX_BINS
        edge = minimum * (1 - share) + maximum * share
        edges.append(min(max(edge, edges[-1]), maximum))
    edges.append(maximum)
    return list(pairwise(edges))


def _binned_values(name: str, kind: BinKind) -> pl.Expr:
    """Return the values a column is binned by (null for none).

    Integer kinds give their physical value as ``Int128``, which holds the
    distance between any two 64-bit values; floats give their finite values.
    """
    if kind == "integer":
        return pl.col(name).to_physical().cast(pl.Int128)
    column = pl.col(name).cast(pl.Float64)
    return pl.when(column.is_finite()).then(column)


def _bin_index(
    name: str, kind: BinKind, bins: list[tuple[int, int]] | list[tuple[float, float]]
) -> pl.Expr:
    """Return the 0-based bin of each value of a column (null for no bin).

    A float value goes to the last bin whose lower edge is not above it, by
    the same edges that the bins show and that the bounds are compared with.
    """
    values = _binned_values(name, kind)
    if kind == "integer":
        width = bins[0][1] - bins[0][0] + 1
        return (values - pl.lit(bins[0][0], dtype=pl.Int128)) // width
    inner = pl.Series([lower for lower, _ in bins[1:]], dtype=pl.Float64)
    index = pl.lit(inner).search_sorted(values, side="right").cast(pl.Int128)
    return pl.when(values.is_not_null()).then(index)


def _value_texts(values: list[int] | list[float], dtype: pl.DataType) -> list[str]:
    """Return bin edges, given as physical values of a column type, as text."""
    if not dtype.is_temporal():
        return [format_value(value) for value in values]
    series = pl.Series(values, dtype=pl.Int64).cast(physical_type(dtype)).cast(dtype)
    return series.dt.to_string(TEMPORAL_FORMATS[dtype.base_type()]).to_list()


def _in_bounds(
    bins: list[tuple[int, int]] | list[tuple[float, float]],
    kind: BinKind,
    dtype: pl.DataType,
    bounds: tuple[Bound, Bound],
) -> list[bool]:
    """Return whether each bin overlaps inclusive bounds (``None`` for open).

    A float bin ``[lower, upper)`` overlaps when ``upper > lower bound`` (the
    last bin, which includes ``upper``, when ``upper >= lower bound``) and
    ``lower <= upper bound``. An integer or temporal bin is compared in the
    column's own type, as the filter compares the values.
    """
    low, high = bounds
    if low is None and high is None:
        return [True] * len(bins)
    if kind == "float":
        # The bounds of a float column are numbers: only a temporal column has datetime bounds.
        assert not isinstance(low, datetime)
        assert not isinstance(high, datetime)
        last = len(bins) - 1
        return [
            (low is None or upper > low or (index == last and upper >= low))
            and (high is None or lower <= high)
            for index, (lower, upper) in enumerate(bins)
        ]
    edges = pl.DataFrame(
        {"first": [first for first, _ in bins], "last": [last for _, last in bins]},
        schema={"first": pl.Int128, "last": pl.Int128},
    )
    edges = edges.cast(physical_type(dtype)).cast(dtype)
    conditions = []
    if low is not None:
        conditions.append(bound_condition("last", low, dtype, lower=True))
    if high is not None:
        conditions.append(bound_condition("first", high, dtype, lower=False))
    return edges.select(pl.all_horizontal(conditions).fill_null(False)).to_series().to_list()


def top_values(pairs: Iterable[Mapping[str, Any]], limit: int) -> TopValues:
    """Return the most frequent of the counted values of a column.

    Parameters
    ----------
    pairs : Iterable[Mapping[str, Any]]
        The collected list of ``value_counts``.
    limit : int
        Most values to list; must be positive.

    Returns
    -------
    TopValues
        Up to ``limit`` values, the most frequent first (ties by value), each
        in the filter, and the rows of the values left out.
    """
    counts = sorted(counts_by_value(pairs).items(), key=lambda pair: (-pair[1], pair[0]))
    return TopValues(
        values=tuple(TopValue(value, count, True) for value, count in counts[:limit]),
        others=sum(count for _, count in counts[limit:]),
    )


def count_histograms(
    frame: pl.DataFrame | pl.LazyFrame,
    config: TableConfig,
    schema: Mapping[str, pl.DataType] | None = None,
) -> dict[str, ColumnHistogram]:
    """Count the distribution of each shown column over every row.

    The distributions do not depend on the filters, so an application can
    count them once per frame (``summarize_table``) and only mark the filters
    of each state on them (``mark_histograms``).

    Parameters
    ----------
    frame : pl.DataFrame | pl.LazyFrame
        Every row of the table.
    config : TableConfig
        Table settings.
    schema : Mapping[str, pl.DataType] | None, default None
        Column types of the frame; collected from it if ``None``.

    Returns
    -------
    dict[str, ColumnHistogram]
        ``count_column_histograms`` of the columns of ``config``.
    """
    return count_column_histograms(frame, [column.name for column in config.columns], schema)


def count_column_histograms(
    frame: pl.DataFrame | pl.LazyFrame,
    names: Sequence[str],
    schema: Mapping[str, pl.DataType] | None = None,
) -> dict[str, ColumnHistogram]:
    """Count the distribution of the named columns over every row.

    Two queries count every column at once: one for the smallest and
    largest values and the counts of the values, one for the bins.

    Parameters
    ----------
    frame : pl.DataFrame | pl.LazyFrame
        Every row of the table.
    names : Sequence[str]
        Columns to count, in the order of the result.
    schema : Mapping[str, pl.DataType] | None, default None
        Column types of the frame; collected from it if ``None``.

    Returns
    -------
    dict[str, ColumnHistogram]
        By column name, in the order of ``names``, a ``Histogram`` of each
        number, date, and datetime column (``bin_kind``; NaN and infinite
        floats are not counted) and the ``TopValues`` of each categorical,
        enum, and boolean column (``has_top_values``), every bin and value
        in the filter. A column without a non-null value has none.
    """
    lazy = frame.lazy()
    if schema is None:
        schema = lazy.collect_schema()
    binned = {
        name: kind for name in names if (kind := bin_kind(schema[name])) is not None
    }
    topped = [name for name in names if has_top_values(schema[name])]
    if not binned and not topped:
        return {}

    # Positional names keep the results apart from any column name.
    ranges = lazy.select(
        *(
            _binned_values(name, kind).min().alias(f"min{index}")
            for index, (name, kind) in enumerate(binned.items())
        ),
        *(
            _binned_values(name, kind).max().alias(f"max{index}")
            for index, (name, kind) in enumerate(binned.items())
        ),
        *(value_counts(name).alias(f"values{index}") for index, name in enumerate(topped)),
    ).collect().row(0, named=True)

    cuts: dict[str, list[tuple[int, int]] | list[tuple[float, float]]] = {}
    for index, (name, kind) in enumerate(binned.items()):
        minimum, maximum = ranges[f"min{index}"], ranges[f"max{index}"]
        if minimum is not None:
            cuts[name] = (
                integer_bins(minimum, maximum) if kind == "integer" else float_bins(minimum, maximum)
            )
    counted = (
        lazy.select(
            _bin_index(name, binned[name], bins)
            .alias("bin")
            .drop_nulls()
            .value_counts(name="n")
            .implode()
            .alias(f"bins{index}")
            for index, (name, bins) in enumerate(cuts.items())
        )
        .collect()
        .row(0, named=True)
        if cuts
        else {}
    )

    histograms: dict[str, ColumnHistogram] = {}
    for index, (name, bins) in enumerate(cuts.items()):
        dtype, kind = schema[name], binned[name]
        counts = {pair["bin"]: pair["n"] for pair in counted[f"bins{index}"]}
        lowers = _value_texts([lower for lower, _ in bins], dtype)
        uppers = _value_texts([upper for _, upper in bins], dtype)
        histograms[name] = Histogram(
            bins=tuple(
                HistogramBin(lowers[bin], uppers[bin], counts.get(bin, 0), True)
                for bin in range(len(bins))
            ),
            minimum=lowers[0],
            maximum=uppers[-1],
            kind=kind,
            edges=tuple(bins),
        )
    for index, name in enumerate(topped):
        top = top_values(ranges[f"values{index}"], TOP_VALUES)
        if top.values:
            histograms[name] = top
    return {name: histograms[name] for name in names if name in histograms}


def mark_histograms(
    histograms: Mapping[str, ColumnHistogram],
    state: TableState,
    schema: Mapping[str, pl.DataType],
) -> dict[str, ColumnHistogram]:
    """Mark the bins and values of the distributions that a state's filters keep.

    Parameters
    ----------
    histograms : Mapping[str, ColumnHistogram]
        Distributions by column name, from ``count_histograms``.
    state : TableState
        State whose bounds (``ranges``) and checked values (``equals``) fade
        the bins and values outside them.
    schema : Mapping[str, pl.DataType]
        Column types of the frame the distributions were counted on.

    Returns
    -------
    dict[str, ColumnHistogram]
        The same distributions, in the same order, with ``in_filter`` set: a
        bin overlapping the column's bounds (every bin without bounds), and a
        value among those checked (every value when none is checked).
    """
    marked: dict[str, ColumnHistogram] = {}
    for name, histogram in histograms.items():
        if isinstance(histogram, Histogram):
            in_filter = _in_bounds(
                list(histogram.edges),
                histogram.kind,
                schema[name],
                state.ranges.get(name, (None, None)),
            )
            marked[name] = replace(
                histogram,
                bins=tuple(
                    replace(bin, in_filter=kept)
                    for bin, kept in zip(histogram.bins, in_filter, strict=True)
                ),
            )
        else:
            chosen = state.equals.get(name)
            marked[name] = replace(
                histogram,
                values=tuple(
                    replace(item, in_filter=chosen is None or item.value in chosen)
                    for item in histogram.values
                ),
            )
    return marked


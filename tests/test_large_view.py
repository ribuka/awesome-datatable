"""Tests that the large table sorts and filters with the meaning of the data table."""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path

import polars as pl
import pytest

from awesome_datatable import ColumnConfig, TableConfig, TableState
from awesome_datatable.formatting import format_value
from awesome_datatable.query import filter_expression, sort_frame
from awesome_datatable.state import parse_bound
from awesome_datatable_large import (
    ReadRequest,
    ReadResponse,
    View,
    ViewFilters,
    ViewSort,
)
from awesome_datatable_large.reader import LargeTableReader

BIG = 2**53

# The kind of filter of each column of the table (``ColumnInfo.filter``).
KINDS = {
    "int": "number",
    "big": "number",
    "float": "number",
    "text": "text",
    "kind": "choice",
    "flag": "choice",
    "day": "datetime",
    "time": "datetime",
    "items": None,
}
FIRST_FILE_ROWS = 7


@pytest.fixture
def table() -> pl.DataFrame:
    """Return 12 rows with ties, missing values, and integers beyond 2**53."""
    return pl.DataFrame(
        {
            "int": [3, 1, None, 3, 2, 1, 3, None, 0, 2, 5, 1],
            "big": [BIG, BIG + 1, BIG + 2, None, BIG - 1, BIG + 1, BIG, 0, BIG + 3, None, 1, BIG],
            "float": [0.5, None, 0.25, 0.5, 1.5, -2.0, None, 0.25, 3.0, 0.5, 0.75, 2.0],
            "text": ["Apple pie", "banana", None, "apple tart", "Cherry", "PIE apple",
                     "grape", None, "apple", "Pie", "kiwi", "apple pie"],
            "kind": pl.Series(["a", "b", "a", None, "c", "b", "a", "c", None, "b", "a", "c"],
                              dtype=pl.Categorical),
            "flag": [True, False, None, True, True, False, False, None, True, False, True, True],
            "day": [date(2025, 1, d) for d in (5, 1, 3, 3, 9, 2, 7, 1, 4, 8, 6, 2)],
            "time": [datetime(2025, 1, 1, h, tzinfo=UTC).replace(tzinfo=None) for h in (5, 1, 3, 3, 9, 2, 7, 1, 4, 8, 6, 2)],
            "items": [[i] for i in range(12)],
        }
    ).with_columns(
        pl.when(pl.int_range(pl.len()) == 10).then(None).otherwise(pl.col("day")).alias("day")
    )


@pytest.fixture(params=["lazy", "files"])
def reader(
    request: pytest.FixtureRequest, table: pl.DataFrame, tmp_path: Path
) -> LargeTableReader:
    """Return a reader of the table from a LazyFrame or from two Parquet files.

    The copy of the table is made by the first sorted read, so that a check
    that nothing is written sees only the caches.
    """
    cache_dir = tmp_path / "cache"
    cache_dir.mkdir()
    if request.param == "lazy":
        return LargeTableReader(
            table.lazy(), cache_dir=cache_dir, cache_key="view", copy_mode="on_sort"
        )
    paths = [tmp_path / "part-0.parquet", tmp_path / "part-1.parquet"]
    table.head(FIRST_FILE_ROWS).write_parquet(paths[0])
    table.tail(table.height - FIRST_FILE_ROWS).write_parquet(paths[1])
    return LargeTableReader(paths, cache_dir=cache_dir, copy_mode="on_sort")


def _config(table: pl.DataFrame) -> TableConfig:
    """Return the data table's settings with the filter kind of each column."""
    return TableConfig(
        table_id="t",
        key="int",
        columns=tuple(
            ColumnConfig(name, filter=KINDS[name], sortable=KINDS[name] is not None)  # type: ignore[arg-type]
            for name in table.columns
        ),
        url="/t",
    )


def _state(view: View) -> TableState:
    """Return the data table's state of a view, its bounds read as it reads them."""
    ranges = {
        name: tuple(
            None if text is None else parse_bound(text, "datetime" if KINDS[name] == "datetime" else "number")
            for text in bounds
        )
        for name, bounds in view.filters.ranges.items()
    }
    return TableState(
        sort_by=None if view.sort is None else view.sort.column,
        descending=False if view.sort is None else view.sort.descending,
        text=dict(view.filters.text),
        equals=dict(view.filters.equals),
        ranges=ranges,  # type: ignore[arg-type]
        nulls=dict(view.filters.nulls),  # type: ignore[arg-type]
    )


def _expected(table: pl.DataFrame, view: View) -> tuple[list[int], list[list[str | None]]]:
    """Return the row numbers and cells of the data table's filter and sort."""
    config = _config(table)
    state = _state(view)
    numbered = table.lazy().with_row_index("__n__")
    kept = numbered.filter(filter_expression(state, config, table.schema))
    ordered = sort_frame(kept, state, config, table.schema).collect()
    cells = [
        [None if value is None else format_value(value) for value in column.to_list()]
        for column in ordered.drop("__n__").iter_columns()
    ]
    return ordered.get_column("__n__").to_list(), cells


def _read(reader: LargeTableReader, view: View, rows: tuple[int, int] = (0, 100)) -> ReadResponse:
    """Read every column of a range of the view."""
    response = reader.read(ReadRequest(seq=1, rows=rows, columns=(0, 100), view=view))
    assert isinstance(response, ReadResponse)
    return response


VIEWS = {
    "sort int": View(sort=ViewSort("int")),
    "sort int descending": View(sort=ViewSort("int", descending=True)),
    "sort float": View(sort=ViewSort("float")),
    "sort float descending": View(sort=ViewSort("float", descending=True)),
    "sort text": View(sort=ViewSort("text")),
    "sort kind": View(sort=ViewSort("kind", descending=True)),
    "sort flag": View(sort=ViewSort("flag")),
    "sort day descending": View(sort=ViewSort("day", descending=True)),
    "sort big": View(sort=ViewSort("big")),
    "text": View(filters=ViewFilters(text={"text": "PIE apple"})),
    "text of a choice": View(filters=ViewFilters(text={"kind": "B"})),
    "equals": View(filters=ViewFilters(equals={"kind": ("a", "c")})),
    "equals of a boolean": View(filters=ViewFilters(equals={"flag": ("true",)})),
    "range": View(filters=ViewFilters(ranges={"float": ("0.25", "1.5")})),
    "open range": View(filters=ViewFilters(ranges={"int": ("2", None)})),
    "integer range beyond 2**53": View(
        filters=ViewFilters(ranges={"big": (str(BIG + 1), str(BIG + 1))})
    ),
    "integer lower bound beyond 2**53": View(filters=ViewFilters(ranges={"big": (str(BIG + 1), None)})),
    "date range": View(filters=ViewFilters(ranges={"day": ("2025-01-02", "2025-01-04T00:00")})),
    "datetime range": View(
        filters=ViewFilters(ranges={"time": ("2025-01-01T02:00", "2025-01-01T05:00:00")})
    ),
    "only nulls": View(filters=ViewFilters(nulls={"int": "is_null"})),
    "no nulls": View(filters=ViewFilters(nulls={"text": "is_not_null"})),
    "combined": View(
        sort=ViewSort("float", descending=True),
        filters=ViewFilters(
            text={"text": "a"},
            equals={"flag": ("true", "false")},
            ranges={"int": ("1", "3")},
            nulls={"day": "is_not_null"},
        ),
    ),
    "sorted by a filtered column": View(
        sort=ViewSort("int"), filters=ViewFilters(ranges={"int": ("1", None)})
    ),
}


@pytest.mark.parametrize("name", list(VIEWS))
def test_a_view_has_the_rows_of_the_data_table_in_its_order(
    reader: LargeTableReader, table: pl.DataFrame, name: str
) -> None:
    """Each sort and filter keeps the rows of the data table, in the same order."""
    view = VIEWS[name]
    row_numbers, cells = _expected(table, view)

    response = _read(reader, view)

    assert response.row_numbers == row_numbers
    assert response.cells == cells
    assert response.total_rows == len(row_numbers)
    assert response.rows == (0, len(row_numbers))


def test_a_sort_puts_missing_values_last_and_keeps_ties_in_order(
    reader: LargeTableReader,
) -> None:
    """Ascending or descending, missing values come last, ties in the input's order."""
    ascending = _read(reader, View(sort=ViewSort("int"))).row_numbers
    descending = _read(reader, View(sort=ViewSort("int", descending=True))).row_numbers

    assert ascending == [8, 1, 5, 11, 4, 9, 0, 3, 6, 10, 2, 7]
    assert descending == [10, 0, 3, 6, 4, 9, 1, 5, 11, 8, 2, 7]


def test_an_integer_bound_beyond_2_53_keeps_its_precision(reader: LargeTableReader) -> None:
    """The bound 2**53 + 1 tells 2**53 and 2**53 + 1 apart."""
    response = _read(reader, View(filters=ViewFilters(ranges={"big": (str(BIG + 1), str(BIG + 1))})))

    assert response.row_numbers == [1, 5]
    assert response.cells[1] == [format_value(BIG + 1)] * 2


def test_a_range_of_the_view_returns_its_rows_and_their_positions(
    reader: LargeTableReader, table: pl.DataFrame
) -> None:
    """Rows are positions in the view, cut at its end; row_numbers are input positions."""
    view = View(sort=ViewSort("float", descending=True))
    row_numbers, cells = _expected(table, view)

    response = reader.read(ReadRequest(seq=5, rows=(3, 50), columns=(1, 3), view=view))

    assert isinstance(response, ReadResponse)
    assert response.seq == 5
    assert response.rows == (3, 12)
    assert response.total_rows == 12
    assert response.row_numbers == row_numbers[3:]
    assert response.cells == [column[3:] for column in cells[1:3]]
    assert [column.name for column in response.columns] == ["big", "float"]


def test_a_range_past_the_end_of_the_view_is_empty(reader: LargeTableReader) -> None:
    """A range after the last row of the view has no rows and no row numbers."""
    view = View(filters=ViewFilters(equals={"kind": ("b",)}))

    response = reader.read(ReadRequest(seq=2, rows=(5, 9), columns=(0, 2), view=view))

    assert isinstance(response, ReadResponse)
    assert (response.total_rows, response.rows, response.row_numbers) == (3, (3, 3), [])
    assert response.cells == [[], []]


def test_without_a_view_row_numbers_are_the_range(reader: LargeTableReader) -> None:
    """A read without a sort or filter numbers its rows by their position."""
    response = reader.read(ReadRequest(seq=1, rows=(4, 9), columns=(0, 1)))

    assert isinstance(response, ReadResponse)
    assert response.row_numbers == [4, 5, 6, 7, 8]
    assert response.total_rows == 12


def test_the_columns_have_the_filter_kind_of_their_type(reader: LargeTableReader) -> None:
    """The table information gives each column the kind of its filter."""
    assert {column.name: column.filter for column in reader.info().columns} == KINDS


@pytest.mark.parametrize(
    ("view", "message"),
    [
        (View(sort=ViewSort("nope")), "unknown sort column"),
        (View(sort=ViewSort("items")), "cannot be sorted"),
        (View(filters=ViewFilters(text={"nope": "a"})), "unknown filter column"),
        (View(filters=ViewFilters(text={"int": "1"})), "does not fit"),
        (View(filters=ViewFilters(equals={"text": ("a",)})), "does not fit"),
        (View(filters=ViewFilters(ranges={"text": ("a", None)})), "does not fit"),
        (View(filters=ViewFilters(ranges={"kind": ("a", None)})), "does not fit"),
        (View(filters=ViewFilters(nulls={"items": "is_null"})), "does not fit"),
        (View(filters=ViewFilters(ranges={"float": ("x", None)})), "invalid bound"),
        (View(filters=ViewFilters(ranges={"day": (None, "tomorrow")})), "invalid bound"),
    ],
)
def test_a_view_that_does_not_fit_the_table_is_rejected(
    reader: LargeTableReader, view: View, message: str
) -> None:
    """Unknown columns, filters of the wrong kind, and unreadable bounds raise ValueError."""
    with pytest.raises(ValueError, match=message):
        reader.read(ReadRequest(seq=1, rows=(0, 1), columns=(0, 1), view=view))
    assert list(reader.cache_dir.iterdir()) == []

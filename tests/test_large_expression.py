"""Tests of the expression filter of the large table's view."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import polars as pl
import polars.selectors as cs
import pytest

from awesome_datatable.formatting import format_value
from awesome_datatable_large import (
    ColumnStatsRequest,
    ColumnStatsResponse,
    ReadRequest,
    ReadResponse,
    View,
    ViewFilters,
    ViewSort,
)
from awesome_datatable_large.reader import LargeTableReader

# Expressions that the test's compile_expression knows, by their text.
EXPRESSIONS: dict[str, pl.Expr] = {
    '(a > 1) | (b == "x")': (pl.col("a") > 1) | (pl.col("b") == "x"),
    "a > c": pl.col("a") > pl.col("c"),
    "a > 1": pl.col("a") > 1,
    "b is null or c even": pl.col("b").is_null() | (pl.col("c") % 2 == 0),
    "sum of numbers > 6": pl.sum_horizontal(cs.numeric()) > 6,
    "a + 1": pl.col("a") + 1,
    "a and c > 0": pl.col("a", "c") > 0,
    "nope > 1": pl.col("nope") > 1,
    "b > 1": pl.col("b") > 1,
}
# Rows per row group of the test's Parquet files.
ROW_GROUP_ROWS = 4


def compile_expression(text: str) -> pl.Expr:
    """Return the expression of a known text, as an application's function would.

    Parameters
    ----------
    text : str
        Text of the expression filter.

    Returns
    -------
    pl.Expr
        Its expression.

    Raises
    ------
    ValueError
        If the text is not a known expression.
    """
    if text not in EXPRESSIONS:
        raise ValueError(f"Unknown expression: {text}")
    return EXPRESSIONS[text]


@pytest.fixture
def table() -> pl.DataFrame:
    """Return 20 rows with missing values in ``a`` and ``b``."""
    return pl.DataFrame(
        {
            "a": [3, 1, None, 0, 2, 5, None, 1, 4, 2, 0, 3, None, 6, 1, 2, 2, None, 4, 0],
            "b": ["x", "y", "x", None, "z", "y", "x", "x", None, "y",
                  "z", None, "y", "x", "z", "x", None, "y", "z", "x"],
            "c": [1, 2, 0, 5, 2, 3, 1, 0, 6, 1, 4, 3, 2, 7, 0, 3, 1, 2, 2, 9],
        }
    )


@pytest.fixture
def paths(table: pl.DataFrame, tmp_path: Path) -> list[Path]:
    """Return the table in two Parquet files of several row groups each."""
    files = [tmp_path / "part-0.parquet", tmp_path / "part-1.parquet"]
    table.head(11).write_parquet(files[0], row_group_size=ROW_GROUP_ROWS)
    table.tail(9).write_parquet(files[1], row_group_size=ROW_GROUP_ROWS)
    return files


@pytest.fixture
def cache_dir(tmp_path: Path) -> Path:
    """Return an existing, empty directory for the caches."""
    directory = tmp_path / "cache"
    directory.mkdir()
    return directory


@pytest.fixture
def reader(paths: list[Path], cache_dir: Path) -> LargeTableReader:
    """Return a reader of the files with the test's compile_expression."""
    return LargeTableReader(
        paths, cache_dir=cache_dir, compile_expression=compile_expression, prebuild_copy=False
    )


def _read(reader: LargeTableReader, view: View) -> ReadResponse:
    """Read every row and column of a view."""
    response = reader.read(ReadRequest(seq=1, rows=(0, 100), columns=(0, 100), view=view))
    assert isinstance(response, ReadResponse)
    return response


def _expected(
    paths: list[Path], condition: pl.Expr, sort: ViewSort | None
) -> tuple[list[int], list[list[str | None]]]:
    """Return the row numbers and cells of polars' filter and sort of the files.

    The condition is evaluated over the files' columns only, as
    ``pl.scan_parquet(paths).filter(condition)``, and the kept rows are
    numbered by their positions in the files.
    """
    data = pl.scan_parquet(paths).collect()
    kept = data.select(condition).to_series()
    frame = data.with_row_index("__n__").filter(kept)
    assert frame.drop("__n__").equals(pl.scan_parquet(paths).filter(condition).collect())
    if sort is not None:
        frame = frame.sort(sort.column, descending=sort.descending, nulls_last=True, maintain_order=True)
    cells = [
        [None if value is None else format_value(value) for value in column.to_list()]
        for column in frame.drop("__n__").iter_columns()
    ]
    return frame.get_column("__n__").to_list(), cells


# Filters by column, with the polars condition that keeps the same rows.
COLUMN_FILTERS: dict[str, tuple[ViewFilters, pl.Expr]] = {
    "no filter by column": (ViewFilters(), pl.lit(True)),
    "range of c": (ViewFilters(ranges={"c": ("1", None)}), pl.col("c") >= 1),
    "no nulls in b": (ViewFilters(nulls={"b": "is_not_null"}), pl.col("b").is_not_null()),
}
SORTS = {
    "no sort": None,
    "sort by c descending": ViewSort("c", descending=True),
    "sort by a": ViewSort("a"),
}


@pytest.mark.parametrize("sort_name", list(SORTS))
@pytest.mark.parametrize("filter_name", list(COLUMN_FILTERS))
@pytest.mark.parametrize(
    "text", ['(a > 1) | (b == "x")', "a > c", "a > 1", "b is null or c even", "sum of numbers > 6"]
)
def test_the_expression_keeps_the_rows_that_polars_keeps(
    reader: LargeTableReader, paths: list[Path], text: str, filter_name: str, sort_name: str
) -> None:
    """The rows and their order are those of polars' filter with the same expression."""
    filters, condition = COLUMN_FILTERS[filter_name]
    sort = SORTS[sort_name]
    view = View(
        sort=sort,
        filters=ViewFilters(
            text=filters.text,
            equals=filters.equals,
            ranges=filters.ranges,
            nulls=filters.nulls,
            expression=text,
        ),
    )

    response = _read(reader, view)

    row_numbers, cells = _expected(paths, condition & EXPRESSIONS[text], sort)
    assert response.row_numbers == row_numbers
    assert response.total_rows == len(row_numbers)
    assert response.cells == cells


def test_a_row_whose_expression_is_null_is_dropped(reader: LargeTableReader) -> None:
    """``a > 1`` is null where ``a`` is missing, and those rows are not kept."""
    response = _read(reader, View(filters=ViewFilters(expression="a > 1")))

    assert None not in response.cells[0]
    assert response.cells[0] == [value for value in response.cells[0] if int(value) > 1]


def test_the_expression_with_a_lazy_frame(table: pl.DataFrame, cache_dir: Path) -> None:
    """A lazy frame filters with the expression as a list of files does."""
    reader = LargeTableReader(
        table.lazy(), cache_dir=cache_dir, cache_key="t", compile_expression=compile_expression
    )

    response = _read(reader, View(filters=ViewFilters(expression="a > c")))

    expected = table.with_row_index("__n__").filter(pl.col("a") > pl.col("c"))
    assert response.row_numbers == expected.get_column("__n__").to_list()


def test_the_row_numbers_are_named_apart_from_every_column(cache_dir: Path) -> None:
    """With an expression, the row number column avoids every column's name."""
    frame = pl.DataFrame({"__row__": [10, 20, 30], "a": [1, 5, 3]})
    reader = LargeTableReader(
        frame.lazy(),
        cache_dir=cache_dir,
        cache_key="named",
        compile_expression=lambda _text: pl.col("__row__") > 15,
    )

    response = _read(reader, View(filters=ViewFilters(expression="x")))

    assert response.row_numbers == [1, 2]
    assert response.cells == [["20", "30"], ["5", "3"]]


def test_the_expression_sees_only_the_columns_of_the_input(cache_dir: Path) -> None:
    """``pl.all()`` in the expression selects neither the row numbers nor another added column."""
    frame = pl.DataFrame({"a": [1, 1, 1], "b": [1, 1, 1]})
    reader = LargeTableReader(
        frame.lazy(),
        cache_dir=cache_dir,
        cache_key="all",
        compile_expression=lambda _text: pl.sum_horizontal(pl.all()) > 2,
    )

    response = _read(reader, View(filters=ViewFilters(expression="x")))

    assert frame.filter(pl.sum_horizontal(pl.all()) > 2).height == 0
    assert response.row_numbers == []
    assert response.total_rows == 0


def test_a_column_named_like_the_expression_result_is_kept_apart(cache_dir: Path) -> None:
    """A column named ``__expression__`` is a column of the input like any other."""
    frame = pl.DataFrame({"__expression__": [False, True, True], "a": [1, 5, 3]})
    reader = LargeTableReader(
        frame.lazy(),
        cache_dir=cache_dir,
        cache_key="named-result",
        compile_expression=lambda _text: pl.col("__expression__") & (pl.col("a") > 4),
    )

    response = _read(reader, View(filters=ViewFilters(expression="x")))

    assert response.row_numbers == [1]


def _rejected(reader: LargeTableReader, text: str, message: str) -> ValueError:
    """Check that a read and a column summary reject an expression with a message."""
    view = View(filters=ViewFilters(expression=text))
    with pytest.raises(ValueError, match=message) as raised:
        reader.read(ReadRequest(seq=1, rows=(0, 1), columns=(0, 1), view=view))
    with pytest.raises(ValueError, match=message):
        reader.column_stats(ColumnStatsRequest(seq=2, column=0, view=view))
    assert list(reader.cache_dir.iterdir()) == []
    return raised.value


def test_without_compile_expression_an_expression_is_rejected(
    paths: list[Path], cache_dir: Path
) -> None:
    """A reader made without the function rejects every expression filter."""
    reader = LargeTableReader(paths, cache_dir=cache_dir, prebuild_copy=False)

    error = _rejected(reader, "a > 1", "Expression filters are not available")

    assert str(error) == "Expression filters are not available."


def test_the_value_error_of_compile_expression_is_the_message(reader: LargeTableReader) -> None:
    """The message of the function's ValueError is the message of the rejection."""
    error = _rejected(reader, "import os", "Unknown expression")

    assert str(error) == "Unknown expression: import os"


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("a + 1", "The expression filter must give true or false (it gives i64)."),
        ("a and c > 0", "The expression filter must give true or false (it gives 2 columns)."),
    ],
)
def test_an_expression_that_is_not_true_or_false_is_rejected(
    reader: LargeTableReader, text: str, message: str
) -> None:
    """An expression must give one Boolean column."""
    error = _rejected(reader, text, "must give true or false")

    assert str(error) == message


@pytest.mark.parametrize("text", ["nope > 1", "b > 1"])
def test_an_expression_polars_cannot_evaluate_is_rejected(
    reader: LargeTableReader, text: str
) -> None:
    """An unknown column or types that cannot be compared are a ValueError, not a polars error."""
    _rejected(reader, text, "^The expression filter cannot be used: ")


def test_each_expression_has_its_own_cache(
    reader: LargeTableReader, paths: list[Path], cache_dir: Path
) -> None:
    """Two views with the same filter by column and another expression do not share a cache."""
    ranges = {"c": ("1", None)}
    first = View(filters=ViewFilters(ranges=ranges, expression="a > 1"))
    second = View(filters=ViewFilters(ranges=ranges, expression="a > c"))

    _read(reader, first)
    response = _read(reader, second)

    row_numbers, _cells = _expected(paths, (pl.col("c") >= 1) & (pl.col("a") > pl.col("c")), None)
    assert response.row_numbers == row_numbers
    assert reader.cache_path(first) != reader.cache_path(second)
    assert len(list(cache_dir.iterdir())) == 2


def test_the_same_expression_uses_its_cache(reader: LargeTableReader, cache_dir: Path) -> None:
    """The same text, also with surrounding spaces, reads the cache made first."""
    _read(reader, View(filters=ViewFilters(expression="a > c")))
    (cache,) = cache_dir.iterdir()
    written = cache.stat().st_mtime_ns

    _read(reader, View(filters=ViewFilters(expression="  a > c ")))

    assert list(cache_dir.iterdir()) == [cache]
    assert cache.stat().st_mtime_ns == written


def test_the_summary_is_over_every_row_with_an_expression(reader: LargeTableReader) -> None:
    """The column summary does not change with the expression filter, which marks nothing."""
    plain = reader.column_stats(ColumnStatsRequest(seq=1, column=0))
    filtered = reader.column_stats(
        ColumnStatsRequest(seq=2, column=0, view=View(filters=ViewFilters(expression="a > 1")))
    )

    assert isinstance(plain, ColumnStatsResponse)
    assert isinstance(filtered, ColumnStatsResponse)
    assert filtered.to_json() == {**plain.to_json(), "seq": 2}


def test_compile_expression_is_given_the_stripped_text(paths: list[Path], cache_dir: Path) -> None:
    """The function is called with the text without its surrounding spaces."""
    texts: list[str] = []

    def remember(text: str) -> pl.Expr:
        texts.append(text)
        return pl.col("a") > 1

    compile_: Callable[[str], pl.Expr] = remember
    reader = LargeTableReader(
        paths, cache_dir=cache_dir, compile_expression=compile_, prebuild_copy=False
    )

    _read(reader, View(filters=ViewFilters(expression="  a > 1\n")))

    assert texts == ["a > 1"]

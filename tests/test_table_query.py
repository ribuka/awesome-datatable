"""Tests for filtering, sorting, and paging a polars frame as a data table."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime

import polars as pl
import pytest

from awesome_datatable import (
    ColumnConfig,
    ColumnCounts,
    TableConfig,
    TableState,
    apply_state,
    parse_state,
    summarize_table,
)
from awesome_datatable.counts import count_values
from awesome_datatable.pagination import Page
from awesome_datatable.query import (
    absolute_sortable,
    filter_expression,
    search_columns,
    search_terms,
    sort_frame,
)

SELECTABLE = TableConfig(table_id="t", key="key", columns=(), url="/", selectable=True)
"""The table that each test's own config replaces fields of."""

VALUE_CONFIG = replace(SELECTABLE, columns=(ColumnConfig("key"), ColumnConfig("value", filter="number")))
"""A selectable table with a number filter on ``value``."""


def _keys(frame: pl.DataFrame, state: TableState, config: TableConfig) -> list[str]:
    """Return the keys of every row matching a state, in display order."""
    return apply_state(frame, state, config).matching_keys


@pytest.mark.parametrize(
    ("state", "expected"),
    [
        # Text: every word as a case-insensitive substring, in any order.
        (TableState(text={"name": "ALPHA"}), ["k1", "k4"]),
        (TableState(text={"name": "BET alp"}), ["k4"]),
        (TableState(text={"name": "a.p"}), []),
        # Category: any of the values; nulls never match.
        (TableState(equals={"group": ("a",)}), ["k1", "k4"]),
        (TableState(equals={"group": ("b", "a")}), ["k1", "k2", "k4"]),
        (TableState(equals={"group": ("b", "zzz")}), ["k2"]),
        # Integer bounds are inclusive; nulls never match.
        (TableState(ranges={"count": (2.0, None)}), ["k1", "k4"]),
        (TableState(ranges={"count": (None, 2.0)}), ["k3", "k4"]),
        # Float bounds.
        (TableState(ranges={"score": (0.5, 1.0)}), ["k1", "k4"]),
        # Datetime bounds.
        (TableState(ranges={"when": (datetime.fromisoformat("2026-02-01"), None)}), ["k2", "k3"]),
        (
            TableState(ranges={"when": (datetime.fromisoformat("2026-01-01"), datetime.fromisoformat("2026-02-01"))}),
            ["k1", "k3"],
        ),
        # Null filters of every column type.
        (TableState(nulls={"group": "is_null"}), ["k3"]),
        (TableState(nulls={"group": "is_not_null"}), ["k1", "k2", "k4"]),
        (TableState(nulls={"count": "is_null"}), ["k2"]),
        (TableState(nulls={"score": "is_not_null"}), ["k1", "k2", "k4"]),
        (TableState(nulls={"when": "is_null"}), ["k4"]),
        (TableState(nulls={"name": "is_null"}), []),
        # A value filter drops the nulls, so with "is_null" nothing matches.
        (TableState(equals={"group": ("a",)}, nulls={"group": "is_null"}), []),
        (TableState(ranges={"count": (2, None)}, nulls={"count": "is_not_null"}), ["k1", "k4"]),
        # Filters combine with AND.
        (TableState(text={"name": "alpha"}, equals={"group": ("a",)}, ranges={"count": (3.0, None)}), ["k1"]),
        (TableState(text={"name": "a"}, nulls={"when": "is_not_null"}), ["k1", "k2", "k3"]),
    ],
)
def test_apply_state_filters_every_column_type(
    frame: pl.DataFrame, config: TableConfig, state: TableState, expected: list[str]
) -> None:
    """Each filter kind selects the matching rows in the frame's order."""
    assert _keys(frame.lazy(), state, config) == expected  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("search", "expected"),
    [
        ("b01 lotA", ["LotA_B01_run3"]),
        ("RUN3", ["LotA_B01_run3", "lotb.b02(run3)"]),
        (".b02(", ["lotb.b02(run3)"]),
        ("(run3) lotb.", ["lotb.b02(run3)"]),
        ("[a-z]", []),
        ("a.b", []),
    ],
)
def test_text_filter_searches_words_as_plain_text(search: str, expected: list[str]) -> None:
    """A search's words match in any order and case and are not regular expressions."""
    frame = pl.DataFrame({"name": ["LotA_B01_run3", "lotb.b02(run3)", "axb"]})
    config = replace(SELECTABLE, key="name", columns=(ColumnConfig("name", filter="text"),))

    state = parse_state({"t.q__name": [search]}, config)

    assert apply_state(frame, state, config).matching_keys == expected


@pytest.mark.parametrize(
    ("parameters", "expected"),
    [
        # The rule of the "text" filter: every word, in any order and case,
        # as plain text; nulls match no search.
        ({"t.q__lot": ["b01 lotA"]}, ["k1"]),
        ({"t.q__lot": ["RUN3"]}, ["k1", "k2"]),
        ({"t.q__lot": ["a.b"]}, []),
        # AND with the values checked and the null filter.
        ({"t.q__lot": ["run3"], "t.eq__lot": ["lotb.b02(run3)", "LotC"]}, ["k2"]),
        ({"t.q__lot": ["lot"], "t.null__lot": ["is_null"]}, []),
        ({"t.q__lot": ["lot"], "t.null__lot": ["is_not_null"]}, ["k1", "k2", "k3"]),
    ],
)
def test_choice_filter_searches_its_values(parameters: dict[str, list[str]], expected: list[str]) -> None:
    """A ``"choice"`` column also takes a search, combined with its values and nulls by AND."""
    frame = pl.DataFrame(
        {"key": ["k1", "k2", "k3", "k4"], "lot": ["LotA_B01_run3", "lotb.b02(run3)", "LotC", None]},
        schema_overrides={"lot": pl.Categorical()},
    )
    config = replace(SELECTABLE, columns=(ColumnConfig("key"), ColumnConfig("lot", filter="choice")))

    state = parse_state(parameters, config)

    assert apply_state(frame, state, config).matching_keys == expected


@pytest.mark.parametrize(
    ("search", "expected"),
    [
        # Each word in any text column (key, name, group, note), in any case.
        ("ALPHA", ["k1", "k4"]),
        ("alpha first", ["k1"]),
        ("k2 BETA", ["k2"]),
        ("third", ["k3"]),
        # Every word must be found; nulls hold no word.
        ("beta first", []),
        ("b", ["k2", "k4"]),
        # Plain text, not a regular expression.
        ("k.", []),
        # Numbers and datetimes are not searched.
        ("2026", []),
        ("   ", ["k1", "k2", "k3", "k4"]),
    ],
)
def test_search_looks_for_every_word_in_any_text_column(
    frame: pl.DataFrame, config: TableConfig, search: str, expected: list[str]
) -> None:
    """The search of the whole table finds each word in any shown ``pl.String`` column."""
    searchable = replace(config, search=True)

    state = parse_state({"t.search": [search]}, searchable)

    assert _keys(frame, state, searchable) == expected


def test_search_columns_are_the_shown_string_columns(
    frame: pl.DataFrame, config: TableConfig
) -> None:
    """Only shown columns of type ``pl.String`` are searched, in display order."""
    frame = frame.with_columns(pl.col("group").cast(pl.Categorical), hidden=pl.lit("x"))

    assert search_columns(config, frame.schema) == ["key", "name", "note"]


def test_search_without_text_columns_matches_nothing() -> None:
    """A search finds no row in a table without text columns."""
    frame = pl.DataFrame({"n": [1, 2]})
    config = replace(SELECTABLE, key="n", columns=(ColumnConfig("n"),), search=True)

    assert _keys(frame, TableState(search="1"), config) == []
    assert _keys(frame, TableState(search=" "), config) == [str(1), str(2)]


def test_search_terms_split_on_whitespace_in_lowercase() -> None:
    """Words are lowercased, split on any whitespace, and kept once."""
    assert search_terms("  B01\tlotA  b01 ") == ["b01", "lota"]
    assert search_terms("   ") == []


@pytest.mark.parametrize(
    "parameters",
    [
        {"t.q__name": ["a"]},
        {"t.eq__group": ["a", "b"]},
        {"t.q__group": ["B"]},
        {"t.q__group": ["a"], "t.eq__group": ["a", "b"], "t.null__group": ["is_not_null"]},
        {"t.min__score": ["1"]},
        {"t.max__when": ["2026-02-01T00:00"]},
        {"t.null__count": ["is_not_null"]},
        {"t.null__group": ["is_null"]},
        {"t.eq__group": ["a"], "t.null__when": ["is_not_null"], "t.sort": ["score"]},
        {"t.search": ["A"]},
        {"t.search": ["a"], "t.eq__group": ["a", "b"], "t.sort": ["score"], "t.order": ["desc"]},
    ],
)
def test_matching_keys_follow_every_filter_over_all_pages(
    frame: pl.DataFrame, config: TableConfig, parameters: dict[str, list[str]]
) -> None:
    """The header checkbox's keys are exactly the filtered rows, shown on this page or not."""
    config = replace(config, search=True)
    state = parse_state(parameters, config)
    expected = (
        frame.filter(filter_expression(state, config, frame.schema))
        .pipe(lambda rows: sort_frame(rows.lazy(), state, config).collect())
        .get_column("key")
        .to_list()
    )

    first = apply_state(frame, state, config)
    last = apply_state(frame, replace(state, page=first.page.count), config)

    assert first.matching_keys == expected
    assert last.matching_keys == expected
    shown = [*first.row_keys, *(last.row_keys if first.page.count > 1 else [])]
    assert shown == expected


def test_count_values_counts_choices_and_nulls_over_every_row(
    frame: pl.DataFrame, config: TableConfig
) -> None:
    """Choice values and nulls are counted over every row, whatever the filters."""
    counts = count_values(frame.lazy(), config)

    assert counts.values == {"group": {"a": 2, "b": 1}}
    assert counts.nulls == {"name": 0, "group": 1, "count": 1, "score": 1, "when": 1}
    filtered = apply_state(frame, TableState(equals={"group": ("b",)}), config)
    assert filtered.counts == counts


def test_count_values_keeps_column_names_apart_from_its_own() -> None:
    """Columns named like the count's fields are counted correctly."""
    frame = pl.DataFrame({"value": ["x", "x", None], "n": ["y", None, None]})
    config = replace(
        SELECTABLE,
        key="value",
        columns=(ColumnConfig("value", filter="choice"), ColumnConfig("n", filter="choice")),
        selectable=False,
    )

    counts = count_values(frame, config)

    assert counts.values == {"value": {"x": 2}, "n": {"y": 1}}
    assert counts.nulls == {"value": 1, "n": 2}


def test_count_values_without_filters_is_empty(frame: pl.DataFrame) -> None:
    """A table without filters counts nothing."""
    config = replace(SELECTABLE, columns=(ColumnConfig("key"),), selectable=False)

    assert count_values(frame, config) == ColumnCounts(values={}, nulls={})


def test_apply_state_names_the_type_of_every_shown_column(
    frame: pl.DataFrame, config: TableConfig
) -> None:
    """Each shown column has its short polars type name."""
    view = apply_state(frame, TableState(), config)

    assert view.types == {
        "key": "str",
        "name": "str",
        "group": "str",
        "count": "i64",
        "score": "f64",
        "when": "datetime[μs]",
        "note": "str",
    }


@pytest.mark.parametrize(
    ("state", "expected"),
    [
        (TableState(), ["k1", "k2", "k3", "k4"]),
        (TableState(sort_by="key"), ["k1", "k2", "k3", "k4"]),
        (TableState(sort_by="key", descending=True), ["k4", "k3", "k2", "k1"]),
        (TableState(sort_by="name"), ["k1", "k3", "k4", "k2"]),
        (TableState(sort_by="group"), ["k1", "k4", "k2", "k3"]),
        (TableState(sort_by="group", descending=True), ["k2", "k1", "k4", "k3"]),
        (TableState(sort_by="count"), ["k3", "k4", "k1", "k2"]),
        (TableState(sort_by="score", descending=True), ["k2", "k4", "k1", "k3"]),
        (TableState(sort_by="when"), ["k1", "k3", "k2", "k4"]),
    ],
)
def test_apply_state_sorts_with_nulls_last_and_stable_ties(
    frame: pl.DataFrame, config: TableConfig, state: TableState, expected: list[str]
) -> None:
    """Sorting puts nulls last and keeps the frame's order among ties.

    ``key`` is a ``frame_order`` column, so it keeps or reverses the frame.
    """
    assert _keys(frame, state, config) == expected


@pytest.fixture
def signed() -> pl.DataFrame:
    """Return rows of a signed float, a signed integer, and a text column."""
    return pl.DataFrame(
        {
            "key": ["k1", "k2", "k3", "k4", "k5"],
            "r": [0.5, -0.9, None, 0.1, -0.5],
            "n": [-3, 2, 1, None, -1],
            "text": ["-b", "a", "-c", "d", "e"],
        }
    )


@pytest.fixture
def signed_config() -> TableConfig:
    """Return a selectable table over every column of ``signed``."""
    return replace(
        SELECTABLE,
        table_id="s",
        columns=(
            ColumnConfig("key", frame_order=True),
            ColumnConfig("r", filter="number"),
            ColumnConfig("n"),
            ColumnConfig("text", filter="text"),
        ),
        url="/table",
    )


@pytest.mark.parametrize(
    ("state", "expected"),
    [
        (TableState(sort_by="r", absolute=True), ["k4", "k1", "k5", "k2", "k3"]),
        (TableState(sort_by="r", descending=True, absolute=True), ["k2", "k1", "k5", "k4", "k3"]),
        (TableState(sort_by="n", absolute=True), ["k3", "k5", "k2", "k1", "k4"]),
        (TableState(sort_by="n", descending=True, absolute=True), ["k1", "k2", "k3", "k5", "k4"]),
        (TableState(sort_by="text", absolute=True), ["k1", "k3", "k2", "k4", "k5"]),
        (TableState(sort_by="key", descending=True, absolute=True), ["k5", "k4", "k3", "k2", "k1"]),
    ],
)
def test_apply_state_sorts_numeric_columns_by_absolute_values(
    signed: pl.DataFrame, signed_config: TableConfig, state: TableState, expected: list[str]
) -> None:
    """An absolute sort compares |value| of a numeric column, with nulls last and stable ties.

    The text and ``frame_order`` columns ignore it.
    """
    assert apply_state(signed, state, signed_config).matching_keys == expected
    assert sort_frame(signed.lazy(), state, signed_config).collect()["key"].to_list() == expected


@pytest.mark.parametrize(
    ("dtype", "bits"),
    [(pl.Int8, 8), (pl.Int16, 16), (pl.Int32, 32), (pl.Int64, 64), (pl.Int128, 128)],
)
@pytest.mark.parametrize(
    ("descending", "expected"),
    [(False, ["k2", "k3", "k1", "k4"]), (True, ["k1", "k3", "k2", "k4"])],
)
def test_absolute_sort_puts_the_smallest_integer_farthest_from_zero(
    dtype: type[pl.DataType], bits: int, descending: bool, expected: list[str]
) -> None:
    """The smallest value of a signed integer type sorts as the largest absolute value."""
    frame = pl.DataFrame(
        {"key": ["k1", "k2", "k3", "k4"], "n": [-(2 ** (bits - 1)), -1, 2, None]},
        schema={"key": pl.String, "n": dtype},
    )
    config = replace(
        SELECTABLE, table_id="s", columns=(ColumnConfig("key"), ColumnConfig("n")), selectable=False
    )
    state = TableState(sort_by="n", descending=descending, absolute=True)

    assert sort_frame(frame.lazy(), state, config).collect()["key"].to_list() == expected


def test_absolute_sortable_lists_the_numeric_columns(
    frame: pl.DataFrame, config: TableConfig, signed: pl.DataFrame, signed_config: TableConfig
) -> None:
    """Sortable numeric columns sort by absolute values; unsortable and ``frame_order`` ones do not."""
    unsorted = replace(
        signed_config,
        columns=(
            ColumnConfig("key"),
            ColumnConfig("r", sortable=False),
            ColumnConfig("n", frame_order=True),
        ),
    )

    assert absolute_sortable(config, frame.schema) == {"count", "score"}
    assert absolute_sortable(signed_config, signed.schema) == {"r", "n"}
    assert absolute_sortable(unsorted, signed.schema) == frozenset()
    assert apply_state(frame, TableState(), config).absolute_sortable == {"count", "score"}


def test_apply_state_returns_one_page_and_every_matching_key(
    frame: pl.DataFrame, config: TableConfig
) -> None:
    """The rows are one page; the keys cover every page; a far page shows the last."""
    view = apply_state(frame, TableState(page=9), config)

    assert [row["key"] for row in view.rows] == ["k3", "k4"]
    assert view.rows[0]["note"] == "third"
    assert (view.page.number, view.page.count, view.page.start, view.page.end) == (2, 2, 3, 4)
    assert view.matching_keys == ["k1", "k2", "k3", "k4"]


def test_apply_state_without_matches_has_an_empty_page(
    frame: pl.DataFrame, config: TableConfig
) -> None:
    """No matching row gives one empty page."""
    view = apply_state(frame, TableState(text={"name": "zzz"}), config)

    assert view.rows == []
    assert (view.page.total, view.page.start, view.page.end) == (0, 0, 0)


def test_apply_state_lists_no_keys_for_a_table_without_selection(
    frame: pl.DataFrame, config: TableConfig
) -> None:
    """Only a selectable table lists the matching keys."""
    plain = replace(config, selectable=False)

    assert apply_state(frame, TableState(), plain).matching_keys == []


def test_choice_options_come_from_the_frame_or_the_caller(
    frame: pl.DataFrame, config: TableConfig
) -> None:
    """Choices are the sorted distinct values unless the caller gives them."""
    assert summarize_table(frame, config).options == {"group": ["a", "b"]}
    assert apply_state(frame, TableState(), config).options == {"group": ["a", "b"]}
    summary = summarize_table(frame, config, {"group": ("b", "z")})
    given = apply_state(frame, TableState(), config, summary)
    assert given.options == {"group": ["b", "z"]}
    assert given.counts.values == {"group": {"a": 2, "b": 1}}


def test_apply_state_keeps_integer_bounds_exact() -> None:
    """Integer bounds are not rounded to floats against integer columns."""
    frame = pl.DataFrame({"key": ["a", "b"], "big": [2**53, 2**53 + 1]})
    config = replace(SELECTABLE, columns=(ColumnConfig("key"), ColumnConfig("big", filter="number")))

    state = parse_state({"t.min__big": [str(2**53 + 1)]}, config)

    assert state.ranges == {"big": (2**53 + 1, None)}
    assert apply_state(frame, state, config).matching_keys == ["b"]


def test_apply_state_gives_the_same_text_for_row_and_matching_keys() -> None:
    """Keys of any type have one text form for the rows and the selection."""
    frame = pl.DataFrame({"when": [datetime.fromisoformat("2026-01-01")], "flag": [True]})
    for key in ("when", "flag"):
        config = replace(SELECTABLE, key=key, columns=(ColumnConfig(key),))

        view = apply_state(frame.lazy(), TableState(), config)

        assert view.row_keys == view.matching_keys
        assert view.row_keys == frame.select(pl.col(key).cast(pl.String)).to_series().to_list()


def test_apply_state_pages_a_lazy_frame_without_selection(
    frame: pl.DataFrame, config: TableConfig
) -> None:
    """A table without selection counts the matching rows of a LazyFrame."""
    plain = replace(config, selectable=False, page_size=3)

    view = apply_state(frame.lazy(), TableState(sort_by="count", page=2), plain)

    assert view.page.total == 4
    assert view.row_keys == ["k2"]
    assert [row["key"] for row in view.rows] == ["k2"]


@pytest.mark.parametrize(
    ("values", "bound", "expected"),
    [
        # Integer bounds past the Polars integer range against a float column.
        ([1e38, 1e40], str(10**39), ["b"]),
        ([1e38, 1e40], str(10**400), []),
        # A float bound against an integer column.
        ([1, 3], "2.5", ["b"]),
        # An integer bound past 64 bits against an integer column.
        ([1, 3], str(2**70), []),
    ],
)
def test_apply_state_fits_bounds_to_the_column_type(
    values: list[float], bound: str, expected: list[str]
) -> None:
    """Bounds that parse are compared with the column without failing."""
    frame = pl.DataFrame({"key": ["a", "b"], "value": values})
    config = VALUE_CONFIG

    state = parse_state({"t.min__value": [bound]}, config)

    assert apply_state(frame, state, config).matching_keys == expected


def test_apply_state_shows_binary_keys_of_a_table_without_selection() -> None:
    """Only a selectable table casts its keys to text."""
    frame = pl.DataFrame({"key": [b"\xff", b"\xfe"], "label": ["a", "b"]})
    config = replace(SELECTABLE, columns=(ColumnConfig("label"),), selectable=False)

    view = apply_state(frame, TableState(), config)

    assert [row["label"] for row in view.rows] == ["a", "b"]
    assert view.row_keys == [str(b"\xff"), str(b"\xfe")]



@pytest.mark.parametrize(
    ("state", "rows"),
    [
        (TableState(), [{"name": "b", "n": 2}, {"name": "a", "n": 1}]),
        (TableState(sort_by="n"), [{"name": "a", "n": 1}, {"name": "b", "n": 2}]),
    ],
)
def test_apply_state_shows_a_table_without_a_key(state: TableState, rows: list[dict[str, object]]) -> None:
    """A table without a key shows a frame without a key column and has no row keys."""
    frame = pl.DataFrame({"name": ["b", "a"], "n": [2, 1]})
    config = TableConfig(
        table_id="p", columns=(ColumnConfig("name"), ColumnConfig("n", filter="number")), url="/p"
    )

    view = apply_state(frame, state, config)

    assert view.rows == rows
    assert view.page == Page(number=1, count=1, total=2, start=1, end=2)
    assert view.row_keys == []
    assert view.matching_keys == []
INT64_MIN = -(2**63)
UINT64_MAX = 2**64 - 1


@pytest.mark.parametrize(
    ("dtype", "values", "side", "bound", "expected"),
    [
        # Bounds just past the limits of the column type.
        (pl.Int64, [INT64_MIN, INT64_MIN + 1], "max", INT64_MIN - 1, []),
        (pl.Int64, [INT64_MIN, INT64_MIN + 1], "min", INT64_MIN - 1, ["a", "b"]),
        (pl.Int64, [INT64_MIN, INT64_MIN + 1], "max", INT64_MIN, ["a"]),
        (pl.UInt64, [UINT64_MAX - 1, UINT64_MAX], "min", UINT64_MAX + 1, []),
        (pl.UInt64, [UINT64_MAX - 1, UINT64_MAX], "max", UINT64_MAX + 1, ["a", "b"]),
        (pl.UInt64, [UINT64_MAX - 1, UINT64_MAX], "min", UINT64_MAX, ["b"]),
        (pl.Int64, [2**63 - 2, 2**63 - 1], "min", 2**63, []),
        (pl.Int64, [2**63 - 2, 2**63 - 1], "max", 2**63, ["a", "b"]),
        (pl.UInt64, [UINT64_MAX - 1, UINT64_MAX], "min", -1, ["a", "b"]),
        (pl.UInt64, [UINT64_MAX - 1, UINT64_MAX], "max", -1, []),
        (pl.Int8, [-128, 127], "min", 127, ["b"]),
        (pl.Int8, [-128, 127], "max", 200, ["a", "b"]),
        (pl.UInt8, [0, 255], "min", 256, []),
        # Bounds inside a 128-bit column.
        (pl.UInt128, [2**128 - 2, 2**128 - 1], "min", 2**128 - 1, ["b"]),
        (pl.UInt128, [2**128 - 2, 2**128 - 1], "min", 2**128, []),
        (pl.Int128, [2**70, 2**70 + 1], "min", 2**70 + 1, ["b"]),
        # Bounds past every integer type of polars.
        (pl.Int64, [1, 2], "min", 2**200, []),
        (pl.Int64, [1, 2], "max", 2**200, ["a", "b"]),
        (pl.Int64, [1, 2], "min", -(2**200), ["a", "b"]),
        (pl.Int64, [1, 2], "max", -(2**200), []),
    ],
)
def test_apply_state_compares_integer_columns_exactly(
    dtype: pl.DataType, values: list[int], side: str, bound: int, expected: list[str]
) -> None:
    """Integer bounds keep their precision against integer columns of any width."""
    frame = pl.DataFrame({"key": ["a", "b"], "value": pl.Series(values, dtype=dtype)})
    config = VALUE_CONFIG

    state = parse_state({f"t.{side}__value": [str(bound)]}, config)

    assert apply_state(frame, state, config).matching_keys == expected


def test_apply_state_out_of_range_bounds_skip_nulls() -> None:
    """A bound past every integer type still matches no null value."""
    frame = pl.DataFrame({"key": ["a", "b"], "value": [1, None]})
    config = VALUE_CONFIG

    state = parse_state({"t.min__value": [str(-(2**200))]}, config)

    assert apply_state(frame, state, config).matching_keys == ["a"]

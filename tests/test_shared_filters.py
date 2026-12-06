"""Tests for the filter meaning shared with tables without ``TableConfig``."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime

import polars as pl
import pytest

from awesome_datatable import ColumnConfig, TableConfig, TableState, parse_state
from awesome_datatable.query import filter_condition, filter_expression, search_columns
from awesome_datatable.state import parse_bound


def _filtered_keys(frame: pl.DataFrame, condition: pl.Expr) -> list[str]:
    """Return the keys of the rows a condition selects, in frame order."""
    return frame.filter(condition).get_column("key").to_list()


@pytest.mark.parametrize(
    ("state", "expected"),
    [
        (TableState(), ["k1", "k2", "k3", "k4"]),
        # Search of the whole table.
        (TableState(search="ALPHA"), ["k1", "k4"]),
        (TableState(search="k1 first"), ["k1"]),
        (TableState(search="b"), ["k2", "k4"]),
        (TableState(search="2026"), []),
        # Column searches and values.
        (TableState(text={"name": "BET alp"}), ["k4"]),
        (TableState(text={"group": "a"}), ["k1", "k4"]),
        (TableState(equals={"group": ("b", "a")}), ["k1", "k2", "k4"]),
        # Integer, float, and datetime bounds.
        (TableState(ranges={"count": (2, None)}), ["k1", "k4"]),
        (TableState(ranges={"count": (None, 2.5)}), ["k3", "k4"]),
        (TableState(ranges={"count": (-(2**200), 2**200)}), ["k1", "k3", "k4"]),
        (TableState(ranges={"score": (0.5, 1.0)}), ["k1", "k4"]),
        (TableState(ranges={"when": (datetime.fromisoformat("2026-02-01"), None)}), ["k2", "k3"]),
        # Null filters.
        (TableState(nulls={"group": "is_null"}), ["k3"]),
        (TableState(nulls={"when": "is_not_null"}), ["k1", "k2", "k3"]),
        # Every kind together, with AND.
        (
            TableState(
                search="a",
                text={"name": "alpha"},
                equals={"group": ("a",)},
                ranges={"count": (2, 3), "score": (None, 1.0)},
                nulls={"when": "is_not_null"},
            ),
            ["k1"],
        ),
        (
            TableState(search="first", ranges={"when": (datetime.fromisoformat("2026-01-01"), datetime.fromisoformat("2026-02-01"))}),
            ["k1"],
        ),
        (TableState(equals={"group": ("a",)}, nulls={"group": "is_null"}), []),
    ],
)
def test_filter_condition_matches_filter_expression(
    frame: pl.DataFrame, config: TableConfig, state: TableState, expected: list[str]
) -> None:
    """Given ``search_columns``, the condition selects the rows of ``filter_expression``."""
    searchable = replace(config, search=True)
    searched = search_columns(searchable, frame.schema)

    shared = _filtered_keys(frame, filter_condition(state, searched, frame.schema))

    assert shared == _filtered_keys(frame, filter_expression(state, searchable, frame.schema))
    assert shared == expected


def test_filter_condition_matches_a_parsed_state(frame: pl.DataFrame, config: TableConfig) -> None:
    """A state parsed from query parameters filters the same through both functions."""
    searchable = replace(config, search=True)
    state = parse_state(
        {"t.search": ["a"], "t.min__count": ["1"], "t.max__when": ["2026-02-01"], "t.null__group": ["is_not_null"]},
        searchable,
    )

    shared = filter_condition(state, search_columns(searchable, frame.schema), frame.schema)

    assert _filtered_keys(frame, shared) == _filtered_keys(
        frame, filter_expression(state, searchable, frame.schema)
    ) == ["k1"]


@pytest.mark.parametrize(
    ("search", "searched", "expected"),
    [
        ("b", ["name"], ["k2", "k4"]),
        ("b", ["note"], []),
        ("third", ["name"], []),
        ("third", ["note"], ["k3"]),
        ("k3 third", ["key", "note"], ["k3"]),
        ("k3 third", ["key"], []),
    ],
)
def test_filter_condition_searches_only_the_given_columns(
    frame: pl.DataFrame, search: str, searched: list[str], expected: list[str]
) -> None:
    """Without ``TableConfig``, only the ``searched`` columns hold the words of the search."""
    condition = filter_condition(TableState(search=search), searched, frame.schema)

    assert _filtered_keys(frame, condition) == expected


def test_filter_condition_without_searched_columns_matches_no_searched_row(frame: pl.DataFrame) -> None:
    """With no searched column, a search with any word matches no row; a blank one keeps all."""
    assert _filtered_keys(frame, filter_condition(TableState(search="alpha"), [], frame.schema)) == []
    assert _filtered_keys(frame, filter_condition(TableState(search="  "), [], frame.schema)) == [
        "k1",
        "k2",
        "k3",
        "k4",
    ]


@pytest.mark.parametrize(
    "changes",
    [
        {"sort_by": "count"},
        {"descending": True},
        {"absolute": True},
        {"page": 3},
        {"page_size": 50},
        {"parts": True},
        {"sort_by": "score", "descending": True, "absolute": True, "page": 2, "page_size": 1, "parts": True},
    ],
)
def test_filter_condition_ignores_the_fields_other_than_filters(
    frame: pl.DataFrame, changes: dict[str, object]
) -> None:
    """Sort, page, and response fields do not change the selected rows."""
    state = TableState(search="a", ranges={"count": (1, None)}, nulls={"group": "is_not_null"})
    searched = ["name", "note"]

    plain = _filtered_keys(frame, filter_condition(state, searched, frame.schema))
    changed = _filtered_keys(frame, filter_condition(replace(state, **changes), searched, frame.schema))

    assert changed == plain == ["k1", "k4"]


@pytest.mark.parametrize(
    ("text", "kind", "expected"),
    [
        (" 9007199254740993 ", "number", 9007199254740993),
        ("1.5", "number", 1.5),
        ("-3", "number", -3),
        ("+7", "number", 7),
        ("1e3", "number", 1000.0),
        ("", "number", None),
        ("   ", "datetime", None),
        ("2026-02-01T00:00", "datetime", datetime.fromisoformat("2026-02-01")),
        (" 2026-03-01 12:30 ", "datetime", datetime.fromisoformat("2026-03-01T12:30")),
    ],
)
def test_parse_bound_reads_numbers_and_datetimes(text: str, kind: str, expected: object) -> None:
    """Integers stay ``int``, other numbers are ``float``, and blank is an open bound."""
    bound = parse_bound(text, kind)

    assert bound == expected
    assert type(bound) is type(expected)


@pytest.mark.parametrize("value", [2**63, 2**64 + 1, -(2**63) - 1, 2**200])
def test_parse_bound_keeps_large_integers_exact(value: int) -> None:
    """An integer past the 64-bit range stays an exact ``int``."""
    bound = parse_bound(str(value), "number")

    assert type(bound) is int
    assert bound == value


@pytest.mark.parametrize(
    ("text", "kind"),
    [("x", "number"), ("1..2", "number"), ("2026-13-01", "datetime"), ("soon", "datetime")],
)
def test_parse_bound_raises_value_error_for_unreadable_text(text: str, kind: str) -> None:
    """Unreadable text raises the ``ValueError`` of the parser."""
    with pytest.raises(ValueError):
        parse_bound(text, kind)


def test_parse_state_wraps_unreadable_bounds_in_the_same_error() -> None:
    """``parse_state`` still names the parameter and the raw value of a bad bound."""
    config = TableConfig(
        table_id="t", key="key", columns=(ColumnConfig("key"), ColumnConfig("n", filter="number")), url="/"
    )

    with pytest.raises(ValueError, match=r"^invalid bound for 't\.min__n': ' x '$"):
        parse_state({"t.min__n": [" x "]}, config)

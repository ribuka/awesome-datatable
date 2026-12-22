"""Tests for counting the distributions of columns named by a list."""

from __future__ import annotations

from datetime import date

import polars as pl
import pytest

from awesome_datatable import ColumnConfig, Histogram, TableConfig, TopValues
from awesome_datatable.histograms import count_column_histograms, count_histograms


@pytest.fixture
def frame() -> pl.DataFrame:
    """Return columns of every kind: numbers, a date, categories, a bool, text."""
    return pl.DataFrame(
        {
            "i": [1, 5, None, 9, 30],
            "f": [0.5, float("nan"), 2.5, None, float("inf")],
            "t": [date(2026, 1, day) for day in (1, 3, 5, 7, 9)],
            "c": pl.Series(["a", "b", "a", None, "c"], dtype=pl.Categorical),
            "b": [True, False, True, True, None],
            "s": ["x", "y", "z", "x", None],
            "empty": pl.Series([None] * 5, dtype=pl.Float64),
        }
    )


def test_only_the_named_columns_are_counted_in_their_order(frame: pl.DataFrame) -> None:
    """The result has the named columns, in the order of the names."""
    histograms = count_column_histograms(frame, ["c", "f", "s"])

    assert list(histograms) == ["c", "f"]
    assert isinstance(histograms["c"], TopValues)
    assert isinstance(histograms["f"], Histogram)


def test_a_single_column_of_a_selected_frame_is_counted(frame: pl.DataFrame) -> None:
    """A frame holding only the column, with the schema of the whole frame, counts it."""
    schema = frame.schema

    histograms = count_column_histograms(frame.lazy().select("t"), ["t"], schema)

    assert histograms == {"t": count_histograms(frame, _config(frame), schema)["t"]}


def test_the_result_is_that_of_count_histograms(frame: pl.DataFrame) -> None:
    """Counting every column by name gives what the table counts for its columns."""
    config = _config(frame)

    assert count_column_histograms(frame, frame.columns) == count_histograms(frame, config)
    assert count_column_histograms(frame, []) == {}


def test_every_column_is_counted_in_two_queries(
    frame: pl.DataFrame, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One query for the ranges and the values, one for the bins, however many columns."""
    collect = pl.LazyFrame.collect
    calls: list[None] = []

    def counted(self: pl.LazyFrame, *args: object, **kwargs: object) -> pl.DataFrame:
        calls.append(None)
        # The arguments are passed on as they came; ty cannot match them to an overload.
        return collect(self, *args, **kwargs)  # ty: ignore[no-matching-overload]

    monkeypatch.setattr(pl.LazyFrame, "collect", counted)

    count_column_histograms(frame, frame.columns, frame.schema)

    assert len(calls) == 2


def _config(frame: pl.DataFrame) -> TableConfig:
    """Return a table showing every column of a frame."""
    return TableConfig(
        table_id="t",
        key="i",
        columns=tuple(ColumnConfig(name) for name in frame.columns),
        url="/t",
        histograms=True,
    )

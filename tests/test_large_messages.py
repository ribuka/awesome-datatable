"""Tests of the JSON values of the large table's requests and responses."""

from __future__ import annotations

import json

import pytest

from awesome_datatable_large import (
    CancelledResponse,
    CancelRequest,
    ColumnInfo,
    ColumnStatsRequest,
    ColumnStatsResponse,
    ReadRequest,
    ReadResponse,
    StatsBin,
    StatsHistogram,
    StatsValue,
    TableInfo,
)


def test_read_request_reads_the_json_of_the_spec() -> None:
    """The request of docs/spec.md becomes the fields with tuple ranges."""
    data = json.loads('{"seq": 12, "rows": [1000, 1100], "columns": [20, 70]}')

    assert ReadRequest.from_json(data) == ReadRequest(
        seq=12, rows=(1000, 1100), columns=(20, 70)
    )


def test_read_request_takes_empty_ranges() -> None:
    """A range whose start is its stop is a valid empty range."""
    request = ReadRequest.from_json({"seq": 0, "rows": [5, 5], "columns": [0, 0]})

    assert (request.rows, request.columns) == ((5, 5), (0, 0))


@pytest.mark.parametrize(
    ("data", "field"),
    [
        ([12], "read request"),
        ("seq", "read request"),
        ({"rows": [0, 1], "columns": [0, 1]}, "seq"),
        ({"seq": 1, "columns": [0, 1]}, "rows"),
        ({"seq": 1, "rows": [0, 1]}, "columns"),
        ({"seq": True, "rows": [0, 1], "columns": [0, 1]}, "seq"),
        ({"seq": 1.0, "rows": [0, 1], "columns": [0, 1]}, "seq"),
        ({"seq": "1", "rows": [0, 1], "columns": [0, 1]}, "seq"),
        ({"seq": -1, "rows": [0, 1], "columns": [0, 1]}, "seq"),
        ({"seq": 1, "rows": [-1, 1], "columns": [0, 1]}, "rows"),
        ({"seq": 1, "rows": [0, False], "columns": [0, 1]}, "rows"),
        ({"seq": 1, "rows": [0, 1, 2], "columns": [0, 1]}, "rows"),
        ({"seq": 1, "rows": {"start": 0}, "columns": [0, 1]}, "rows"),
        ({"seq": 1, "rows": [0, 1], "columns": [3, 2]}, "columns"),
        ({"seq": 1, "rows": [0, 1], "columns": [0, 1.5]}, "columns"),
        ({"seq": 1, "rows": [0, 1], "columns": [0, 1], "sort": "f00"}, "sort"),
    ],
)
def test_read_request_rejects_an_invalid_request(data: object, field: str) -> None:
    """A wrong, missing, or unknown field raises ValueError naming it."""
    with pytest.raises(ValueError, match=field):
        ReadRequest.from_json(data)


def test_read_request_checks_its_fields_when_made_directly() -> None:
    """The constructor rejects what from_json rejects."""
    with pytest.raises(ValueError, match="rows"):
        ReadRequest(seq=1, rows=(4, 2), columns=(0, 1))


def test_read_response_writes_the_json_of_the_spec() -> None:
    """The response is the JSON object of docs/spec.md, ranges as lists."""
    response = ReadResponse(
        seq=12,
        total_rows=100_000_000,
        total_columns=60,
        rows=(1000, 1100),
        columns=(ColumnInfo(name="f00", type="f64"),),
        cells=[["0.12", None]],
    )

    data = response.to_json()

    assert data == {
        "seq": 12,
        "total_rows": 100_000_000,
        "total_columns": 60,
        "rows": [1000, 1100],
        "columns": [{"name": "f00", "type": "f64"}],
        "cells": [["0.12", None]],
    }
    assert json.loads(json.dumps(data)) == data


def test_cancelled_response_writes_the_cancelled_mark() -> None:
    """A cancelled read answers its seq and ``cancelled: true``."""
    assert (
        json.dumps(CancelledResponse(seq=12).to_json())
        == '{"seq": 12, "cancelled": true}'
    )


def test_cancel_request_reads_its_seq() -> None:
    """The cancel request is the seq of the read request."""
    assert CancelRequest.from_json({"seq": 12}) == CancelRequest(seq=12)


@pytest.mark.parametrize(
    ("data", "field"),
    [
        (None, "cancel request"),
        ({}, "seq"),
        ({"seq": False}, "seq"),
        ({"seq": -3}, "seq"),
        ({"seq": 1, "rows": [0, 1]}, "rows"),
    ],
)
def test_cancel_request_rejects_an_invalid_request(data: object, field: str) -> None:
    """The cancel request checks seq as the read request does."""
    with pytest.raises(ValueError, match=field):
        CancelRequest.from_json(data)


def test_table_info_writes_every_column_in_order() -> None:
    """The table information counts its columns and lists them in order."""
    info = TableInfo(
        total_rows=3,
        columns=(
            ColumnInfo(name="i00", type="i64"),
            ColumnInfo(name="s00", type="str"),
        ),
    )

    assert info.total_columns == 2
    assert info.to_json() == {
        "total_rows": 3,
        "total_columns": 2,
        "columns": [{"name": "i00", "type": "i64"}, {"name": "s00", "type": "str"}],
    }


def test_column_stats_request_reads_the_json_of_the_spec() -> None:
    """The request of docs/spec.md becomes its seq and column."""
    data = json.loads('{"seq": 31, "column": 20}')

    assert ColumnStatsRequest.from_json(data) == ColumnStatsRequest(seq=31, column=20)
    assert ColumnStatsRequest.from_json({"seq": 0, "column": 0}).column == 0


@pytest.mark.parametrize(
    ("data", "field"),
    [
        ([31, 20], "column stats request"),
        ({"column": 20}, "seq"),
        ({"seq": 31}, "column"),
        ({"seq": True, "column": 20}, "seq"),
        ({"seq": 31, "column": False}, "column"),
        ({"seq": 31, "column": -1}, "column"),
        ({"seq": -1, "column": 20}, "seq"),
        ({"seq": 31, "column": 2.0}, "column"),
        ({"seq": 31, "column": "20"}, "column"),
        ({"seq": 31, "column": 20, "rows": [0, 1]}, "rows"),
    ],
)
def test_column_stats_request_rejects_an_invalid_request(data: object, field: str) -> None:
    """A wrong, missing, or unknown field raises ValueError naming it, as for a read."""
    with pytest.raises(ValueError, match=field):
        ColumnStatsRequest.from_json(data)


def test_column_stats_request_checks_its_fields_when_made_directly() -> None:
    """The constructor rejects what from_json rejects."""
    with pytest.raises(ValueError, match="column"):
        ColumnStatsRequest(seq=1, column=-2)


def test_column_stats_response_of_a_histogram_writes_the_json_of_the_spec() -> None:
    """A histogram column answers its bins and no values."""
    response = ColumnStatsResponse(
        seq=31,
        column=ColumnInfo(name="f00", type="f64"),
        rows=100_000_000,
        nulls=0,
        histogram=StatsHistogram(
            kind="float",
            minimum="0",
            maximum="1",
            bins=(StatsBin(lower="0", upper="0.05", count=4_999_213),),
        ),
        values=None,
        others=0,
    )

    data = response.to_json()

    assert data == {
        "seq": 31,
        "column": {"name": "f00", "type": "f64"},
        "rows": 100_000_000,
        "nulls": 0,
        "histogram": {
            "kind": "float",
            "minimum": "0",
            "maximum": "1",
            "bins": [{"lower": "0", "upper": "0.05", "count": 4_999_213, "in_filter": True}],
        },
        "values": None,
        "others": 0,
    }
    assert json.loads(json.dumps(data)) == data


def test_column_stats_response_of_values_writes_them_in_order() -> None:
    """A category column answers its values in their order and the rows of the others."""
    response = ColumnStatsResponse(
        seq=4,
        column=ColumnInfo(name="c00", type="cat"),
        rows=10,
        nulls=1,
        histogram=None,
        values=(StatsValue(value="v00", count=5), StatsValue(value="v01", count=3)),
        others=1,
    )

    assert response.to_json() == {
        "seq": 4,
        "column": {"name": "c00", "type": "cat"},
        "rows": 10,
        "nulls": 1,
        "histogram": None,
        "values": [
            {"value": "v00", "count": 5, "in_filter": True},
            {"value": "v01", "count": 3, "in_filter": True},
        ],
        "others": 1,
    }


def test_column_stats_response_of_a_text_column_has_only_counts() -> None:
    """A column without a histogram or values answers null for both."""
    data = ColumnStatsResponse(
        seq=1,
        column=ColumnInfo(name="s00", type="str"),
        rows=3,
        nulls=2,
        histogram=None,
        values=None,
        others=0,
    ).to_json()

    assert (data["histogram"], data["values"], data["others"]) == (None, None, 0)

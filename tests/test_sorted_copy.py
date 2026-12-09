"""Tests of the reader of the sorted-view benchmark (``benchmarks/large_table/sorted_copy.py``)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import polars as pl
import pytest

from awesome_datatable_large import ReadRequest, ReadResponse, View, ViewSort
from benchmarks.large_table.sorted_copy import PLANS, SortedCopyReader


@pytest.fixture(params=PLANS)
def reader(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[SortedCopyReader]:
    """Return a reader of a three-row table with each plan."""
    path = tmp_path / "table.parquet"
    pl.DataFrame({"a": [3, 1, 2], "b": ["x", "y", "z"]}).write_parquet(path)
    cache_dir = tmp_path / "cache"
    cache_dir.mkdir()
    sorted_reader = SortedCopyReader([path], cache_dir=cache_dir, plan=request.param)
    yield sorted_reader
    sorted_reader.close()


def test_a_sorted_read_of_no_columns_gives_the_rows_without_cells(
    reader: SortedCopyReader,
) -> None:
    """An empty column range of a sorted view gives no columns but the rows' numbers.

    Every plan answers as plan A (the reader of the package) does: the rows
    of the view in its order, and no column or cell list.
    """
    response = reader.read(
        ReadRequest(seq=1, rows=(0, 3), columns=(2, 2), view=View(sort=ViewSort("a")))
    )

    assert isinstance(response, ReadResponse)
    assert response.rows == (0, 3)
    assert response.columns == ()
    assert response.cells == []
    assert response.row_numbers == [1, 2, 0]

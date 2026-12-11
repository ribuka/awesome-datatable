"""A table of tens of millions of rows and columns, read in ranges as JSON.

This package does not import polars: an application can use the API
messages and serve the script and stylesheet (``STATIC_DIR``) in a process
that never loads polars. The reading side,
``awesome_datatable_large.reader.LargeTableReader``, imports polars and is
not re-exported here; import it explicitly. See ``README.md`` for its use.
"""

from .assets import STATIC_DIR
from .messages import (
    CancelledResponse,
    CancelRequest,
    ColumnInfo,
    ColumnStatsRequest,
    ColumnStatsResponse,
    CopyState,
    ReadRequest,
    ReadResponse,
    StatsBin,
    StatsHistogram,
    StatsValue,
    TableInfo,
    View,
    ViewFilters,
    ViewSort,
)

__all__ = [
    "STATIC_DIR",
    "CancelRequest",
    "CancelledResponse",
    "ColumnInfo",
    "ColumnStatsRequest",
    "ColumnStatsResponse",
    "CopyState",
    "ReadRequest",
    "ReadResponse",
    "StatsBin",
    "StatsHistogram",
    "StatsValue",
    "TableInfo",
    "View",
    "ViewFilters",
    "ViewSort",
]

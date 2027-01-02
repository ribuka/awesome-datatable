# Requests and responses

The JSON messages between the page and the reader, how to cancel a read, and the routes an application adds.

## Messages

Every message is a frozen dataclass whose JSON value is what the `json`
module reads and writes (not text), so the application decides how it
travels: HTTP, a pipe to a child process, and so on.

| Call | Request | Response |
| --- | --- | --- |
| `reader.info()` | None | `TableInfo` |
| `reader.read(ReadRequest.from_json(data))` | `{"seq": 12, "rows": [1000, 1100], "columns": [20, 70]}`, optionally with `"view"` | `ReadResponse` or `CancelledResponse` |
| `reader.column_stats(ColumnStatsRequest.from_json(data))` | `{"seq": 31, "column": 20}`, optionally with `"view"` | `ColumnStatsResponse` or `CancelledResponse` |
| `reader.cancel(CancelRequest.from_json(data).seq)` | `{"seq": 12}` | `True` if a read or a summary of `seq` was running |

- `TableInfo.to_json()`: `{"total_rows": 100000000, "total_columns": 60,
  "columns": [{"name": "i00", "type": "i64", "filter": "number"}, ...]}`,
  every column in the input's order. The page reads it first for the
  table's size and headers. `filter` (`ColumnInfo.filter`) is the kind of
  the column's filter, from its type (see [Sort and filters](filters.md#view)).
- `ReadRequest`: `seq` is a number the page increases with each request.
  `rows` and `columns` are half-open ranges `[start, stop)`; columns are
  counted by their position in the input. Each value must be a
  non-negative integer (a `bool` is not one) with `start <= stop`.
  `from_json` raises `ValueError`, naming the field, for a value that is
  not an object, a missing, wrong, or unknown field.
- `ReadResponse.to_json()`: `{"seq": 12, "total_rows": 100000000,
  "total_columns": 60, "rows": [1000, 1100], "columns": [{"name": "f00",
  "type": "f64", "filter": "number"}], "cells": [["0.12", null]],
  "row_numbers": [1000, 1001]}`.
  - `total_rows` is the rows of the view: those of the table, or those
    the filters keep.
  - `rows` and the columns are the ranges read: the request's, cut at the
    end of the view and of the table (an empty range reads nothing). With
    a sort or filter, `rows` are positions in the sorted and filtered rows.
  - `cells` is by column: `cells[j][i]` is row `rows[0] + i` of
    `columns[j]`, as the htmx table writes it, and `null` for a missing
    value.
  - `row_numbers` is the input position (from 0) of each row read; without
    a sort or filter it is `list(range(*rows))`.
- `CancelledResponse.to_json()`: `{"seq": 12, "cancelled": true}`.
- `ColumnStatsRequest`: `seq` comes from the same sequence as the reads'
  (the page increases it with each request of either kind), and `column`
  is the column's position in the input. Both are checked as in
  `ReadRequest`; `column_stats` raises `ValueError` for a column at or past
  the number of columns.
- `ColumnStatsResponse.to_json()`: the summary of the column over every
  row, whatever the filters:

  ```json
  {"seq": 31, "column": {"name": "f00", "type": "f64"}, "rows": 100000000, "nulls": 0,
   "histogram": {"kind": "float", "minimum": "0", "maximum": "1",
                 "bins": [{"lower": "0", "upper": "0.05", "count": 4999213, "in_filter": true}]},
   "values": null, "others": 0}
  ```

  - `rows` is the table's rows and `nulls` the column's missing values.
  - `histogram` (`StatsHistogram` of `StatsBin`s): integers up to 64
    bits, floats, dates, and datetimes, cut and written as the htmx table's
    histogram (at most 20 bins; NaN and infinite floats are in no bin;
    `kind` is `"integer"` for integers, dates, and datetimes and `"float"`
    for floats). `null` for the other columns and for a column without a
    value to count (only missing values, NaN, or infinite values).
  - `values` (`StatsValue`s): categoricals, enums, and bools, each value
    (as text; `true` / `false` for bools) with its rows, the most frequent
    first (ties by value), at most 1,000 (`reader.MAX_VALUES`); `others` is
    the rows of the values after them. An empty list when every value is
    missing, and `null` (with `others` 0) for the other columns.
  - Other columns (strings, `Int128`, and so on) have only `rows` and
    `nulls`.
  - `in_filter` marks what the filters of the request's `view` keep, as the
    htmx table marks it (`mark_histograms`): a bin overlapping the column's
    range filter (every bin without one), and a value among those chosen
    (every value when none is chosen). The counts stay those of every row.
    The expression filter marks nothing (it is not a filter of one
    column), but a summary checks it as a read does.

The reader reads only the ranges asked for
(`lazy.select(<columns>).slice(start, stop - start)`); it reads nothing
ahead. The page reads ahead by asking for more than it shows. Errors while
reading (a file that cannot be read, and so on) are raised by `read`.

`column_stats` counts a column's summary in a thread of its own (the
histogram with `count_column_histograms` of `awesome_datatable`, the values
with its `value_counts` and `top_values`), waits for it, and keeps it by
column for the reader's life: a later request for the column returns it at once, and a
request while the column is counted waits for that counting instead of
starting another. A counting that fails raises in every request waiting for
it and is forgotten, so the next request counts again.

## Cancelling

`cancel(seq)` stops the read of `seq` that is running: `read` then returns
`CancelledResponse(seq)` at once, without waiting for polars to stop, and
polars stops the query at its earliest convenience. A `seq` whose read has
ended, or never started, is not cancelled (`False`); a read for which
`cancel` returned `True` always returns `CancelledResponse`, even when its
result arrived at the same time. Of two reads of the
same `seq` at the same time, the later replaces the earlier, and `cancel`
stops the later. The component only offers this entry: stopping work that
does not stop (by killing a child process that reads) is the application's
part.

Reads and summaries share the `seq` of `cancel`. A cancelled
`column_stats` returns `CancelledResponse(seq)` at once (it waits in steps
of 5ms), but the counting goes on to its end and its summary is kept, so
the column's menu opened again shows it at once.

## Routes of an application

The component has no routes; the application adds them with its own
framework. A sketch, whatever the framework:

```python
import json

from awesome_datatable_large import CancelRequest, ColumnStatsRequest, ReadRequest


def table_info() -> str:
    return json.dumps(reader.info().to_json())


def read_cells(body: bytes) -> tuple[int, str]:
    try:
        request = ReadRequest.from_json(json.loads(body))
        response = reader.read(request)
    except ValueError as error:  # also invalid JSON, a sort or filter that does not fit, or a rejected expression
        return 400, json.dumps({"error": str(error)})
    return 200, json.dumps(response.to_json())


def column_summary(body: bytes) -> tuple[int, str]:
    try:
        request = ColumnStatsRequest.from_json(json.loads(body))
        response = reader.column_stats(request)
    except ValueError as error:  # also invalid JSON, a column past the end, or a bad view
        return 400, json.dumps({"error": str(error)})
    return 200, json.dumps(response.to_json())


def cancel_read(body: bytes) -> str:
    seq = CancelRequest.from_json(json.loads(body)).seq
    return json.dumps({"cancelled": reader.cancel(seq)})
```

Run `read_cells` and `column_summary` on a worker thread (not on the event
loop) so that a cancel request can arrive while a read or a summary runs
(the first read of a sort of 100 million rows takes seconds). Map
`ValueError` to status 400: the page then shows
`Failed to apply the sort or filter.` and puts its previous state back.

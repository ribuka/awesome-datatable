# Sort and filters

The sort, the column filters, and the expression filter of a read, and the caches they write.

## View

`ReadRequest` and `ColumnStatsRequest` take an optional `view`, the sort
and filters (`View`, `ViewSort`, `ViewFilters`):

```json
{"seq": 40, "rows": [0, 100], "columns": [0, 50],
 "view": {"sort": {"column": "f00", "descending": true},
          "filters": {"text": {"s00": "v1"}, "equals": {"b00": ["true"]},
                      "ranges": {"f01": ["0.5", null], "t00": [null, "2025-01-01T00:00"]},
                      "nulls": {"i00": "is_not_null"},
                      "expression": "(a > 1) | (b == \"x\")"}}}
```

- `view`, `sort` (or `null`), `filters`, and each kind of filter may be
  left out; without a sort or filter a read is the one of
  [Requests and responses](requests.md#messages).
  `expression` may also be `null`; see [Expression filter](#expression-filter).
- Columns are named. Bounds are strings or `null` (a JSON number loses the
  precision of integers above 2**53) and are read as the htmx table reads
  them (`parse_bound` of `awesome_datatable`: integers stay integers).
- The meaning is the htmx table's (`filter_condition` of
  `awesome_datatable`): `text` keeps values holding every word of the
  search (words separated by whitespace, case ignored), `equals` values
  (as text) equal to one of those chosen, `ranges` values within the
  bounds (both ends included), and `nulls` only the missing values
  (`is_null`) or the others (`is_not_null`). Every filter must hold;
  missing values match no search, value, or bound. Blank entries (an empty
  search, no value, two open bounds, the null filter `""`) filter nothing,
  and texts lose their surrounding whitespace. There is no search of the
  whole table.
- The sort is by one column: missing values last, ties in the input's
  order, `descending` for the largest first (no sort by absolute values).
- The kind of each column's filter (`ColumnInfo.filter`) comes from its
  type:

  | Type | `filter` | Filters |
  | --- | --- | --- |
  | `Categorical`, `Enum`, `Boolean` | `"choice"` | `text`, `equals`, `nulls` |
  | `String` | `"text"` | `text`, `nulls` |
  | numbers | `"number"` | `ranges`, `nulls` |
  | `Date`, `Datetime` | `"datetime"` | `ranges`, `nulls` |
  | others | `null` | none, and no sort |

- `ValueError` (from `from_json`, `read`, or `column_stats`): a view of the
  wrong shape or with an unknown key, an unknown column, a filter that the
  column's kind does not take, a sort by a column whose `filter` is
  `null`, a bound that cannot be read, or a null filter other than
  `is_null` and `is_not_null`. Answer it with status 400 (see
  [Routes of an application](requests.md#routes-of-an-application)); the page then
  puts its previous state back.

## Expression filter

A view may hold one expression filter, `ViewFilters.expression` (the
`"expression"` of `filters`): a text that the application's
`compile_expression` turns into a polars expression, for filters that the
column filters cannot write (`or`, a comparison of two columns, and so
on). The component never evaluates the text: what an expression may do
(such as a list of allowed polars functions) is the application's check,
in `compile_expression`.

```python
import polars as pl


def app_compile_expression(text: str) -> pl.Expr:
    # Parse and check the text with the application's own rules, and raise
    # ValueError with a message for the user when it is not allowed.
    if text == "a > b":
        return pl.col("a") > pl.col("b")
    raise ValueError(f"Not an allowed expression: {text}")


reader = LargeTableReader(files, cache_dir=app_cache_dir, compile_expression=app_compile_expression)
```

- A row is kept when the expression is true and every column filter holds
  (AND). The expression is evaluated over the input's columns only (the
  reader's own columns, such as the row numbers, are added after it, so
  `pl.all()` selects none of them) and over every row of the input, as
  polars' `filter` of the input would; a row where it is null is dropped.
  The sort orders the rows kept.
- The text loses its surrounding whitespace, and a blank one (or `null`)
  is no filter. `compile_expression` gets the stripped text.
- Each text has its own cache: the text, as it is, is part of the cache's
  key (see [Sort and filter caches](#sort-and-filter-caches)), so the same
  text reuses it.
- The column summaries stay those of every row, and the expression marks
  no bin or value (`in_filter` comes from the column filters only).
- `ValueError` from `read` and `column_stats`, with a message for the user
  (answer it with status 400 and `{"error": str(error)}`):
  - `Expression filters are not available.` from a reader made without
    `compile_expression`;
  - the message of the `ValueError` that `compile_expression` raises;
  - `The expression filter cannot be used: <polars' message>` when polars
    cannot evaluate the expression over the table's columns (an unknown
    column, types that cannot be compared, and so on), checked over an
    empty frame of the table's schema, so the check reads no row;
  - `The expression filter must give true or false (it gives <type>).`
    when it gives another type (such as `i64`) or more than one column
    (`it gives 2 columns`).

  Other errors of `compile_expression`, and errors that polars raises only
  while reading the rows, are not turned into `ValueError`.

On the page, the application sets the expression with the handle's
`setExpressionFilter(text)` (the table has no field to type it in) and
reads it back with `expressionFilter()`:

```js
const table = mountLargeTable(element, {
  infoUrl, readUrl, statsUrl, cancelUrl,
  onError: (message) => showMyError(message),  // the server's message of a rejected expression
});
table.setExpressionFilter('(a > 1) | (b == "x")');  // read again from the top
table.setExpressionFilter(null);                     // remove it
```

- `setExpressionFilter(text)` replaces the expression of the state in use
  (the sort and the column filters stay) and reads the table again from
  the top, as any change of the state; `null` or a blank text removes it.
  Called before `ready` resolves, it waits for the table information.
  The corner counts the rows kept (`<rows> of <total>`), as for any filter.
- When the server rejects (400) the state of a `setExpressionFilter` call,
  the page goes back to the state before it without any expression (a
  previous expression is removed too, read again), and passes the
  `"error"` of the 400 answer to `onError`. Without `onError`, the status
  line shows `Failed to apply the sort or filter.`, as for any rejected
  state.
- A change from a column menu keeps the expression in use.

## Sort and filter caches

A read with a sort or filter takes the rows of the view from its cache:
the row numbers of the view, in its order, written once under `cache_dir`
as a Parquet file of one column (`UInt32`, or `UInt64` for a table of
2**32 rows or more), and read by range. The rows are then read by their
numbers from the table itself (rows less than 1,024 apart as one slice,
every slice at the same time).

- The file is `<cache_dir>/<SHA-256 in hex>.parquet`, the hash of
  `{"format": 1, "source": ..., "sort": ..., "filters": ...}` as JSON with
  sorted keys (`source` is `[[absolute path, size, st_mtime_ns], ...]` of
  the files, or the `cache_key` of a `LazyFrame`). The same view of the
  same data reuses the file, even in another reader; a changed file (its
  size or modification time) or another `cache_key` gets another one.
- The rows are written to a temporary name in the same directory
  (`<hex>.<random>.tmp`) and renamed when they are all written, so a cache
  is always whole. Of two requests for the same view at the same time, one
  writes the file and the other waits for it.
- The component never deletes a cache: old ones are only no longer used.
  Each view of a 100-million-row table takes about 300MB; delete `cache_dir`
  when the application wants (for example when it ends).
- `cancel(seq)` while a cache is written stops polars and returns
  `CancelledResponse(seq)` at once; the temporary file is removed when
  polars has stopped. A request waiting for another's cache stops waiting.
  A sort of 100 million rows takes seconds (see [docs/spec.md](../spec.md)); work that
  does not stop is the application's to kill, as for any read.

How long a read of a view takes, once its cache is made (100 rows by 50
columns of 100 million rows by 60 columns, at the 95th percentile; see
[docs/spec.md](../spec.md)):

- A sort scatters its rows over the table, and each one read from the
  input's large row groups decodes a whole page of every requested column
  (50 of the table's 60 here): about 1.2 seconds.
- A filter depends on how far apart the rows it keeps are. Measured with
  rows spread evenly over the whole table: about 0.39 seconds when it keeps
  0.1% of the rows, about 0.74 when it keeps 0.01%, and less than 0.3 when
  it keeps 1% or more. Rows kept next to each other are read as one slice,
  however few they are.

# Reader

How to make the reader of a large table: its arguments and the errors it raises.

```python
reader = LargeTableReader(
    ["data/part-0.parquet", "data/part-1.parquet"],  # or a LazyFrame
    cache_dir=app_cache_dir,  # an existing directory the application owns
)
lazy_reader = LargeTableReader(lazy_frame, cache_dir=app_cache_dir, cache_key="sales-2026-12")
expression_reader = LargeTableReader(
    ["data/part-0.parquet"],
    cache_dir=app_cache_dir,
    compile_expression=app_compile_expression,  # str -> pl.Expr, see filters.md
)
```

- `source` is a `pl.LazyFrame` or a list of Parquet file paths, read as one
  table in their order (`pl.scan_parquet`, made once). Row positions count
  from 0 in the input's order (the files' order, then the rows of each
  file). For a directory of hive partitions, pass
  `pl.scan_parquet(<dir>, hive_partitioning=True)` and a `cache_key`.
- `cache_dir` is required and must be an existing directory: the
  application decides where the caches of sorts and filters go, and when to
  delete them. The component never picks a default place (such as the
  temporary directory). See [Sort and filter caches](filters.md#sort-and-filter-caches).
- `cache_key` names the data of a `LazyFrame` for those caches and is
  required with one: give another key when the data changes. A list of
  files has its key from the files themselves (absolute paths, sizes, and
  modification times), so `cache_key` must be left out.
- `compile_expression` (optional) turns the text of a view's expression
  filter into a polars expression; without it, every expression filter is
  rejected. See [Expression filter](filters.md#expression-filter).
- The schema and the number of rows are read once, when the reader is made.
- `ValueError`: an empty list of files, a `cache_dir` that is not an
  existing directory, a `LazyFrame` without `cache_key` (or with an empty
  one), or a list of files with a `cache_key`. `TypeError`: a source that is
  neither (such as one path as a string).

`read`, `column_stats`, `cancel`, and `info` may be called at the same time
from different threads, such as those of a web server.

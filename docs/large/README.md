# Large tables

What `awesome_datatable_large` is for and how it is split, with links to its documents.

`awesome_datatable_large` shows a table of tens of millions of rows and tens
of thousands of columns by scrolling, not by pages: the page asks the server
for the cells of a range of rows by a range of columns as JSON. It does not
use htmx and does not change the htmx table ([Usage](../usage.md)). The design, its reasons,
and its measurements are in [docs/spec.md](../spec.md).

The package is split in two:

- `awesome_datatable_large` itself imports neither polars nor
  `awesome_datatable`: the requests and responses and their JSON values
  (`messages.py`), and `STATIC_DIR` with the page's script and stylesheet.
  A process that must not load polars (the UI process of an application
  that reads in a child process) uses only this part
  (`tests/test_large_imports.py` checks it in a new process).
- `awesome_datatable_large.reader` reads with polars. It is not re-exported;
  import it explicitly:

  ```python
  from awesome_datatable_large.reader import LargeTableReader
  ```

  The cell texts and the column types are those of the htmx table
  (`format_value` and `dtype_label` of `awesome_datatable`).

## Docs

- [Reader](reader.md): making a `LargeTableReader`, its arguments and errors
- [Requests and responses](requests.md): the JSON messages, cancelling, and the routes an application adds
- [Sort and filters](filters.md): the sort, the column filters, the expression filter, and their caches
- [Page](page.md): mounting the table, its behavior, its handle, its elements and classes, and its CSS variables
- [Column index](column_index.md): the searchable list of columns that scrolls the table

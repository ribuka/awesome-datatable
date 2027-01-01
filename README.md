# <img src="assets/logo.svg" alt="" width="40" align="top"> awesome-datatable

A table of a polars `DataFrame` / `LazyFrame` that is filtered, sorted, and
paged on the server and shown with htmx, for any Python web application that
renders Jinja2 templates.

## Quickstart

```sh
# Try it on a sample table
git clone https://github.com/ribuka/awesome-datatable.git
cd awesome-datatable
uv run examples/quickstart.py
# Open http://127.0.0.1:8000 (Ctrl+C stops the server)

# Add it to your application, in the directory of its pyproject.toml
cd <your-application>
uv add "awesome-datatable @ git+https://github.com/ribuka/awesome-datatable.git"
```

## Docs

- [Usage](docs/usage.md): what an application needs, the steps to add a table, the settings of a column, and the query parameters
- [Browser behavior and events](docs/browser.md): the controls, reloads, selection, what the browser remembers, and the events
- [Styling](docs/styling.md): the elements and classes, and the CSS variables
- [Large tables](docs/large/README.md): `awesome_datatable_large`, a separate component for tens of millions of rows and tens of thousands of columns
- [Development](docs/development.md): the checks and the tests, who files issues, and what each file holds
- [Design of the large table](docs/spec.md): its decisions with their reasons, and the measurements (in Japanese)

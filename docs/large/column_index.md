# Column index

How to mount the list of every column with a search, what it does, its handle, and its elements and classes.

`column_index.js` lists every column of the table with a search; a single
click on an item scrolls the table to that column. Mount it on another
empty element with the table's handle:

```html
<div id="index"></div>
<div id="table"></div>
<script type="module">
  import { mountLargeTable } from "/static/large/large_table.js";
  import { mountColumnIndex } from "/static/large/column_index.js";

  const table = mountLargeTable(document.getElementById("table"), {
    infoUrl: "/large/info",
    readUrl: "/large/read",
    statsUrl: "/large/stats",
    cancelUrl: "/large/cancel",
  });
  const index = mountColumnIndex(document.getElementById("index"), table, {
    jumpable: true,
    describe: (column, position) => null, // e.g. the expression of an added column
  });
  index.setJumpable(false); // e.g. jump only while the table fills the screen
  index.setShown([1, 3, 5]); // e.g. only the added columns; null lists every column
</script>
```

- It does not import `large_table.js`; it uses only the handle's `ready`
  (for the columns) and `scrollToColumn` (for the jump). An application
  with a column list of its own can skip it and call
  `table.scrollToColumn(position, { highlight: true })` itself.
- The element gets the classes `dt-root` and `dt-large-column-index`.
- A search box (`Search columns`), the number of columns found
  (`<n> of <total> columns`), and the list of their names and types, in the
  input's order. Only the items in view are drawn, so 100,000 columns stay
  light.
- The search keeps the columns whose name holds every word of the box, as
  the htmx table's search does: words separated by whitespace, case
  ignored. An empty box lists every column. It narrows on every input.
- While the index is jumpable, a left click on an item (a single click)
  scrolls the table so that the column is just right of the row numbers,
  leaves the rows in view, and highlights its header for 1.5 seconds. A
  later click wins. While it is not jumpable, a click does nothing and
  sends nothing. Right clicks and drags do not jump; there is no key or
  double click for it.
- The application decides when the index is jumpable: `options.jumpable`
  (default `true`) at first, then `setJumpable(on)`.
- `setShown(positions)` keeps only the columns at the given positions
  (indices of `TableInfo.columns`, an array or a `Set`), such as the columns
  the application added; `null` (the default) keeps every column. It
  combines with the search (a column must pass both), keeps the input's
  order, and the count reads `<n> of <total> columns` with `<n>` the columns
  left and `<total>` every column of the table. It can be called before the
  columns arrive.
- `options.describe(column, position)` returns a text to add to an item's
  `title`, on the line after its name and type (and before the jump hint),
  such as the expression of an added column; `null`, `undefined`, or an
  empty string adds nothing. `column` is the entry of `TableInfo.columns`
  (`name`, `type`). It is called each time an item is drawn.
- `Failed to load the columns.` shows when the table's `ready` is rejected.

The handle that `mountColumnIndex` returns:

| Member | Use |
| --- | --- |
| `setJumpable(on)` | Turns the jump by a click on or off; the items drawn get their new `title` at once. |
| `jumpable()` | Whether a click jumps now. |
| `setShown(positions)` | Keeps only the columns at `positions` (an array or a `Set` of indices of `TableInfo.columns`), together with the search; `null` keeps every column. The list goes back to its top. |
| `destroy()` | Stops listening and empties the element. |

Elements and classes of the column index:

| Selector | Element |
| --- | --- |
| `.dt-root.dt-large-column-index` | The element the application gave. |
| `.dt-large-index-search` | The search box (`type="search"`, `aria-label` and `placeholder` `Search columns`). |
| `.dt-large-index-count` | `<n> of <total> columns`. |
| `.dt-large-index-status` | `role="status"`: `Failed to load the columns.`; empty otherwise. |
| `.dt-large-index-list` | The scrolled list (`role="list"`, as high as `--dt-max-height` at most); `.dt-large-index-jumpable` while a click jumps (a pointer cursor on the items). |
| `.dt-large-index-item` | A column (`role="listitem"`, as high as `--dt-large-row-height`, `data-column`: the column's position) with `.dt-large-index-name` and `.dt-large-index-type`; `title` is `<name> (<type>)`, followed by a line with the text of `describe` when it returns one, and by a line `Click to scroll the table to this column` while a click jumps. |
| `.dt-large-index-probe` | A hidden element sized by `--dt-large-row-height`, which the script measures. |

The column's position, for the application's own handling of an event
(such as a menu on `contextmenu`), is `data-column` (the index of the column
in `TableInfo.columns`) on a column's header cell (`.dt-large-colhead`), on
its menu button (`.dt-large-menu-button`), and on an item of the column
index (`.dt-large-index-item`). Applications may read these attributes:

```js
document.addEventListener("contextmenu", (event) => {
  const cell = event.target.closest(".dt-large-colhead, .dt-large-index-item");
  if (cell !== null) {
    event.preventDefault();
    openMyMenu(Number(cell.dataset.column), event.clientX, event.clientY);
  }
});
```

Neither the table nor the column index makes a context menu or listens to
`contextmenu`; the browser's default stays until the application prevents it.

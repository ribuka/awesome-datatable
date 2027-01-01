# Styling

The elements, classes, and data attributes of a table, and the CSS variables that change its look.

## Elements and classes

Every class starts with `dt-`; ids and data attributes are scoped by the
container, so several tables can share a page.

| Selector | Element |
| --- | --- |
| `.dt-root[data-datatable]` | Container (`id` = `table_id`, `hx-get` or `hx-post` = `url`); `data-dt-extra-inputs` with the ids of `extra_inputs`; `data-dt-locked` when locked; `data-dt-pinned` while the left columns are pinned; `data-dt-max-selected` with the limit; `data-dt-export-url` with `export_url`; `data-dt-pin-preference` with `pin_preference`; `data-dt-query-columns` with `query_columns`; `data-dt-parameters` with `parameter_names` (a JSON object of the query parameter names, by which `datatable.js` finds and sends them); `aria-busy` and `htmx-request` while reloading. |
| `[data-dt-part]` | A part of the fragment swapped after the table's own reloads (`state`, `rows`, `footer`, `matching`, `chips`, `limit`, `export-filtered`, and per column `sort-<n>`, `filtered-<n>`, `histogram-<n>`, `sorts-<n>`, `clear-<n>`). |
| `.dt-state`, `.dt-chips-slot`, `.dt-filter-state` | Holders of the hidden sort / order / abs / page inputs, of the chips, and of a column's filter mark (no box of their own). |
| `.dt-scroll` / `.dt-table` | Scroll box with a fixed header / the table (`table-layout: fixed`). |
| `.dt-head`, `.dt-column[data-dt-column]`, `.dt-label` | Header line and the column name button opening the menu. |
| `.dt-resizer[data-dt-resize]` | Handle on the right edge of a header resizing its column (`role="separator"`, named `Resize column <label>`, `aria-valuenow` the width in pixels); `data-dt-resizing` while dragged, also on the container. |
| `[data-dt-reset-widths]` | `Reset column widths` button of the `Columns` menu. |
| `.dt-measure` | Copy of a cell's contents measured to fit its column (removed at once). |
| `.dt-sort-mark`, `.dt-menu-mark`, `.dt-filter-mark[data-dt-filtered]` | ▲ / ▼, the menu's ⋯, and the funnel of a filtered column. |
| `.dt-type` | Column type under the name. |
| `.dt-histogram[data-dt-histogram]`, `.dt-bins`, `.dt-bin`, `.dt-bin-bar`, `.dt-bin-hit`, `.dt-ticks` | A column's histogram: the SVG (`role="img"`, named `Histogram of <label>, <min> to <max>`), a bin (`<g>` with its `<title>`), its bar and its full-height hover area, and the smallest and largest value. |
| `.dt-top-values[data-dt-top-values]`, `.dt-top-value`, `.dt-top-bar`, `.dt-top-label`, `.dt-top-others` | Most frequent values (a list named `Most frequent values of <label>`), a value with its bar, text, and `.dt-count`, and the `Others` line. |
| `.dt-out` | A bin outside the bounds in use, or a value not checked, shown faded. |
| `.dt-toolbar`, `.dt-toolbar-actions` | Line above the table (under the chips) holding the search box, and the group of the `Columns`, `Pin columns`, and `Export` buttons at its right end. |
| `.dt-search` | Search box of the whole table (`id` `<table_id>-search`). |
| `.dt-columns-button`, `.dt-menu[data-dt-columns-menu]`, `[data-dt-show-column]` | `Columns` button, its menu (`id` `<table_id>-columns-menu`, named `Columns`), and the checkbox of each column. |
| `.dt-pin-button[data-dt-pin-toggle]`, `.dt-switch` | `Pin columns` toggle (`aria-pressed`) and its switch. |
| `.dt-export-button`, `.dt-menu[data-dt-export-menu]`, `.dt-export-rows`, `.dt-export-label`, `[data-dt-export][data-dt-export-rows]`, `[data-dt-export-selected-count]`, `.dt-export-error[data-dt-export-error]` | `Export` button (`export_button`: the download icon and `Export`), its menu (`id` `<table_id>-export-menu`, named `Export`), a group of rows (named `Filtered rows` / `Selected rows`) with its label and count, a download button (`csv` or `parquet`, `filtered` or `selected`, named `Export <rows> as <format>`), the selected count, and the failure notice (`role="alert"`). |
| `.dt-chips`, `.dt-chip`, `.dt-chip-label`, `[data-dt-remove-filter]` | List of the filters in use (named `Filters in use`), a chip, its text, and its × button (a JSON array of the parameter names it clears). |
| `.dt-menu[popover][data-dt-menu]` | A menu: a column's (`id` `<table_id>-menu-<n>`, `role="dialog"`, named `<label> menu`, `data-dt-menu` = the column name), the `Columns` or `Export` menu, or a menu outside a table (empty `data-dt-menu`; see [Use](usage.md#use) 7); `data-dt-placed` once placed. |
| `.dt-menu-section`, `.dt-sorts`, `.dt-filter`, `.dt-choices`, `.dt-choice-list`, `.dt-choice`, `.dt-count` | Menu parts: sort buttons (`[data-dt-sort][data-dt-order]`, `aria-pressed`) and the `Abs` checkbox (`.dt-sort-absolute`, `[data-dt-sort-absolute]` = the column name), the filter, the value list (its fieldset and the `<div>` holding the values), a value, and counts. |
| `.dt-nulls`, `.dt-nulls-label`, `[data-dt-null-value]`, `.dt-segmented`, `[data-dt-null]` | The null filter: its label with the null count, the hidden query input holding the choice, and the segmented control (`role="group"`) of its buttons (`aria-pressed`; `data-dt-null` is the value: empty, `is_null`, or `is_not_null`). |
| `.dt-filter-actions`, `.dt-draft-status[data-dt-draft-status]`, `.dt-icon-button`, `.dt-apply[data-dt-apply]`, `.dt-cancel[data-dt-cancel]`, `.dt-clear-filter[data-dt-clear-filter]` | Under the filters of a column menu: the notice of unapplied changes and the `Apply filters`, `Cancel`, and `Clear the filters of this column` icon buttons. |
| `[data-dt-copy]` | "Copy column name" button. |
| `.dt-check`, `[data-dt-check-all]`, `[data-dt-row-check]` | Selection checkboxes. |
| `.dt-pinned` | Cells of the checkbox column and the first column; the checkbox column (`.dt-check`) is always pinned at the left, the first column while the container has `data-dt-pinned`. |
| `.dt-limit[data-dt-limit]` | Notice that the selection limit is reached (`hidden` below it). |
| `tr[data-dt-key]` | Row with its key (only when `key` is set). |
| `.dt-footer` | Footer under the table. |
| `.dt-shape[data-dt-shape]`, `[data-dt-column-count]` | "N rows, M columns", and M (the shown columns). |
| `.dt-selection-state`, `.dt-selected-count[data-dt-selected-count]`, `[data-dt-clear]` | Selection count and the Clear button (selectable tables). |
| `.dt-pager`, `[data-dt-page-range][data-dt-start]`, `[data-dt-page]`, `.dt-page-jump`, `.dt-page-input[data-dt-page-input][data-dt-page-current]` | "a–b of N" (`data-dt-start` = a), the first / previous / next / last page buttons (named `First page` and so on), and the page number input. |
| `.dt-page-size`, `[data-dt-page-size]` | `Rows per page` and its `select` (with `page_sizes`). |

## CSS variables

Set them on `.dt-root` itself to change the look: a rule such as
`.dt-root { --dt-header-bg: ... }`, or `#files { ... }` with the id of the
table's container. A variable set on an ancestor (such as `body`) does not
reach the table, since the defaults are declared on `.dt-root`. The defaults
follow `prefers-color-scheme`; `data-dt-theme="light"` or `"dark"` on the
container or an ancestor fixes the scheme.

A page that is light only stays readable when the system is dark: while the
dark scheme comes from `prefers-color-scheme` (no `data-dt-theme`), every body
cell has the `--dt-bg` background, and the texts around the table (the footer,
the limit notice, and `Loading…`) take the page's own text color instead of
`--dt-fg` and `--dt-muted`.

| Variable | Use |
| --- | --- |
| `--dt-fg`, `--dt-muted` | Text, and headers / the footer texts / locked rows / the limit notice. |
| `--dt-border` | Lines between rows and between columns, and box borders. |
| `--dt-bg` | Background of the pinned cells, which cover the cells scrolled under them, and of every body cell in the dark scheme taken from the system. |
| `--dt-header-bg`, `--dt-row-hover-bg`, `--dt-row-selected-bg` | Header, hovered row, and selected row backgrounds. |
| `--dt-accent`, `--dt-accent-soft` | Sort and filter marks, the chosen sort and null filter in a menu, the `Apply` icon, and the `Pin columns` switch while on; the background of the chosen null filter. |
| `--dt-danger` | The `Clear` icon of a column menu. |
| `--dt-radius` | Box corner radius. |
| `--dt-font`, `--dt-font-size` | Font family and table font size. |
| `--dt-cell-padding` | Cell padding. |
| `--dt-check-width` | Width of the checkbox column, where the pinned first column starts. |
| `--dt-col-width` | Width of every other column until it is resized (default `12rem`). |
| `--dt-col-min-width` | Narrowest width of a column (default `--dt-histogram-width` plus `1.5rem`, the left and right padding of the default `--dt-cell-padding`); never below the histogram and the cell's padding. |
| `--dt-max-height` | Height of the scroll box (about the header and 12 rows). |
| `--dt-filter-max-width` | Width limit of the filter inputs. |
| `--dt-mono-font` | Font of the column types. |
| `--dt-menu-bg`, `--dt-menu-shadow`, `--dt-menu-max-width` | Menu background, shadow, and width limit. |
| `--dt-search-width` | Narrowest width of the search box, which fills the width left, before the buttons move to the next line. |
| `--dt-chip-bg` | Background of the filter chips. |
| `--dt-histogram-width`, `--dt-histogram-height` | Width of a histogram or of the top values (fixed, whatever the column's width), and height of a histogram's bars. |
| `--dt-histogram-fg`, `--dt-histogram-out-opacity` | Color of the bars, and opacity of the faded ones. |

Buttons and inputs otherwise take the page's own styles.

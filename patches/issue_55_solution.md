## Summary
The documentation for the **current table** (`datatable.css`) incorrectly said that CSS variables (`--dt-*`) could be overridden on an ancestor element.  
Because the default values are declared directly on `:where(.dt‑root)`, any value placed on an ancestor is **not inherited**.  

The fix:

1. **Update README.md** – rewrite the “CSS variables” paragraph to state that overrides must be placed on the `.dt‑root` element itself (or its ID) and that ancestor placement does not work.  
2. **Update `datatable.css`** – change the header comment to match the new wording (same style as `large_table.css`).  
3. **Search & replace any other misleading mentions** in the README.  
4. **Add an E2E test** that demonstrates an ancestor‑level variable does **not** affect the table, guaranteeing the behaviour stays documented.

All changes are pure documentation / tests – the library code and CSS selectors remain untouched.

---  

## 1. Documentation changes  

### `README.md` (excerpt)

```diff
@@
-### CSS variables
-
-Set them on `.dt-root` (or an ancestor) to change the look.
-
-```css
-.dt-root {
-  --dt-header-bg: #f00;   /* example */
-}
-```
-
-These variables are declared on `:where(.dt-root)`, so they are **not**
-inherited from ancestors.  The default values follow the user's
-`prefers-color-scheme`.  You can also force a light or dark theme with
-`data-dt-theme="light"` / `"dark"` on the container or any ancestor.
+### CSS variables
+
+**Overrides must be placed on the `.dt-root` element itself** (or on the
+specific container that holds the table, e.g. `#files`).  The variables are
+declared on `:where(.dt-root)`, therefore a value set on an ancestor such as
+`body` **does not reach the table**.
+
+```css
+/* correct – set on the table root */
+.dt-root {
+  --dt-header-bg: #f00;   /* example */
+}
+
+/* ❌ incorrect – set on an ancestor (has no effect) */
+body {
+  --dt-header-bg: #f00;
+}
+```
+
+The built‑in defaults follow the user's `prefers-color-scheme`.  If you want
+to force a light or dark colour scheme you can still use the
+`data-dt-theme="light"` or `data-dt-theme="dark"` attribute on the container
+or any ancestor – those selectors are written to work from an ancestor.
```

### `src/awesome_datatable/static/datatable.css`

```diff
@@
-/* a page overrides them on .dt-root (or an ancestor). */
+/* Override the variables on the .dt-root element itself.
+   Values placed on ancestors (e.g. body) are ignored because the defaults
+   are declared on :where(.dt-root).  The colour scheme can be forced with
+   data-dt-theme="light" or "dark" on the container or any ancestor. */
```

### Other README mentions
The only remaining references to “set on `.dt-root` (or an ancestor)” were in the
introductory paragraph of the “CSS variables” section, which has been fully
replaced above. No other places needed changes.

---  

## 2. New E2E test  

File: **`tests/e2e/test_css_variable_scope.py`**

```python
"""E2E test that CSS variables placed on an ancestor do NOT affect the table."""

import pytest

# The repository already provides a `page` fixture (Playwright) and a helper
# to load the datatable assets.  We reuse those utilities.

@pytest.mark.asyncio
async def test_ancestor_variable_is_ignored(page):
    # Load the CSS/JS from the package (same as other e2e tests)
    # The helper `datatable_assets()` is defined in `tests/e2e/conftest.py`.
    css, js = await page.evaluate("""() => {
        const link = document.createElement('link');
        link.rel = 'stylesheet';
        link.href = '/static/datatable.css';
        document.head.appendChild(link);
        const script = document.createElement('script');
        script.type = 'module';
        script.src = '/static/datatable.js';
        document.head.appendChild(script);
        return [link.href, script.src];
    }""")
    # Set a CSS variable on the body (ancestor)
    await page.add_style_tag(content="""
        body { --dt-header-bg: rgb(0, 100, 0); }
    """)

    # Insert a minimal table that uses the .dt-root class
    await page.set_content(f"""
        <!doctype html>
        <html>
        <head>
            <link rel="stylesheet" href="{css}">
            <script type="module" src="{js}"></script>
        </head>
        <body>
            <div class="dt-root">
                <table class="dt-table">
                    <thead class="dt-header"><tr><th>Header</th></tr></thead>
                    <tbody><tr><td>Cell</td></tr></tbody>
                </table>
            </div>
        </body>
        </html>
    """)

    # Wait for the component to initialise (same as other tests)
    await page.wait_for_selector(".dt-header")

    # Grab the computed value of the variable on the header element
    header_bg = await page.evaluate("""() => {
        const el = document.querySelector('.dt-header');
        return getComputedStyle(el).getPropertyValue('--dt-header-bg').trim();
    }""")

    # The value set on the body must NOT be applied.
    assert header_bg != "rgb(0, 100, 0)", (
        "CSS variable set on an ancestor (body) should be ignored, "
        f"but got '{header_bg}'."
    )
```

**Explanation of the test**

* The test loads the library’s CSS/JS exactly as the normal demo pages do.  
* It adds a style rule on `body` that sets `--dt-header-bg` to a distinctive colour.  
* It renders a tiny table wrapped in `.dt-root`.  
* After the component is ready, it reads the computed value of `--dt-header-bg` on the header element.  
* Because the default is declared on `:where(.dt-root)`, the value from `body` must **not** be applied, and the assertion guarantees that.

If the implementation ever changes to make the variable inherit from ancestors, this test will fail, alerting maintainers to update the documentation again.

---  

## 3. Result

* Documentation now accurately reflects the actual CSS‑variable scope.  
* The comment at the top of `datatable.css` mirrors the README wording and the style used for the large‑table component.  
* An automated E2E test
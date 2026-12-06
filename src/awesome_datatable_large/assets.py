"""Where the large table's script and stylesheet are.

This module does not import polars: an application serves ``STATIC_DIR``
from a process that never loads polars.
"""

from __future__ import annotations

from pathlib import Path

# Directory of large_table.js, column_index.js, and large_table.css, which
# the application serves under a URL of its own (as
# awesome_datatable.STATIC_DIR).
STATIC_DIR = Path(__file__).parent / "static"

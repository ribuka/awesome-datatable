"""Tests that the large table package depends only on what it may use."""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

import awesome_datatable_large

PACKAGE_DIR = Path(awesome_datatable_large.__file__).parent
# Third-party packages the large table may import besides the standard library.
ALLOWED_PACKAGES = {"polars", "jinja2", "awesome_datatable"}
# Packages only the reading side (reader.py, or reader/) may import.
READER_PACKAGES = {"polars", "awesome_datatable"}


def _imported_modules(path: Path) -> list[tuple[str, int]]:
    """Return each absolute module a file imports and each relative level."""
    imports: list[tuple[str, int]] = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            imports.extend((alias.name, 0) for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imports.append((node.module or "", node.level))
    return imports


def _is_reader(path: Path) -> bool:
    """Return whether a file is the reading side: ``reader.py`` or under ``reader/``."""
    relative = path.relative_to(PACKAGE_DIR)
    return relative.parts[0] in {"reader.py", "reader"}


def _files() -> list[Path]:
    """Return every Python file of the package."""
    files = sorted(PACKAGE_DIR.rglob("*.py"))
    assert files
    return files


def test_large_imports_only_the_standard_library_polars_jinja2_and_the_table() -> None:
    """No module imports a package other than polars, jinja2, and awesome_datatable."""
    forbidden = [
        f"{path.relative_to(PACKAGE_DIR)}: {'.' * level}{module}"
        for path in _files()
        for module, level in _imported_modules(path)
        if (level > 1)
        or (
            level == 0
            and module.split(".")[0] not in sys.stdlib_module_names | ALLOWED_PACKAGES
        )
    ]

    assert forbidden == []


def test_only_the_reader_imports_polars_and_the_table() -> None:
    """Modules other than the reader import neither polars nor awesome_datatable."""
    files = [path for path in _files() if not _is_reader(path)]
    assert files

    forbidden = [
        f"{path.relative_to(PACKAGE_DIR)}: {module}"
        for path in files
        for module, level in _imported_modules(path)
        if level == 0 and module.split(".")[0] in READER_PACKAGES
    ]

    assert forbidden == []


def test_importing_the_package_loads_neither_polars_nor_the_table() -> None:
    """``import awesome_datatable_large`` (``STATIC_DIR`` included) leaves polars unloaded.

    The import runs in a new process; ``STATIC_DIR`` there holds the large
    table's script and stylesheet.
    """
    code = (
        "import sys\n"
        "import awesome_datatable_large\n"
        "static = awesome_datatable_large.STATIC_DIR\n"
        "print('polars' in sys.modules, 'awesome_datatable' in sys.modules)\n"
        "print((static / 'large_table.js').is_file(), (static / 'large_table.css').is_file())\n"
    )

    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )

    assert result.stdout.split() == ["False", "False", "True", "True"]

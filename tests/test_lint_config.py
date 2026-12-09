"""Tests that ruff enforces the rules of .agents/docs/common/python.md."""

from __future__ import annotations

import tomllib
from pathlib import Path

PYPROJECT = Path(__file__).parents[1] / "pyproject.toml"
# Rule groups ruff must check besides its defaults: isort, pyupgrade,
# bugbear, pydocstyle, annotations, the complexity limits, stale noqa marks,
# unused arguments, and the simplify, comprehension, return, and pie rules.
REQUIRED_RULES = {
    "I",
    "UP",
    "B",
    "D",
    "ANN",
    "C901",
    "PLR0912",
    "PLR0915",
    "RUF100",
    "ARG",
    "SIM",
    "C4",
    "RET",
    "PIE",
}


def _lint_settings() -> dict:
    """Return the ``[tool.ruff.lint]`` table of ``pyproject.toml``."""
    with PYPROJECT.open("rb") as file:
        return tomllib.load(file)["tool"]["ruff"]["lint"]


def test_ruff_selects_the_required_rules() -> None:
    """Ruff checks every rule group that python.md relies on."""
    settings = _lint_settings()
    selected = set(settings.get("select", [])) | set(settings.get("extend-select", []))
    assert selected >= REQUIRED_RULES


def test_ruff_checks_numpy_docstrings() -> None:
    """Docstrings are checked against the NumPy convention."""
    assert _lint_settings()["pydocstyle"]["convention"] == "numpy"


def test_ruff_holds_functions_to_the_complexity_limits() -> None:
    """Functions are held to a complexity of 10, 12 branches, and 50 statements."""
    settings = _lint_settings()
    assert settings["mccabe"]["max-complexity"] == 10
    assert settings["pylint"]["max-branches"] == 12
    assert settings["pylint"]["max-statements"] == 50


def test_tests_may_leave_fixture_arguments_unused() -> None:
    """Tests are exempt from ARG: pytest passes fixtures as arguments, used or not."""
    assert "ARG" in _lint_settings()["per-file-ignores"]["tests/**"]

"""Tests of the ``--shard I/N`` option, with which CI splits the browser tests into jobs."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
from shards import parse_shard, split_shard

ROOT = Path(__file__).parents[1]


def run_pytest(*args: str) -> subprocess.CompletedProcess[str]:
    """Run pytest from the repository root in a process of its own.

    Parameters
    ----------
    *args : str
        The arguments of pytest.

    Returns
    -------
    subprocess.CompletedProcess[str]
        The finished process, with its output as text.
    """
    command = [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", *args]
    return subprocess.run(command, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", check=False)


@pytest.mark.parametrize(
    ("value", "shard"), [("1/1", (1, 1)), ("1/2", (1, 2)), ("2/2", (2, 2)), ("10/12", (10, 12))]
)
def test_a_shard_value_gives_its_index_and_count(value: str, shard: tuple[int, int]) -> None:
    """``I/N`` is read as the pair of its integers, up to the last shard."""
    assert parse_shard(value) == shard


@pytest.mark.parametrize(
    "value",
    ["", "/", "2", "/2", "1/", "0/2", "3/2", "0/0", "a/2", "1/b", "-1/2", "1.0/2", "1/2/3", " 1/2", "1/2\n", "１/２"],
)
def test_a_wrong_shard_value_is_a_usage_error_that_names_it(value: str) -> None:
    """Anything but ``I/N`` with ``1 <= I <= N`` is refused, and the error shows the value."""
    with pytest.raises(pytest.UsageError) as error:
        parse_shard(value)

    assert repr(value) in str(error.value)


@pytest.mark.parametrize(
    ("items", "first", "second"),
    [("", "", ""), ("a", "a", ""), ("ab", "a", "b"), ("abcde", "ace", "bd")],
    ids=["none", "one", "even", "odd"],
)
def test_two_shards_take_the_items_in_turn(items: str, first: str, second: str) -> None:
    """The first shard takes every other item from the first one, and the second shard the rest."""
    assert split_shard(items, 1, 2) == (list(first), list(second))
    assert split_shard(items, 2, 2) == (list(second), list(first))


@pytest.mark.parametrize("count", [1, 2, 3, 7, 8])
def test_the_shards_together_hold_every_item_once(count: int) -> None:
    """The shards ``1/N`` to ``N/N`` neither share nor miss an item, with more shards than items too."""
    items = list(range(7))

    shards = [split_shard(items, index, count)[0] for index in range(1, count + 1)]

    assert sorted(item for shard in shards for item in shard) == items


def test_the_option_splits_the_tests_left_after_k() -> None:
    """The tests are numbered after ``-k``, and the ones of the other shard count as deselected."""
    result = run_pytest(
        "tests/test_shards.py", "-k", "gives_its_index_and_count", "--shard", "2/2", "--collect-only", "-q"
    )

    ids = [line.partition("[")[2] for line in result.stdout.splitlines() if "::" in line]
    assert ids == ["1/2-shard1]", "10/12-shard3]"], result.stdout + result.stderr


def test_a_wrong_option_stops_pytest_before_it_collects() -> None:
    """A wrong ``--shard`` ends pytest with its usage error, under xdist too, instead of leaving tests out."""
    result = run_pytest("--shard", "3/2", "-n", "2")

    assert result.returncode == pytest.ExitCode.USAGE_ERROR
    assert "'3/2'" in result.stderr

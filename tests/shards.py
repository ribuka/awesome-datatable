"""Splitting the selected tests into shards, for the ``--shard I/N`` option of ``tests/conftest.py``."""

from __future__ import annotations

import re
from collections.abc import Sequence

import pytest


def parse_shard(value: str) -> tuple[int, int]:
    """Return the shard that the value ``I/N`` of ``--shard`` names.

    Parameters
    ----------
    value : str
        The value of ``--shard``, such as ``"1/2"``.

    Returns
    -------
    tuple[int, int]
        The 1-based index of the shard and the number of shards.

    Raises
    ------
    pytest.UsageError
        If the value is not ``I/N`` with integers ``1 <= I <= N``.
    """
    match = re.fullmatch(r"([0-9]+)/([0-9]+)", value)
    if match is None or not 1 <= int(match[1]) <= int(match[2]):
        raise pytest.UsageError(f"--shard must be I/N with integers 1 <= I <= N: {value!r}")
    return int(match[1]), int(match[2])


def split_shard[T](items: Sequence[T], index: int, count: int) -> tuple[list[T], list[T]]:
    """Split items into the ones of a shard and the rest, dealing them out in turn.

    Numbered from 0, the items whose number leaves ``index - 1`` when divided by
    ``count`` are the shard's. Neighbors go to different shards, so a file of slow
    tests is shared out.

    Parameters
    ----------
    items : Sequence[T]
        The items to split.
    index : int
        The 1-based index of the shard.
    count : int
        The number of shards.

    Returns
    -------
    tuple[list[T], list[T]]
        The items of the shard and the other items, each in the given order.
    """
    kept: list[T] = []
    rest: list[T] = []
    for position, item in enumerate(items):
        (kept if position % count == index - 1 else rest).append(item)
    return kept, rest

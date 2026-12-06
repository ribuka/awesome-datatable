"""Summarize the reads of sorted and filtered views and choose the method and read-ahead.

Run ``uv run -m benchmarks.large_table.summarize_view_reads`` after
``uv run -m benchmarks.large_table.run_view_reads``. It prints the Markdown
table of ``docs/spec.md`` (one row per state, method, and read-ahead) and the
choice by the rules of the Issue (2-6):

1. Of the pairs of method and read-ahead whose p95 is at most 300 ms on both
   states (a) and (b), take the read-ahead that reads the most, and at it the
   method with the smallest p95 (the larger of the two states).
2. When no method meets it even at R0, take at R0 the method with the
   smallest p95 (the larger of the two states). Go on when it is at most
   1 second.
3. When that p95 is over 1 second, stop and ask.

The p95 of a pair is the median of its 3 runs. A run that stopped (its
first 10 reads all over 1 second, or 11 reads over 1 second, which puts the
p95 over 1 second), or that was not run because a smaller read-ahead of the
same state, method, and seed stopped, counts as over 1 second.
"""

import argparse
import json
import math
import statistics
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from benchmarks.large_table.read_view import METHODS, READ_AHEADS, STATES
from benchmarks.large_table.run_reads import RESULTS_DIR, SEEDS
from benchmarks.large_table.run_view_reads import result_paths

LIMIT_SECONDS = 0.3
"""p95 that a pair must not exceed (rule 1)."""

STOP_SECONDS = 1.0
"""p95 over which the choice stops (rule 3)."""


@dataclass(frozen=True)
class Row:
    """Summary of the 3 runs of one state, method, and read-ahead.

    Attributes
    ----------
    state : str
        ``"a"`` or ``"b"``.
    method : str
        ``"M1"``-``"M3"``.
    variant : str
        ``"R0"``-``"R3"``.
    p50 : list[float]
        p50 of each run; ``math.inf`` for a run over 1 second.
    p95 : list[float]
        p95 of each run; ``math.inf`` for a run over 1 second.
    max : list[float]
        Largest read time of each run that was read; empty when none was.
    peak_bytes : list[int]
        Peak memory of the process tree of each run that was read.
    over : int
        Runs that stopped or were not run.
    """

    state: str
    method: str
    variant: str
    p50: list[float]
    p95: list[float]
    max: list[float]
    peak_bytes: list[int]
    over: int

    @property
    def median_p95(self) -> float:
        """Return the median of the p95 of the 3 runs.

        Returns
        -------
        float
            ``math.inf`` when 2 or more runs are over 1 second.
        """
        return statistics.median(self.p95)


def load(results: Path) -> dict[tuple[str, str, str], Row]:
    """Read the result files of every state, method, and read-ahead.

    Parameters
    ----------
    results : Path
        Directory of the result files.

    Returns
    -------
    dict[tuple[str, str, str], Row]
        The summary keyed by ``(state, method, variant)``.
    """
    rows = {}
    for state in STATES:
        for method in METHODS:
            for variant in READ_AHEADS:
                p50, p95, maxima, peaks, over = [], [], [], [], 0
                for seed in SEEDS:
                    reads_path, memory_path = result_paths(results, state, method, variant, seed)
                    if not reads_path.exists():
                        p50.append(math.inf)
                        p95.append(math.inf)
                        over += 1
                        continue
                    reads = json.loads(reads_path.read_text())
                    maxima.append(reads["max"])
                    peaks.append(json.loads(memory_path.read_text())["peak_bytes"])
                    if reads["stopped"]:
                        p50.append(math.inf)
                        p95.append(math.inf)
                        over += 1
                    else:
                        p50.append(reads["p50"])
                        p95.append(reads["p95"])
                rows[state, method, variant] = Row(
                    state, method, variant, p50, p95, maxima, peaks, over
                )
    return rows


def judged_p95(rows: dict[tuple[str, str, str], Row], method: str, variant: str) -> float:
    """Return the p95 that the choice judges a pair by.

    Parameters
    ----------
    rows : dict[tuple[str, str, str], Row]
        The summary.
    method : str
        The method.
    variant : str
        The read-ahead.

    Returns
    -------
    float
        The larger of the medians of p95 on states (a) and (b).
    """
    return max(rows[state, method, variant].median_p95 for state in STATES)


def choose(rows: dict[tuple[str, str, str], Row]) -> tuple[str | None, str | None, str]:
    """Choose the method and the read-ahead by the rules of the Issue.

    Parameters
    ----------
    rows : dict[tuple[str, str, str], Row]
        The summary.

    Returns
    -------
    tuple[str | None, str | None, str]
        The method and the read-ahead (both ``None`` when the choice stops)
        and the rule applied.
    """
    meets = [
        (method, variant)
        for variant in READ_AHEADS
        for method in METHODS
        if judged_p95(rows, method, variant) <= LIMIT_SECONDS
    ]
    if meets:
        largest = max(READ_AHEADS.index(variant) for _, variant in meets)
        variant = READ_AHEADS[largest]
        method = min(
            (method for method, at in meets if at == variant),
            key=lambda method: judged_p95(rows, method, variant),
        )
        return method, variant, "rule 1: the largest read-ahead that meets 300 ms"
    method = min(METHODS, key=lambda method: judged_p95(rows, method, "R0"))
    if judged_p95(rows, method, "R0") <= STOP_SECONDS:
        return method, "R0", "rule 2: none meets 300 ms; the smallest p95 at R0"
    return None, None, "rule 3: the smallest p95 at R0 is over 1 s; stop and ask"


def _ms(seconds: float) -> str:
    """Format seconds as milliseconds.

    Parameters
    ----------
    seconds : float
        Seconds; ``math.inf`` for over 1 second.

    Returns
    -------
    str
        For example ``"12.3"``, or ``"> 1000"``.
    """
    return "> 1000" if math.isinf(seconds) else f"{seconds * 1000:.1f}"


def _spread(values: Sequence[float]) -> str:
    """Format the median and the range of values given in seconds, in ms.

    Parameters
    ----------
    values : Sequence[float]
        The values of the 3 runs.

    Returns
    -------
    str
        For example ``"12.3 (11.0〜14.2)"``.
    """
    return f"{_ms(statistics.median(values))} ({_ms(min(values))}〜{_ms(max(values))})"


def table(rows: dict[tuple[str, str, str], Row]) -> str:
    """Return the Markdown table of the results.

    Parameters
    ----------
    rows : dict[tuple[str, str, str], Row]
        The summary.

    Returns
    -------
    str
        One row per state, method, and read-ahead.
    """
    lines = [
        (
            "| 状態 | 方法 | 先読み | p50 ms | p95 ms 中央値（最小〜最大） | 最大 ms"
            " | ピークメモリ GiB | 1 秒超えの回 | 300ms 以下 |"
        ),
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for (state, method, variant), row in rows.items():
        meets = "満たす" if row.median_p95 <= LIMIT_SECONDS else "満たさない"
        largest = _ms(max(row.max)) if row.max else "-"
        peak = f"{max(row.peak_bytes) / 2**30:.2f}" if row.peak_bytes else "-"
        lines.append(
            f"| ({state}) | {method} | {variant} | {_ms(statistics.median(row.p50))}"
            f" | {_spread(row.p95)} | {largest} | {peak} | {row.over} | {meets} |"
        )
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    """Print the table and the chosen method and read-ahead.

    Parameters
    ----------
    argv : Sequence[str] | None
        Command-line arguments; ``None`` reads ``sys.argv``.

    Returns
    -------
    int
        Exit status: 0, or 2 when the choice stops.
    """
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--results", type=Path, default=RESULTS_DIR)
    args = parser.parse_args(argv)
    rows = load(args.results)
    print(table(rows))
    print()
    for variant in READ_AHEADS:
        for method in METHODS:
            print(f"{method} {variant}: judged p95 {_ms(judged_p95(rows, method, variant))} ms")
    method, variant, rule = choose(rows)
    print(f"chosen: {method} {variant} ({rule})")
    return 2 if method is None else 0


if __name__ == "__main__":
    sys.exit(main())

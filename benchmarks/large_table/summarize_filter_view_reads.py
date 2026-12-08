"""Summarize the reads of filtered views and choose ``FILTER_READ_AHEAD_MIN_FRACTION``.

Run ``uv run -m benchmarks.large_table.summarize_filter_view_reads`` after
``uv run -m benchmarks.large_table.run_filter_view_reads``. It prints the
Markdown table of ``docs/spec.md`` (one row per fraction and read-ahead) and
the threshold by the rule of the Issue (#61):

- A fraction meets the gate when the median of the p95 of its 3 R3 runs is
  at most 300 ms (gate ① of ``docs/spec.md``).
- The threshold is the smallest fraction that meets it and every larger
  fraction measured meets it too; 0 when every fraction meets it (a filter
  with no sort always reads ahead).
- When even the largest fraction (0.5) does not meet it, there is no
  threshold: the script stays as it is (no read-ahead while a filter is in
  use).

The R0 rows are only recorded. A run that stopped (its first 10 reads all
over 1 second, or 11 reads over 1 second, which puts the p95 over 1 second),
or that was not run because R0 of the same fraction and seed stopped, counts
as over 1 second. Any other missing result file stops the script with exit
status 1, naming the file.
"""

import argparse
import json
import math
import statistics
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from benchmarks.large_table.read_filter_view import FRACTIONS, READ_AHEADS
from benchmarks.large_table.run_filter_view_reads import result_paths
from benchmarks.large_table.run_reads import RESULTS_DIR, SEEDS
from benchmarks.large_table.summarize_view_reads import LIMIT_SECONDS, _ms, _spread


@dataclass(frozen=True)
class Row:
    """Summary of the 3 runs of one fraction and read-ahead.

    Attributes
    ----------
    fraction : str
        Upper bound of ``f00``.
    variant : str
        ``"R0"`` or ``"R3"``.
    view_rows : list[int]
        Rows of the state in each run that was read.
    total_rows : int | None
        Rows of the table; ``None`` when no run was read.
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

    fraction: str
    variant: str
    view_rows: list[int]
    total_rows: int | None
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

    @property
    def meets(self) -> bool:
        """Return whether the median p95 is at most 300 ms.

        Returns
        -------
        bool
            Whether the row meets gate ①.
        """
        return self.median_p95 <= LIMIT_SECONDS


def skipped(results: Path, fraction: str, variant: str, seed: int) -> bool:
    """Return whether ``run_filter_view_reads`` did not run a run on purpose.

    Parameters
    ----------
    results : Path
        Directory of the result files.
    fraction : str
        Upper bound of ``f00``.
    variant : str
        ``"R0"`` or ``"R3"``.
    seed : int
        Seed of the positions.

    Returns
    -------
    bool
        ``True`` only for R3 when the R0 run of the same fraction and seed
        exists and stopped (its p95 is over 1 second).
    """
    if variant == READ_AHEADS[0]:
        return False
    smaller, _ = result_paths(results, fraction, READ_AHEADS[0], seed)
    return smaller.exists() and bool(json.loads(smaller.read_text())["stopped"])


def load(results: Path) -> dict[tuple[str, str], Row]:
    """Read the result files of every fraction and read-ahead.

    Parameters
    ----------
    results : Path
        Directory of the result files.

    Returns
    -------
    dict[tuple[str, str], Row]
        The summary keyed by ``(fraction, variant)``.

    Raises
    ------
    FileNotFoundError
        If a result file is missing, unless it is R3 skipped because R0 of
        the same fraction and seed stopped (``skipped``).
    """
    rows = {}
    for fraction in FRACTIONS:
        for variant in READ_AHEADS:
            view_rows, p50, p95, maxima, peaks, over = [], [], [], [], [], 0
            total_rows = None
            for seed in SEEDS:
                reads_path, memory_path = result_paths(results, fraction, variant, seed)
                if not reads_path.exists():
                    if not skipped(results, fraction, variant, seed):
                        raise FileNotFoundError(f"no result of a run that was not skipped: {reads_path}")
                    p50.append(math.inf)
                    p95.append(math.inf)
                    over += 1
                    continue
                reads = json.loads(reads_path.read_text())
                view_rows.append(reads["view_rows"])
                total_rows = reads["total_rows"]
                maxima.append(reads["max"])
                peaks.append(json.loads(memory_path.read_text())["peak_bytes"])
                if reads["stopped"]:
                    p50.append(math.inf)
                    p95.append(math.inf)
                    over += 1
                else:
                    p50.append(reads["p50"])
                    p95.append(reads["p95"])
            rows[fraction, variant] = Row(
                fraction, variant, view_rows, total_rows, p50, p95, maxima, peaks, over
            )
    return rows


def threshold(rows: dict[tuple[str, str], Row]) -> float | None:
    """Return ``FILTER_READ_AHEAD_MIN_FRACTION`` by the rule of the Issue.

    Parameters
    ----------
    rows : dict[tuple[str, str], Row]
        The summary.

    Returns
    -------
    float | None
        The smallest fraction whose R3 meets 300 ms with every larger
        fraction meeting it too; 0.0 when every fraction meets it; ``None``
        when even the largest fraction does not.
    """
    found = None
    for fraction in sorted(FRACTIONS, key=float, reverse=True):
        if not rows[fraction, "R3"].meets:
            return found
        found = float(fraction)
    return 0.0


def table(rows: dict[tuple[str, str], Row]) -> str:
    """Return the Markdown table of the results.

    Parameters
    ----------
    rows : dict[tuple[str, str], Row]
        The summary.

    Returns
    -------
    str
        One row per fraction and read-ahead.
    """
    lines = [
        (
            "| `f00` の上限 | 状態の行数（割合） | 先読み | p50 ms | p95 ms 中央値（最小〜最大）"
            " | 最大 ms | ピークメモリ GiB | 1 秒超えの回 | 300ms 以下 |"
        ),
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for (fraction, variant), row in rows.items():
        if row.view_rows and row.total_rows:
            count = row.view_rows[0]
            share = f"{count:,}（{count / row.total_rows:.4%}）"
        else:
            share = "-"
        meets = "満たす" if row.meets else "満たさない"
        largest = _ms(max(row.max)) if row.max else "-"
        peak = f"{max(row.peak_bytes) / 2**30:.2f}" if row.peak_bytes else "-"
        lines.append(
            f"| {fraction} | {share} | {variant} | {_ms(statistics.median(row.p50))}"
            f" | {_spread(row.p95)} | {largest} | {peak} | {row.over} | {meets} |"
        )
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    """Print the table and the threshold.

    Parameters
    ----------
    argv : Sequence[str] | None
        Command-line arguments; ``None`` reads ``sys.argv``.

    Returns
    -------
    int
        Exit status: 0, or 1 when a result file is missing (``load``).
    """
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--results", type=Path, default=RESULTS_DIR)
    args = parser.parse_args(argv)
    try:
        rows = load(args.results)
    except FileNotFoundError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    print(table(rows))
    print()
    for fraction in FRACTIONS:
        print(f"f00 <= {fraction} R3: judged p95 {_ms(rows[fraction, 'R3'].median_p95)} ms")
    found = threshold(rows)
    if found is None:
        print("FILTER_READ_AHEAD_MIN_FRACTION: none (R3 does not meet 300 ms even at 0.5)")
    else:
        print(f"FILTER_READ_AHEAD_MIN_FRACTION: {found:g}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

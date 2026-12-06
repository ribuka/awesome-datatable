"""Summarize the read measurements and choose the variant by gate 1.

Run ``uv run -m benchmarks.large_table.summarize`` after
``uv run -m benchmarks.large_table.run_reads``. It prints the Markdown table
of ``docs/spec.md`` (one row per data and variant) and the variant chosen by
the rules of the reading part of gate 1:

1. When R0 meets p95 <= 300 ms on both data, the API reads ranges, and the
   read-ahead is the largest of R0-R3 that meets it on both data.
2. Otherwise, among R0-R3 and B that meet it, the smallest p95 (the larger of
   the two data); when none meets it, the smallest p95 of all.
3. When every variant has a p95 over 1 second on either data, stop and ask.

Times use the median of the 3 runs and memory the largest of the 3 runs.
"""

import argparse
import json
import statistics
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from benchmarks.large_table.read_ranges import VARIANTS
from benchmarks.large_table.run_reads import DATA, RESULTS_DIR, SEEDS, result_paths

LIMIT_SECONDS = 0.3
"""p95 that a variant must not exceed (gate 1)."""

STOP_SECONDS = 1.0
"""p95 over which gate 1 stops when every variant exceeds it."""


@dataclass(frozen=True)
class Row:
    """Summary of the 3 runs of one data and variant.

    Attributes
    ----------
    data : str
        ``"tall"`` or ``"wide"``.
    variant : str
        ``"R0"``-``"R3"`` or ``"B"``.
    open_seconds : list[float]
        Opening time of each run.
    p50 : list[float]
        p50 of each run.
    p95 : list[float]
        p95 of each run.
    max : list[float]
        Largest read time of each run.
    peak_bytes : list[int]
        Peak memory of the process tree of each run.
    max_rss_sum_bytes : list[int]
        Largest sum of the rss of the process tree of each run.
    """

    data: str
    variant: str
    open_seconds: list[float]
    p50: list[float]
    p95: list[float]
    max: list[float]
    peak_bytes: list[int]
    max_rss_sum_bytes: list[int]


def load(results: Path) -> dict[tuple[str, str], Row]:
    """Read the 30 pairs of result files.

    Parameters
    ----------
    results : Path
        Directory of the result files.

    Returns
    -------
    dict[tuple[str, str], Row]
        The summary keyed by ``(data, variant)``.

    Raises
    ------
    ValueError
        When the runs of one seed did not read the same positions.
    """
    rows = {}
    for data in DATA:
        positions = {}
        for variant in VARIANTS:
            runs = []
            for seed in SEEDS:
                reads_path, memory_path = result_paths(results, data, variant, seed)
                reads = json.loads(reads_path.read_text())
                memory = json.loads(memory_path.read_text())
                where = [(read["row"], read["column"]) for read in reads["reads"]]
                if positions.setdefault(seed, where) != where:
                    raise ValueError(f"{data} {variant} seed {seed} read other positions")
                runs.append((reads, memory))
            rows[data, variant] = Row(
                data=data,
                variant=variant,
                open_seconds=[reads["open_seconds"] for reads, _ in runs],
                p50=[reads["p50"] for reads, _ in runs],
                p95=[reads["p95"] for reads, _ in runs],
                max=[reads["max"] for reads, _ in runs],
                peak_bytes=[memory["peak_bytes"] for _, memory in runs],
                max_rss_sum_bytes=[memory["max_rss_sum_bytes"] for _, memory in runs],
            )
    return rows


def judged_p95(rows: dict[tuple[str, str], Row], variant: str) -> float:
    """Return the p95 that gate 1 judges a variant by.

    Parameters
    ----------
    rows : dict[tuple[str, str], Row]
        The summary.
    variant : str
        The variant.

    Returns
    -------
    float
        The larger of the medians of p95 on the tall and the wide data.
    """
    return max(statistics.median(rows[data, variant].p95) for data in DATA)


def choose(rows: dict[tuple[str, str], Row]) -> tuple[str | None, str]:
    """Choose the variant by the rules of gate 1.

    Parameters
    ----------
    rows : dict[tuple[str, str], Row]
        The summary.

    Returns
    -------
    tuple[str | None, str]
        The chosen variant (``None`` when gate 1 stops) and the rule applied.
    """
    p95 = {variant: judged_p95(rows, variant) for variant in VARIANTS}
    if all(value > STOP_SECONDS for value in p95.values()):
        return None, "rule 3: every variant has a p95 over 1 s; stop and ask"
    meets = [variant for variant in VARIANTS if p95[variant] <= LIMIT_SECONDS]
    if "R0" in meets:
        largest = [variant for variant in ("R0", "R1", "R2", "R3") if variant in meets][-1]
        return largest, "rule 1: R0 meets the limit; the largest read-ahead that meets it"
    if meets:
        return min(meets, key=p95.__getitem__), "rule 2: the smallest p95 of those that meet it"
    return min(p95, key=p95.__getitem__), "rule 2: none meets it; the smallest p95"


def _ms(seconds: float) -> str:
    """Format seconds as milliseconds.

    Parameters
    ----------
    seconds : float
        Seconds.

    Returns
    -------
    str
        For example ``"12.3"``.
    """
    return f"{seconds * 1000:.1f}"


def _spread(values: Sequence[float]) -> str:
    """Format the median and the range of values given in seconds, in ms.

    Parameters
    ----------
    values : Sequence[float]
        The values of the 3 runs.

    Returns
    -------
    str
        For example ``"12.3 (11.0-14.2)"``.
    """
    return f"{_ms(statistics.median(values))} ({_ms(min(values))}〜{_ms(max(values))})"


def table(rows: dict[tuple[str, str], Row]) -> str:
    """Return the Markdown table of the results.

    Parameters
    ----------
    rows : dict[tuple[str, str], Row]
        The summary.

    Returns
    -------
    str
        One row per data and variant.
    """
    lines = [
        (
            "| データ | 案 | 開く時間 ms 中央値（最小〜最大） | p50 ms | p95 ms 中央値（最小〜最大）"
            " | 最大 ms | ピークメモリ GiB | 300ms 以下 |"
        ),
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    names = {"tall": "縦長", "wide": "横長"}
    for (data, variant), row in rows.items():
        meets = "満たす" if statistics.median(row.p95) <= LIMIT_SECONDS else "満たさない"
        lines.append(
            f"| {names[data]} | {variant} | {_spread(row.open_seconds)}"
            f" | {_ms(statistics.median(row.p50))} | {_spread(row.p95)}"
            f" | {_ms(max(row.max))} | {max(row.peak_bytes) / 2**30:.2f} | {meets} |"
        )
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    """Print the table and the chosen variant.

    Parameters
    ----------
    argv : Sequence[str] | None
        Command-line arguments; ``None`` reads ``sys.argv``.

    Returns
    -------
    int
        Exit status: 0, or 2 when gate 1 stops.
    """
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--results", type=Path, default=RESULTS_DIR)
    args = parser.parse_args(argv)
    rows = load(args.results)
    print(table(rows))
    print()
    for variant in VARIANTS:
        print(f"{variant}: judged p95 {_ms(judged_p95(rows, variant))} ms")
    rss = {key: max(row.max_rss_sum_bytes) / 2**30 for key, row in rows.items()}
    print("max rss sum GiB:", {f"{d} {v}": round(value, 2) for (d, v), value in rss.items()})
    chosen, rule = choose(rows)
    print(f"chosen: {chosen} ({rule})")
    return 2 if chosen is None else 0


if __name__ == "__main__":
    sys.exit(main())

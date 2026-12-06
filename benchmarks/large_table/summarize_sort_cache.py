"""Summarize the sort-cache measurements and make the final judgment of gate 1.

Run ``uv run -m benchmarks.large_table.summarize_sort_cache`` after
``uv run -m benchmarks.large_table.run_sort_cache`` (and with the results of
``run_reads`` in the same directory). It prints the Markdown table of
``docs/spec.md`` (one row per column and form) and the pair chosen by the
final rules of gate 1. The p95 is that of the read variant chosen by
``summarize`` (the larger of the tall and the wide data), the same for every
form. The 3 limits are p95 <= 300 ms, a median build time of ``f00`` <= 60 s,
and a largest peak memory of ``f00`` <= 4 GiB.

1. When the read variant reads ranges (R0-R3) with p95 <= 300 ms and form A
   meets 60 s and 4 GiB, the recommended pair: that variant and A.
2. Otherwise, the pair of the read variant and the form that exceeds the
   fewest limits; ties go to the shorter median build time, then the smaller
   peak memory.
3. When every pair has a p95 over 1 s, a peak of ``f00`` over 8 GiB, or a
   build of ``f00`` over 180 s, stop and ask.

Times use the median of the 3 runs and memory the largest of the 3 runs.
"""

import argparse
import json
import statistics
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from benchmarks.large_table import summarize
from benchmarks.large_table.run_reads import RESULTS_DIR
from benchmarks.large_table.run_sort_cache import result_paths
from benchmarks.large_table.sort_cache import COLUMNS, FORMS, RUNS

JUDGED_COLUMN = "f00"
"""Column that gate 1 judges by (float64); ``s00`` is only recorded."""

LIMIT_BUILD_SECONDS = 60.0
"""Median build time that the cache must not exceed (gate 1)."""

LIMIT_PEAK_BYTES = 4 * 2**30
"""Peak memory that the cache must not exceed (gate 1)."""

STOP_BUILD_SECONDS = 180.0
"""Build time over which a pair hits the stop condition of gate 1."""

STOP_PEAK_BYTES = 8 * 2**30
"""Peak memory over which a pair hits the stop condition of gate 1."""


@dataclass(frozen=True)
class Row:
    """Summary of the 3 runs of one column and form.

    Attributes
    ----------
    column : str
        The sorted column.
    form : str
        ``"A"``, ``"B"``, or ``"C"``.
    build_seconds : list[float]
        Build time of each run.
    command_seconds : list[float]
        Time of the whole command seen by ``process_tree``, of each run.
    peak_bytes : list[int]
        Peak memory of the process tree of each run.
    max_rss_sum_bytes : list[int]
        Largest sum of the rss of the process tree of each run.
    cache_bytes : list[int]
        Size of the cache file of each run.
    rows : list[int]
        Rows of the cache of each run.
    row_types : list[str]
        Type of the row numbers of each run.
    order_ok : bool
        Whether the order check of run 1 passed.
    """

    column: str
    form: str
    build_seconds: list[float]
    command_seconds: list[float]
    peak_bytes: list[int]
    max_rss_sum_bytes: list[int]
    cache_bytes: list[int]
    rows: list[int]
    row_types: list[str]
    order_ok: bool


def load(results: Path) -> dict[tuple[str, str], Row]:
    """Read the 18 pairs of result files.

    Parameters
    ----------
    results : Path
        Directory of the result files.

    Returns
    -------
    dict[tuple[str, str], Row]
        The summary keyed by ``(column, form)``.
    """
    rows = {}
    for column in COLUMNS:
        for form in FORMS:
            runs = []
            for run in RUNS:
                build_path, memory_path = result_paths(results, column, form, run)
                runs.append(
                    (json.loads(build_path.read_text()), json.loads(memory_path.read_text()))
                )
            first = runs[0][0]["order"]
            rows[column, form] = Row(
                column=column,
                form=form,
                build_seconds=[build["build_seconds"] for build, _ in runs],
                command_seconds=[memory["seconds"] for _, memory in runs],
                peak_bytes=[memory["peak_bytes"] for _, memory in runs],
                max_rss_sum_bytes=[memory["max_rss_sum_bytes"] for _, memory in runs],
                cache_bytes=[build["cache_bytes"] for build, _ in runs],
                rows=[build["rows"] for build, _ in runs],
                row_types=[build["row_type"] for build, _ in runs],
                order_ok=bool(first and first["ok"]),
            )
    return rows


def exceeded(row: Row, p95: float) -> int:
    """Count the limits of gate 1 that a pair exceeds.

    Parameters
    ----------
    row : Row
        The summary of the form on the judged column.
    p95 : float
        The p95 of the read variant, in seconds.

    Returns
    -------
    int
        0-3: p95 over 300 ms, median build over 60 s, largest peak over 4 GiB.
    """
    return (
        int(p95 > summarize.LIMIT_SECONDS)
        + int(statistics.median(row.build_seconds) > LIMIT_BUILD_SECONDS)
        + int(max(row.peak_bytes) > LIMIT_PEAK_BYTES)
    )


def stops(row: Row, p95: float) -> bool:
    """Tell whether a pair hits the stop condition of gate 1.

    Parameters
    ----------
    row : Row
        The summary of the form on the judged column.
    p95 : float
        The p95 of the read variant, in seconds.

    Returns
    -------
    bool
        ``True`` when p95 is over 1 s, the largest peak over 8 GiB, or the
        median build over 180 s.
    """
    return (
        p95 > summarize.STOP_SECONDS
        or max(row.peak_bytes) > STOP_PEAK_BYTES
        or statistics.median(row.build_seconds) > STOP_BUILD_SECONDS
    )


def choose(
    rows: dict[tuple[str, str], Row], variant: str, p95: float
) -> tuple[str | None, str]:
    """Choose the form of the cache by the final rules of gate 1.

    Parameters
    ----------
    rows : dict[tuple[str, str], Row]
        The summary.
    variant : str
        The read variant chosen by the reading part of gate 1.
    p95 : float
        Its p95, in seconds.

    Returns
    -------
    tuple[str | None, str]
        The chosen form (``None`` when gate 1 stops) and the rule applied.
    """
    judged = {form: rows[JUDGED_COLUMN, form] for form in FORMS}
    if all(stops(row, p95) for row in judged.values()):
        return None, "rule 3: every pair hits the stop condition; stop and ask"
    if variant.startswith("R") and exceeded(judged["A"], p95) == 0:
        return "A", "rule 1: the read variant reads ranges and every limit is met with A"
    form = min(
        FORMS,
        key=lambda name: (
            exceeded(judged[name], p95),
            statistics.median(judged[name].build_seconds),
            max(judged[name].peak_bytes),
        ),
    )
    return form, "rule 2: the fewest limits exceeded, then the build time, then the memory"


def _seconds(values: Sequence[float]) -> str:
    """Format the median and the range of values in seconds.

    Parameters
    ----------
    values : Sequence[float]
        The values of the 3 runs.

    Returns
    -------
    str
        For example ``"12.3（11.0〜14.2）"``.
    """
    return f"{statistics.median(values):.1f}（{min(values):.1f}〜{max(values):.1f}）"


def _gib(values: Sequence[int]) -> str:
    """Format the largest and the range of byte counts in GiB.

    Parameters
    ----------
    values : Sequence[int]
        The values of the 3 runs.

    Returns
    -------
    str
        For example ``"2.31（2.25〜2.31）"``.
    """
    return f"{max(values) / 2**30:.2f}（{min(values) / 2**30:.2f}〜{max(values) / 2**30:.2f}）"


def _size(values: Sequence[int]) -> str:
    """Format the size of the cache file.

    Parameters
    ----------
    values : Sequence[int]
        The sizes of the 3 runs.

    Returns
    -------
    str
        Bytes and MiB of the largest, with the range when the runs differ.
    """
    largest = f"{max(values):,} バイト（{max(values) / 2**20:.0f}MiB）"
    if len(set(values)) == 1:
        return largest
    return f"{largest}（最小 {min(values):,}）"


def table(rows: dict[tuple[str, str], Row]) -> str:
    """Return the Markdown table of the results.

    Parameters
    ----------
    rows : dict[tuple[str, str], Row]
        The summary.

    Returns
    -------
    str
        One row per column and form.
    """
    lines = [
        (
            "| 列 | 案 | 作成の時間 秒 中央値（最小〜最大） | コマンド全体の時間 秒 中央値"
            " | ピークメモリ GiB 最大（最小〜最大） | キャッシュのファイルの大きさ"
            " | 60 秒・4GiB |"
        ),
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for (column, form), row in rows.items():
        if column == JUDGED_COLUMN:
            build = statistics.median(row.build_seconds) <= LIMIT_BUILD_SECONDS
            peak = max(row.peak_bytes) <= LIMIT_PEAK_BYTES
            meets = "満たす" if build and peak else "満たさない"
        else:
            meets = "記録だけ"
        lines.append(
            f"| `{column}` | {form} | {_seconds(row.build_seconds)}"
            f" | {statistics.median(row.command_seconds):.1f} | {_gib(row.peak_bytes)}"
            f" | {_size(row.cache_bytes)} | {meets} |"
        )
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    """Print the table, the checks of the caches, and the chosen pair.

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
    for (column, form), row in rows.items():
        print(
            f"{column} {form}: rows {sorted(set(row.rows))}, types {sorted(set(row.row_types))}, "
            f"order of run 1 {'ok' if row.order_ok else 'FAILED'}, "
            f"max rss sum {max(row.max_rss_sum_bytes) / 2**30:.2f} GiB"
        )
    reads = summarize.load(args.results)
    variant, read_rule = summarize.choose(reads)
    if variant is None:
        print(f"read variant: none ({read_rule})")
        return 2
    p95 = summarize.judged_p95(reads, variant)
    print(f"read variant: {variant}, p95 {p95 * 1000:.1f} ms ({read_rule})")
    for form in FORMS:
        row = rows[JUDGED_COLUMN, form]
        print(
            f"pair {variant} + {form}: exceeds {exceeded(row, p95)} limits, "
            f"stops {stops(row, p95)}"
        )
    form, rule = choose(rows, variant, p95)
    print(f"chosen: {variant} + {form} ({rule})")
    return 2 if form is None else 0


if __name__ == "__main__":
    sys.exit(main())

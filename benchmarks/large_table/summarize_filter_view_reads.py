"""Summarize the reads of filtered views, and check them against Issues #61 and #75.

Run ``uv run -m benchmarks.large_table.summarize_filter_view_reads`` after
``uv run -m benchmarks.large_table.run_filter_view_reads``. It prints one
Markdown table of ``docs/spec.md`` per mode (one row per fraction and
read-ahead) and one table of the load of the machine before and during the
runs of each mode, then:

- ``FILTER_READ_AHEAD_MIN_FRACTION`` by the rule of Issue #61, from the
  ``table`` runs (the reads with no copy) and, for reference, from the
  ``copy`` runs: the smallest fraction whose R3 meets 300 ms (the median of
  the p95 of its 3 runs, gate ① of ``docs/spec.md``) with every larger
  fraction meeting it too; 0 when every fraction meets it; none when even
  0.5 does not.
- The checks of Issue #75, each ``pass`` or ``fail``:

  - ``sparse``: for each fraction under 1% (``SPARSE_FRACTIONS``), the
    median p95 of R0 read from the copy (``copy``) is at most 300 ms.
  - ``not slower``: for each fraction of 1% or more and each read-ahead, the
    median p95 read from the copy is at most ``NOT_SLOWER`` times that read
    from the table (``table``), and at most 300 ms.

The ``building`` runs (the p95 of the reads that started while the copy was
made, and when the copy was made) and the ``result`` prototype (the seconds
and the bytes of the file of the whole result) are only recorded.

A run that stopped (its first 10 reads all over 1 second, or 11 reads over 1
second, which puts the p95 over 1 second), or that was not run because R0 of
the same mode, fraction, and seed stopped, counts as over 1 second. Any
other missing result file stops the script with exit status 1, naming the
file. The exit status is 2 when a check of Issue #75 fails, else 0.
"""

import argparse
import json
import math
import statistics
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from benchmarks.large_table.read_filter_view import FRACTIONS, MODES, READ_AHEADS
from benchmarks.large_table.run_filter_view_reads import (
    RUNS,
    SPARSE_FRACTIONS,
    result_paths,
)
from benchmarks.large_table.run_reads import RESULTS_DIR, SEEDS
from benchmarks.large_table.summarize_view_reads import LIMIT_SECONDS, _ms, _spread

NOT_SLOWER = 1.1
"""Ratio of the median p95 read from the copy to that read from the table
that a filter of 1% or more must not exceed (Issue #75: "悪くならない", with
room for the spread between runs)."""


@dataclass(frozen=True)
class Row:
    """Summary of the 3 runs of one mode, fraction, and read-ahead.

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
    build_seconds : list[float]
        Seconds of the first read (or of making the result) of each run.
    disk_bytes : list[int]
        Bytes of the cache directory of each run, without the copy.
    building_reads : list[int]
        Reads that started while the copy was made (``building``).
    building_p95 : list[float]
        Their p95 in each run (``building``; ``math.inf`` when none).
    copy_seconds : list[float]
        Seconds from making the reader until the copy existed
        (``building``).
    loads : list[dict | None]
        Load of the machine of each run that was read (``machine_load``;
        ``None`` when the run has none).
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
    build_seconds: list[float]
    disk_bytes: list[int]
    building_reads: list[int]
    building_p95: list[float]
    copy_seconds: list[float]
    loads: list[dict | None]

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


def skipped(results: Path, mode: str, fraction: str, variant: str, seed: int) -> bool:
    """Return whether ``run_filter_view_reads`` did not run a run on purpose.

    Parameters
    ----------
    results : Path
        Directory of the result files.
    mode : str
        One of ``MODES``.
    fraction : str
        Upper bound of ``f00``.
    variant : str
        ``"R0"`` or ``"R3"``.
    seed : int
        Seed of the positions.

    Returns
    -------
    bool
        ``True`` only for R3 when the R0 run of the same mode, fraction, and
        seed exists and stopped (its p95 is over 1 second).
    """
    if variant == READ_AHEADS[0]:
        return False
    smaller, _ = result_paths(results, mode, fraction, READ_AHEADS[0], seed)
    return smaller.exists() and bool(json.loads(smaller.read_text())["stopped"])


def load_row(results: Path, mode: str, fraction: str, variant: str) -> Row:
    """Read the result files of the 3 runs of one mode, fraction, and read-ahead.

    Parameters
    ----------
    results : Path
        Directory of the result files.
    mode : str
        One of ``MODES``.
    fraction : str
        Upper bound of ``f00``.
    variant : str
        ``"R0"`` or ``"R3"``.

    Returns
    -------
    Row
        The summary of the runs.

    Raises
    ------
    FileNotFoundError
        If a result file is missing, unless it is R3 skipped because R0 of
        the same mode, fraction, and seed stopped (``skipped``).
    """
    values: dict[str, list] = {
        name: []
        for name in (
            "view_rows", "p50", "p95", "max", "peak_bytes", "build_seconds",
            "disk_bytes", "building_reads", "building_p95", "copy_seconds", "loads",
        )
    }
    over = 0
    total_rows = None
    for seed in SEEDS:
        reads_path, memory_path = result_paths(results, mode, fraction, variant, seed)
        if not reads_path.exists():
            if not skipped(results, mode, fraction, variant, seed):
                raise FileNotFoundError(f"no result of a run that was not skipped: {reads_path}")
            values["p50"].append(math.inf)
            values["p95"].append(math.inf)
            over += 1
            continue
        reads = json.loads(reads_path.read_text())
        total_rows = reads["total_rows"]
        for name in ("view_rows", "max", "build_seconds", "disk_bytes"):
            values[name].append(reads[name])
        memory = json.loads(memory_path.read_text())
        values["peak_bytes"].append(memory["peak_bytes"])
        values["loads"].append(memory.get("load"))
        if "building_reads" in reads:
            values["building_reads"].append(reads["building_reads"])
            found = reads["building_p95"]
            values["building_p95"].append(math.inf if found is None else found)
            values["copy_seconds"].append(reads["copy_seconds"])
        over += bool(reads["stopped"])
        values["p50"].append(math.inf if reads["stopped"] else reads["p50"])
        values["p95"].append(math.inf if reads["stopped"] else reads["p95"])
    return Row(fraction, variant, total_rows=total_rows, over=over, **values)


def load(results: Path, mode: str) -> dict[tuple[str, str], Row]:
    """Read the result files of every fraction and read-ahead of a mode.

    Parameters
    ----------
    results : Path
        Directory of the result files.
    mode : str
        One of ``MODES``.

    Returns
    -------
    dict[tuple[str, str], Row]
        The summary keyed by ``(fraction, variant)``, for the fractions and
        read-aheads the mode runs (``RUNS``).
    """
    fractions, variants = RUNS[mode]
    return {
        (fraction, variant): load_row(results, mode, fraction, variant)
        for fraction in fractions
        for variant in variants
    }


def threshold(rows: dict[tuple[str, str], Row]) -> float | None:
    """Return ``FILTER_READ_AHEAD_MIN_FRACTION`` by the rule of Issue #61.

    Parameters
    ----------
    rows : dict[tuple[str, str], Row]
        The summary of a mode that runs every fraction with R3.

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


def checks(
    table_rows: dict[tuple[str, str], Row], copy_rows: dict[tuple[str, str], Row]
) -> list[tuple[str, bool]]:
    """Return the checks of Issue #75.

    Parameters
    ----------
    table_rows : dict[tuple[str, str], Row]
        The summary of ``table``.
    copy_rows : dict[tuple[str, str], Row]
        The summary of ``copy``.

    Returns
    -------
    list[tuple[str, bool]]
        Each check's line and whether it passes.
    """
    found = []
    for fraction in SPARSE_FRACTIONS:
        row = copy_rows[fraction, "R0"]
        line = (
            f"sparse: f00 <= {fraction} R0 from the copy: p95 {_ms(row.median_p95)} ms"
            f" <= {_ms(LIMIT_SECONDS)} ms"
        )
        found.append((line, row.meets))
    for fraction in FRACTIONS:
        if fraction in SPARSE_FRACTIONS:
            continue
        for variant in READ_AHEADS:
            copy, table = copy_rows[fraction, variant], table_rows[fraction, variant]
            limit = min(table.median_p95 * NOT_SLOWER, LIMIT_SECONDS)
            line = (
                f"not slower: f00 <= {fraction} {variant}: p95 {_ms(copy.median_p95)} ms"
                f" from the copy, {_ms(table.median_p95)} ms from the table"
                f" (limit {_ms(limit)} ms)"
            )
            found.append((line, copy.median_p95 <= limit))
    return found


def table(mode: str, rows: dict[tuple[str, str], Row]) -> str:
    """Return the Markdown table of the results of a mode.

    Parameters
    ----------
    mode : str
        One of ``MODES``.
    rows : dict[tuple[str, str], Row]
        The summary of the mode.

    Returns
    -------
    str
        One row per fraction and read-ahead; ``building`` adds the reads
        that started while the copy was made, their p95, and when the copy
        was made; ``result`` adds the seconds and the bytes of the result.
    """
    head = (
        "| `f00` の上限 | 状態の行数（割合） | 先読み | p50 ms | p95 ms 中央値（最小〜最大）"
        " | 最大 ms | ピークメモリ GiB | 1 秒超えの回 | 300ms 以下 |"
    )
    if mode == "building":
        head += " 作っている間に始まった回 | その p95 ms 中央値（最小〜最大） | 写しができた秒 |"
    if mode == "result":
        head += " 作成 秒 | ディスク MiB |"
    lines = [head, "|" + " --- |" * (head.count("|") - 1)]
    for (fraction, variant), row in rows.items():
        if row.view_rows and row.total_rows:
            count = row.view_rows[0]
            share = f"{count:,}（{count / row.total_rows:.4%}）"
        else:
            share = "-"
        meets = "満たす" if row.meets else "満たさない"
        largest = _ms(max(row.max)) if row.max else "-"
        peak = f"{max(row.peak_bytes) / 2**30:.2f}" if row.peak_bytes else "-"
        line = (
            f"| {fraction} | {share} | {variant} | {_ms(statistics.median(row.p50))}"
            f" | {_spread(row.p95)} | {largest} | {peak} | {row.over} | {meets} |"
        )
        if mode == "building":
            line += (
                f" {'・'.join(str(count) for count in row.building_reads)}"
                f" | {_spread(row.building_p95)}"
                f" | {_seconds(row.copy_seconds)} |"
            )
        if mode == "result":
            mib = [size / 2**20 for size in row.disk_bytes]
            line += (
                f" {_seconds(row.build_seconds)}"
                f" | {statistics.median(mib):,.1f}（{min(mib):,.1f}〜{max(mib):,.1f}） |"
            )
        lines.append(line)
    return "\n".join(lines)


def load_table(summaries: dict[str, dict[tuple[str, str], Row]]) -> str:
    """Return the Markdown table of the load of the machine before and during the runs.

    Parameters
    ----------
    summaries : dict[str, dict[tuple[str, str], Row]]
        The summary of each mode.

    Returns
    -------
    str
        One row per mode: the runs read, the mean CPU before (the quiet
        seconds) and during, the mean disk usage before and during (each as
        the median and range of the runs), and the runs during which another
        heavy process was seen (``other_heavy`` of ``machine_load``).
    """
    lines = [
        (
            "| 計測 | 回 | 前の CPU % | 途中の CPU % | 前のディスク % | 途中のディスク %"
            " | ほかの重い処理が現れた回 |"
        ),
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for mode, rows in summaries.items():
        loads = [load for row in rows.values() for load in row.loads]
        known = [load for load in loads if load is not None]
        cells = [
            str(len(loads)),
            _load_spread(known, "before", "cpu_percent_mean"),
            _load_spread(known, "during", "cpu_percent_mean"),
            _load_spread(known, "before", "disk_percent_mean"),
            _load_spread(known, "during", "disk_percent_mean"),
            str(sum(bool(load["other_heavy"]) for load in known)),
        ]
        lines.append(f"| {mode} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


def _load_spread(loads: Sequence[dict], when: str, key: str) -> str:
    """Format the median and the range over runs of one value of the load.

    Parameters
    ----------
    loads : Sequence[dict]
        Loads of the runs (``machine_load``).
    when : str
        ``"before"`` or ``"during"``.
    key : str
        A value of the load (``"cpu_percent_mean"``, ...).

    Returns
    -------
    str
        ``median（min〜max）`` with one decimal, or ``-`` when no run has
        the value.
    """
    values = [float(load[when][key]) for load in loads if load[when][key] is not None]
    if not values:
        return "-"
    return f"{statistics.median(values):.1f}（{min(values):.1f}〜{max(values):.1f}）"


def _seconds(values: Sequence[float]) -> str:
    """Format the median and the range of seconds.

    Parameters
    ----------
    values : Sequence[float]
        Seconds of the runs.

    Returns
    -------
    str
        For example ``"33.1（32.8〜33.4）"``.
    """
    return f"{statistics.median(values):.1f}（{min(values):.1f}〜{max(values):.1f}）"


def _threshold_line(name: str, found: float | None) -> str:
    """Format the threshold of a mode.

    Parameters
    ----------
    name : str
        What the threshold is of.
    found : float | None
        ``threshold``'s value.

    Returns
    -------
    str
        One line.
    """
    if found is None:
        return f"FILTER_READ_AHEAD_MIN_FRACTION ({name}): none (R3 does not meet 300 ms at 0.5)"
    return f"FILTER_READ_AHEAD_MIN_FRACTION ({name}): {found:g}"


def main(argv: Sequence[str] | None = None) -> int:
    """Print the tables, the thresholds, and the checks.

    Parameters
    ----------
    argv : Sequence[str] | None
        Command-line arguments; ``None`` reads ``sys.argv``.

    Returns
    -------
    int
        Exit status: 0, 1 when a result file is missing (``load``), or 2
        when a check of Issue #75 fails.
    """
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--results", type=Path, default=RESULTS_DIR)
    args = parser.parse_args(argv)
    try:
        summaries = {mode: load(args.results, mode) for mode in MODES}
    except FileNotFoundError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    for mode, rows in summaries.items():
        print(f"## {mode}")
        print()
        print(table(mode, rows))
        print()
    print("## load")
    print()
    print(load_table(summaries))
    print()
    print(_threshold_line("table", threshold(summaries["table"])))
    print(_threshold_line("copy, for reference", threshold(summaries["copy"])))
    found = checks(summaries["table"], summaries["copy"])
    for line, passed in found:
        print(f"{line}: {'pass' if passed else 'fail'}")
    return 0 if all(passed for _, passed in found) else 2


if __name__ == "__main__":
    sys.exit(main())

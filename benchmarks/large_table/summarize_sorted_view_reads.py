"""Summarize the measurements of the sorted view and choose a plan (Issue #57).

Run ``uv run -m benchmarks.large_table.summarize_sorted_view_reads`` after
``uv run -m benchmarks.large_table.run_sorted_view_reads``. It prints the
Markdown table of ``docs/spec.md`` (one row per plan) and the plan chosen by
the rule of the Issue (#57), whose limits on the making are those of gate ①:

1. Among the plans whose read p95 after the copies are made (median of 3
   runs) is at most 1 second, whose making (median of 3 runs) takes at most
   60 seconds, whose peak memory while making (largest of 3 runs) is at most
   4 GiB, and, for plan E, whose read p95 while the copies are made (median
   of 3 runs) is at most the current limit of 1.2 seconds, the one whose
   making is the shortest.
2. When no plan does, none is chosen: the result is written in
   ``docs/spec.md`` and the Coordinator is asked (the limit stays about 1.2
   seconds). The script then ends with exit status 2.

The disk (bytes of the cache and the copies) is printed but not used. A
missing result file stops the script with exit status 1, naming the file.
"""

import argparse
import json
import math
import statistics
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from benchmarks.large_table.run_reads import RESULTS_DIR, SEEDS
from benchmarks.large_table.run_sorted_view_reads import modes_of, result_paths
from benchmarks.large_table.sorted_copy import PLANS
from benchmarks.large_table.summarize_view_reads import _ms, _spread

READ_LIMIT_SECONDS = 1.0
"""Largest median p95 of the reads after the copies are made (the goal)."""

BUILDING_LIMIT_SECONDS = 1.2
"""Largest median p95 of the reads while the copies are made (the current limit)."""

BUILD_LIMIT_SECONDS = 60.0
"""Largest median time of the making (gate ①)."""

BUILD_LIMIT_BYTES = 4 * 2**30
"""Largest peak memory while making (gate ①)."""

NAMES = {
    "A": "行番号だけ＋M3（今）",
    "D": "並べ替えた順の全列の写し",
    "E": "並べ替えた順の列ごとの写し（裏で作る）",
    "F": "行グループを小さくした全列の写し（元の順）＋M3",
}
"""Short name of each plan in the table."""


@dataclass(frozen=True)
class Runs:
    """The 3 runs of one plan and mode.

    Attributes
    ----------
    records : list[dict[str, object]]
        The result file of each run.
    peaks : list[int]
        Peak memory of the process tree of each run.
    loads : list[dict[str, object] or None]
        Load of the machine before and during each run (``process_tree
        --wait-quiet``), or ``None`` for a run measured without it.
    """

    records: list[dict[str, object]]
    peaks: list[int]
    loads: list[dict[str, object] | None]

    def values(self, key: str) -> list[float]:
        """Return a number of each run.

        Parameters
        ----------
        key : str
            Key of the result file (``p95``, ``build_seconds``, ...).

        Returns
        -------
        list[float]
            The value of each run.
        """
        return [float(record[key]) for record in self.records]


@dataclass(frozen=True)
class Plan:
    """Summary of one plan.

    Attributes
    ----------
    plan : str
        One of ``PLANS``.
    build : Runs
        The ``build`` runs.
    read : Runs
        The ``read`` runs.
    building : Runs or None
        The ``building`` runs (plan E).
    """

    plan: str
    build: Runs
    read: Runs
    building: Runs | None

    @property
    def build_seconds(self) -> float:
        """Return the median time of the making.

        Returns
        -------
        float
            Seconds.
        """
        return statistics.median(self.build.values("build_seconds"))

    @property
    def build_peak(self) -> int:
        """Return the largest peak memory of the making.

        Returns
        -------
        int
            Bytes.
        """
        return max(self.build.peaks)

    @property
    def read_p95(self) -> float:
        """Return the median p95 of the reads after the copies are made.

        Returns
        -------
        float
            Seconds.
        """
        return statistics.median(self.read.values("p95"))

    @property
    def building_p95(self) -> float | None:
        """Return the median p95 of the reads while the copies are made.

        Returns
        -------
        float or None
            Seconds; ``None`` for a plan that makes its copies before it
            reads.
        """
        if self.building is None:
            return None
        return statistics.median(
            percentile_95(building_times(record)) for record in self.building.records
        )

    def misses(self) -> list[str]:
        """Return the conditions of rule 1 the plan does not meet.

        Returns
        -------
        list[str]
            Empty when it meets them all.
        """
        missed = []
        if self.read_p95 > READ_LIMIT_SECONDS:
            missed.append(f"read p95 {_ms(self.read_p95)} ms > 1000 ms")
        if self.build_seconds > BUILD_LIMIT_SECONDS:
            missed.append(f"making {self.build_seconds:.1f} s > 60 s")
        if self.build_peak > BUILD_LIMIT_BYTES:
            missed.append(f"peak {self.build_peak / 2**30:.2f} GiB > 4 GiB")
        building = self.building_p95
        if building is not None and building > BUILDING_LIMIT_SECONDS:
            missed.append(f"p95 while making {_ms(building)} ms > 1200 ms")
        return missed


def building_times(record: dict[str, object]) -> list[float]:
    """Return the times of the reads of a run that started while copies were made.

    Parameters
    ----------
    record : dict[str, object]
        The result file of a ``building`` run of plan E.

    Returns
    -------
    list[float]
        Seconds of each read that started while copies asked for were not
        made yet: ``pending_before`` of the read, or, in result files made
        before it was recorded, ``pending`` at the end of the read before
        (only the loop of the benchmark runs between the two). The first
        read always started while the copies of the first request were
        made.
    """
    reads = record["reads"]
    assert isinstance(reads, list)
    times = []
    for index, read in enumerate(reads):
        if "pending_before" in read:
            making = read["pending_before"] > 0
        else:
            making = index == 0 or reads[index - 1]["pending"] > 0
        if making:
            times.append(float(read["seconds"]))
    return times


def percentile_95(seconds: list[float]) -> float:
    """Return the 95th percentile of any number of reads.

    Parameters
    ----------
    seconds : list[float]
        Times of the reads; at least one.

    Returns
    -------
    float
        The ``ceil(0.95 * n)``-th smallest time, which is the 190th of 200
        as ``read_ranges.p95``.
    """
    return sorted(seconds)[math.ceil(0.95 * len(seconds)) - 1]


def _runs(results: Path, plan: str, mode: str) -> Runs:
    """Read the result and memory files of the 3 runs of a plan and mode.

    Parameters
    ----------
    results : Path
        Directory of the result files.
    plan : str
        One of ``PLANS``.
    mode : str
        ``build``, ``read``, or ``building``.

    Returns
    -------
    Runs
        The runs, in the order of the seeds.

    Raises
    ------
    FileNotFoundError
        If a result or memory file is missing.
    """
    records, peaks, loads = [], [], []
    for seed in SEEDS:
        reads_path, memory_path = result_paths(results, plan, mode, seed)
        for path in (reads_path, memory_path):
            if not path.exists():
                raise FileNotFoundError(f"no result file: {path}")
        records.append(json.loads(reads_path.read_text()))
        memory = json.loads(memory_path.read_text())
        peaks.append(memory["peak_bytes"])
        loads.append(memory.get("load"))
    return Runs(records, peaks, loads)


def load(results: Path) -> dict[str, Plan]:
    """Read the result files of every plan.

    Parameters
    ----------
    results : Path
        Directory of the result files.

    Returns
    -------
    dict[str, Plan]
        The summary keyed by plan.
    """
    return {
        plan: Plan(
            plan,
            _runs(results, plan, "build"),
            _runs(results, plan, "read"),
            _runs(results, plan, "building") if "building" in modes_of(plan) else None,
        )
        for plan in PLANS
    }


def choose(plans: dict[str, Plan]) -> Plan | None:
    """Return the plan chosen by rule 1, or ``None`` (rule 2).

    Parameters
    ----------
    plans : dict[str, Plan]
        The summary.

    Returns
    -------
    Plan or None
        The plan meeting every condition whose making is the shortest.
    """
    meeting = [plan for plan in plans.values() if not plan.misses()]
    return min(meeting, key=lambda plan: plan.build_seconds, default=None)


def _seconds(values: Sequence[float]) -> str:
    """Format the median and the range of times in seconds.

    Parameters
    ----------
    values : Sequence[float]
        Seconds of each run.

    Returns
    -------
    str
        For example ``"29.8 (29.1〜31.0)"``.
    """
    return f"{statistics.median(values):.1f} ({min(values):.1f}〜{max(values):.1f})"


def _gib(values: Sequence[float]) -> str:
    """Format the median and the range of byte counts in GiB.

    Parameters
    ----------
    values : Sequence[float]
        Bytes of each run.

    Returns
    -------
    str
        For example ``"28.12 (28.10〜28.13)"``.
    """
    return (
        f"{statistics.median(values) / 2**30:.2f}"
        f" ({min(values) / 2**30:.2f}〜{max(values) / 2**30:.2f})"
    )


def table(plans: dict[str, Plan]) -> str:
    """Return the Markdown table of the results.

    Parameters
    ----------
    plans : dict[str, Plan]
        The summary.

    Returns
    -------
    str
        One row per plan.
    """
    lines = [
        (
            "| 案 | 作成 s 中央値（最小〜最大） | 作成のピーク GiB | ディスク GiB（作成の後）"
            " | ディスク GiB（全列の後） | p50 ms | p95 ms 中央値（最小〜最大） | 最大 ms"
            " | 読み出しのピーク GiB | 作っている間の p95 ms | 選び方の 1 |"
        ),
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for plan in plans.values():
        if plan.building is None:
            building = "-"
        else:
            times = [building_times(record) for record in plan.building.records]
            counts = "・".join(str(len(run)) for run in times)
            building = f"{_spread([percentile_95(run) for run in times])}（{counts} 回）"
        missed = plan.misses()
        lines.append(
            f"| {plan.plan}：{NAMES[plan.plan]}"
            f" | {_seconds(plan.build.values('build_seconds'))}"
            f" | {plan.build_peak / 2**30:.2f}"
            f" | {_gib(plan.build.values('disk_bytes'))}"
            f" | {_gib(plan.read.values('disk_bytes'))}"
            f" | {_ms(statistics.median(plan.read.values('p50')))}"
            f" | {_spread(plan.read.values('p95'))}"
            f" | {_ms(max(plan.read.values('max')))}"
            f" | {max(plan.read.peaks) / 2**30:.2f}"
            f" | {building}"
            f" | {'満たす' if not missed else '満たさない（' + '、'.join(missed) + '）'} |"
        )
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    """Print the table and the plan chosen.

    Parameters
    ----------
    argv : Sequence[str] | None
        Command-line arguments; ``None`` reads ``sys.argv``.

    Returns
    -------
    int
        Exit status: 0 when a plan is chosen, 2 when none is (rule 2), 1 when
        a result file is missing.
    """
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--results", type=Path, default=RESULTS_DIR)
    args = parser.parse_args(argv)
    try:
        plans = load(args.results)
    except FileNotFoundError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    print(table(plans))
    print()
    for plan in plans.values():
        print(
            f"plan {plan.plan}: making {plan.build_seconds:.1f} s, "
            f"peak {plan.build_peak / 2**30:.2f} GiB, read p95 {_ms(plan.read_p95)} ms"
        )
    chosen = choose(plans)
    if chosen is None:
        print("chosen: None (rule 2: no plan meets every condition; ask the Coordinator)")
        return 2
    print(
        f"chosen: {chosen.plan} (rule 1: the shortest making, {chosen.build_seconds:.1f} s, "
        "among the plans meeting every condition)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())

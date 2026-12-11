"""Summarize the reads of ``LargeTableReader`` with its copy and check the criteria.

Run ``uv run -m benchmarks.large_table.summarize_sorted_reader_reads`` after
``uv run -m benchmarks.large_table.run_sorted_view_reads --plans reader``. It
prints the Markdown tables of ``docs/spec.md`` (one row per mode of the plan
``reader``: the times, then the load of the machine before and during the
runs) and the checks of the acceptance criteria of the Issues (#57, #73):

- The sorted reads after the copy is made (``read``): the median of the p95
  of the 3 runs is at most 1,000 ms, and each p95 is at most 1,200 ms.
- The sorted reads while the copy is made in the background (``building``):
  the median of the p95 of the 3 runs, over the reads that started while
  the copy was being made, is at most 1,200 ms.
- The making of the copy in the first sorted read (``build``): the median of
  the 3 runs is at most 60 seconds, and the largest peak memory at most
  4 GiB.

The reads with no view (``unsorted`` and ``unsorted-building``) and the
making of the copy in the background with no read (``prebuild``) are only
recorded. The script ends with exit status 0 when every check passes, 2
when one does not, and 1 when a result file is missing.
"""

import argparse
import statistics
import sys
from collections.abc import Sequence
from pathlib import Path

from benchmarks.large_table.read_sorted_view import MODES, READER
from benchmarks.large_table.run_reads import RESULTS_DIR
from benchmarks.large_table.summarize_sorted_view_reads import (
    BUILD_LIMIT_BYTES,
    BUILD_LIMIT_SECONDS,
    BUILDING_LIMIT_SECONDS,
    READ_LIMIT_SECONDS,
    Runs,
    _gib,
    _runs,
    _seconds,
    building_times,
    percentile_95,
)
from benchmarks.large_table.summarize_view_reads import _ms, _spread

NAMES = {
    "build": "作成（最初の並べ替えの読み出し、`copy_mode='on_sort'`）",
    "read": "並べ替え、写しの後",
    "building": "並べ替え、写しを裏で作っている間",
    "unsorted": "並べ替え無し、裏の処理なし",
    "unsorted-building": "並べ替え無し、写しを裏で作っている間",
    "prebuild": "裏で作る写し（読み出し無し、`copy_mode='background'`）",
}
"""Name of each mode in the table."""


def load(results: Path) -> dict[str, Runs]:
    """Read the result files of every mode of the reader.

    Parameters
    ----------
    results : Path
        Directory of the result files.

    Returns
    -------
    dict[str, Runs]
        The runs keyed by mode.
    """
    return {mode: _runs(results, READER, mode) for mode in MODES}


def making_p95s(runs: Runs) -> list[float]:
    """Return the p95 of the reads that started while the copy was made, per run.

    Parameters
    ----------
    runs : Runs
        The runs of a mode that reads while the copy is made.

    Returns
    -------
    list[float]
        Seconds; 0 for a run with no such read (none waited for the copy).
    """
    return [
        percentile_95(times) if times else 0.0
        for times in (building_times(record) for record in runs.records)
    ]


def table(modes: dict[str, Runs]) -> str:
    """Return the Markdown table of the results.

    Parameters
    ----------
    modes : dict[str, Runs]
        The runs keyed by mode.

    Returns
    -------
    str
        One row per mode.
    """
    lines = [
        (
            "| 計測 | 作成 秒 | ディスク GiB | p50 ms | p95 ms 中央値（最小〜最大） | 最大 ms"
            " | 作っている間に始まった回 | その p95 ms | ピーク GiB |"
        ),
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for mode, runs in modes.items():
        peak = f"{max(runs.peaks) / 2**30:.2f}"
        if mode in ("build", "prebuild"):
            lines.append(
                f"| {NAMES[mode]} | {_seconds(runs.values('build_seconds'))}"
                f" | {_gib(runs.values('disk_bytes'))} | - | - | - | - | - | {peak} |"
            )
            continue
        if mode in ("building", "unsorted-building"):
            counts = "・".join(str(len(building_times(record))) for record in runs.records)
            making = _spread(making_p95s(runs))
        else:
            counts, making = "-", "-"
        lines.append(
            f"| {NAMES[mode]} | - | {_gib(runs.values('disk_bytes'))}"
            f" | {_ms(statistics.median(runs.values('p50')))}"
            f" | {_spread(runs.values('p95'))} | {_ms(max(runs.values('max')))}"
            f" | {counts} | {making} | {peak} |"
        )
    return "\n".join(lines)


def _load_spread(runs: Runs, when: str, key: str) -> str:
    """Return the median and spread over the runs of one value of the load.

    Parameters
    ----------
    runs : Runs
        The runs of a mode.
    when : str
        ``before`` or ``during``.
    key : str
        A value of ``LoadWatch.summary`` (``cpu_percent_mean``, ...).

    Returns
    -------
    str
        ``median（min〜max）`` with one decimal, or ``-`` when a run has no
        load or no such value.
    """
    if any(load is None or load[when][key] is None for load in runs.loads):
        return "-"
    values = [float(load[when][key]) for load in runs.loads if load is not None]
    return f"{statistics.median(values):.1f}（{min(values):.1f}〜{max(values):.1f}）"


def load_table(modes: dict[str, Runs]) -> str:
    """Return the Markdown table of the load of the machine before and during the runs.

    Parameters
    ----------
    modes : dict[str, Runs]
        The runs keyed by mode.

    Returns
    -------
    str
        One row per mode: the mean CPU before (the quiet seconds) and during,
        the largest CPU during, the mean disk usage before and during, its
        largest during, and the bytes read and
        written per second during, each as the median and spread of the runs,
        and the other heavy processes seen. The disk is the usage of
        ``machine_load`` (``100 - % Idle Time``).
    """
    lines = [
        (
            "| 計測 | 前の CPU % | 途中の CPU % | 途中の CPU の最大 % | 前のディスク %"
            " | 途中のディスク % | 途中のディスクの最大 % | 途中の読み MiB/s | 途中の書き MiB/s"
            " | ほかの重い処理 |"
        ),
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for mode, runs in modes.items():
        heavy = sum(len(load["other_heavy"]) for load in runs.loads if load is not None)
        cells = [
            _load_spread(runs, "before", "cpu_percent_mean"),
            _load_spread(runs, "during", "cpu_percent_mean"),
            _load_spread(runs, "during", "cpu_percent_max"),
            _load_spread(runs, "before", "disk_percent_mean"),
            _load_spread(runs, "during", "disk_percent_mean"),
            _load_spread(runs, "during", "disk_percent_max"),
            _load_spread(runs, "during", "read_mib_s_mean"),
            _load_spread(runs, "during", "write_mib_s_mean"),
            str(heavy),
        ]
        lines.append(f"| {NAMES[mode]} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    """Print the table and the checks.

    Parameters
    ----------
    argv : Sequence[str] | None
        Command-line arguments; ``None`` reads ``sys.argv``.

    Returns
    -------
    int
        Exit status: 0 when both checks pass, 2 when one does not, 1 when a
        result file is missing.
    """
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--results", type=Path, default=RESULTS_DIR)
    args = parser.parse_args(argv)
    try:
        modes = load(args.results)
    except FileNotFoundError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    print(table(modes))
    print()
    print(load_table(modes))
    print()
    for mode in ("building", "unsorted-building"):
        runs = modes[mode]
        if all("copy_seconds" in record for record in runs.records):
            ends = runs.values("reads_end_seconds")
            copies = runs.values("copy_seconds")
            print(
                f"{mode}: reads ended at {_seconds(ends)} s, copy made at {_seconds(copies)} s"
                " after the reader was made"
            )
    print()
    read = modes["read"].values("p95")
    read_ok = statistics.median(read) <= READ_LIMIT_SECONDS and max(read) <= BUILDING_LIMIT_SECONDS
    print(
        f"sorted reads after the copy: p95 median {_ms(statistics.median(read))} ms, "
        f"largest {_ms(max(read))} ms: {'pass' if read_ok else 'fail'}"
    )
    building = statistics.median(making_p95s(modes["building"]))
    building_ok = building <= BUILDING_LIMIT_SECONDS
    print(
        f"sorted reads while the copy is made: p95 median {_ms(building)} ms: "
        f"{'pass' if building_ok else 'fail'}"
    )
    build = modes["build"]
    build_seconds = statistics.median(build.values("build_seconds"))
    build_ok = build_seconds <= BUILD_LIMIT_SECONDS and max(build.peaks) <= BUILD_LIMIT_BYTES
    print(
        f"making of the copy in the first sorted read: median {build_seconds:.1f} s, "
        f"peak {max(build.peaks) / 2**30:.2f} GiB: {'pass' if build_ok else 'fail'}"
    )
    return 0 if read_ok and building_ok and build_ok else 2


if __name__ == "__main__":
    sys.exit(main())

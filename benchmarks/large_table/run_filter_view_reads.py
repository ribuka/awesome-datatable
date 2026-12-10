"""Run the reads of filtered views, each in its own process under ``process_tree``.

Run ``uv run -m benchmarks.large_table.run_filter_view_reads`` after
``uv run -m benchmarks.large_table.generate --data tall``. For each seed (1,
then 2, then 3) and mode (``table``, ``copy``, ``building``, ``result`` of
``read_filter_view``) it runs the fractions and read-aheads of the mode
(``RUNS``) as ``uv run --with psutil -m benchmarks.large_table.process_tree
--wait-quiet --out filter_view_<mode>_<fraction>_<read-ahead>_seed<seed>_memory.json
-- uv run -m benchmarks.large_table.read_filter_view ...``, so
``tmp/large_table/results/`` gets one read file and one memory file per run.
Each run waits until the machine is quiet, and its memory file records the
load of the machine before and during it (``machine_load``).

Before the first ``copy`` run it makes the copy of the table that those runs
link into their cache directories (``read_filter_view.kept_copy``), here and
not in a measured process, so that no run's peak memory holds the making of
the copy.

R3 reads a superset of the rows and columns of R0, so when the R0 run of a
mode, fraction, and seed stopped (its p95 is over 1 second), the R3 run of
the same mode, fraction, and seed is not run; ``summarize_filter_view_reads``
records it as over 1 second too.
"""

import argparse
import json
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

from benchmarks.large_table.generate import data_path
from benchmarks.large_table.read_filter_view import (
    CACHE_PARENT,
    FRACTIONS,
    MODES,
    READ_AHEADS,
    kept_copy,
)
from benchmarks.large_table.run_reads import RESULTS_DIR, SEEDS

SPARSE_FRACTIONS = ("0.001", "0.0001")
"""Fractions under 1%: those that Issue #75 makes fast, read with R0 only."""

RUNS = {
    "table": (FRACTIONS, READ_AHEADS),
    "copy": (FRACTIONS, READ_AHEADS),
    "building": (SPARSE_FRACTIONS, READ_AHEADS[:1]),
    "result": (SPARSE_FRACTIONS, READ_AHEADS[:1]),
}
"""Fractions and read-aheads run for each mode.

``table`` and ``copy`` run every fraction and read-ahead: the reads of a
filter of 1% or more must not get slower with the copy (Issue #75). With a
filter of under 1%, the page reads with R0 only
(``FILTER_READ_AHEAD_MIN_FRACTION``), so ``building`` (whose reads of a
filter of 1% or more read the table, as before #75) and the ``result``
prototype run R0 of those fractions.
"""


def result_paths(
    results: Path, mode: str, fraction: str, variant: str, seed: int
) -> tuple[Path, Path]:
    """Return the read file and the memory file of one run.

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
    tuple[Path, Path]
        ``filter_view_<mode>_<fraction>_<variant>_seed<seed>.json`` and
        ``..._memory.json``.
    """
    stem = f"filter_view_{mode}_{fraction}_{variant}_seed{seed}"
    return results / f"{stem}.json", results / f"{stem}_memory.json"


def command(results: Path, mode: str, fraction: str, variant: str, seed: int) -> list[str]:
    """Return the command of one run.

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
    list[str]
        ``uv run --with psutil -m benchmarks.large_table.process_tree ...``.
    """
    reads, memory = result_paths(results, mode, fraction, variant, seed)
    return [
        *("uv", "run", "--with", "psutil", "-m", "benchmarks.large_table.process_tree"),
        *("--wait-quiet", "--out", str(memory), "--"),
        *("uv", "run", "-m", "benchmarks.large_table.read_filter_view"),
        *("--mode", mode, "--fraction", fraction, "--variant", variant),
        *("--seed", str(seed), "--out", str(reads)),
    ]


def stopped(results: Path, mode: str, fraction: str, variant: str, seed: int) -> bool:
    """Return whether a run stopped because its p95 is over 1 second.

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
        ``True`` if its read file says ``stopped``.
    """
    reads, _ = result_paths(results, mode, fraction, variant, seed)
    return bool(json.loads(reads.read_text())["stopped"])


def main(argv: Sequence[str] | None = None) -> int:
    """Run the measurements in order: seed, mode, fraction, then read-ahead.

    Parameters
    ----------
    argv : Sequence[str] | None
        Command-line arguments; ``None`` reads ``sys.argv``.

    Returns
    -------
    int
        Exit status: 0, or that of the first run that failed.
    """
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--results", type=Path, default=RESULTS_DIR)
    parser.add_argument("--seeds", type=int, nargs="+", default=list(SEEDS))
    parser.add_argument("--modes", nargs="+", choices=MODES, default=list(MODES))
    parser.add_argument("--fractions", nargs="+", choices=FRACTIONS, default=list(FRACTIONS))
    parser.add_argument(
        "--variants", nargs="+", choices=READ_AHEADS, default=list(READ_AHEADS)
    )
    args = parser.parse_args(argv)
    if "copy" in args.modes:
        print(f"copy: {kept_copy(data_path('tall'), CACHE_PARENT)}", flush=True)
    for seed in args.seeds:
        for mode in args.modes:
            fractions, variants = RUNS[mode]
            for fraction in (f for f in fractions if f in args.fractions):
                for variant in (v for v in variants if v in args.variants):
                    print(f"run: {mode} f00 <= {fraction} {variant} seed {seed}", flush=True)
                    status = subprocess.run(
                        command(args.results, mode, fraction, variant, seed), check=False
                    ).returncode
                    if status != 0:
                        return status
                    if stopped(args.results, mode, fraction, variant, seed):
                        print(f"skip: the larger read-aheads of {mode} f00 <= {fraction}", flush=True)
                        break
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Run the measurements of the sorted view, each in its own process under ``process_tree``.

Run ``uv run -m benchmarks.large_table.run_sorted_view_reads`` after
``uv run -m benchmarks.large_table.generate --data tall``. For each plan (A,
D, E, F by default; ``--plans reader`` for ``LargeTableReader`` itself) it
runs ``build`` 3 times (runs 1, 2, 3), ``read`` with the seeds 1, 2, 3, for
plan E ``building``, and for the reader ``building``, ``unsorted``, and
``unsorted-building``, and ``prebuild``, with the seeds 1, 2, 3, each as
``uv run --with psutil -m benchmarks.large_table.process_tree --wait-quiet
--out sorted_view_<plan>_<mode>_seed<n>_memory.json -- uv run -m
benchmarks.large_table.read_sorted_view ...``, so ``tmp/large_table/results/``
gets one result file and one memory file per run. Each run waits until the
machine is quiet, and its memory file records the load of the machine
before and during it (``machine_load``).

The ``read`` runs of a plan share its cache directory
(``tmp/large_table/sorted_view_cache/<plan>``): the first makes the cache and
the copies, the others use them.
"""

import argparse
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

from benchmarks.large_table.read_sorted_view import (
    ALL_PLANS,
    MODES,
    READER,
)
from benchmarks.large_table.run_reads import RESULTS_DIR, SEEDS
from benchmarks.large_table.sorted_copy import PLANS


def result_paths(results: Path, plan: str, mode: str, seed: int) -> tuple[Path, Path]:
    """Return the result file and the memory file of one run.

    Parameters
    ----------
    results : Path
        Directory of the result files.
    plan : str
        One of ``PLANS``.
    mode : str
        One of ``MODES``.
    seed : int
        Seed of the positions, or the number of a ``build`` run.

    Returns
    -------
    tuple[Path, Path]
        ``sorted_view_<plan>_<mode>_seed<seed>.json`` and ``..._memory.json``.
    """
    stem = f"sorted_view_{plan}_{mode}_seed{seed}"
    return results / f"{stem}.json", results / f"{stem}_memory.json"


def modes_of(plan: str) -> tuple[str, ...]:
    """Return the modes measured for a plan.

    Parameters
    ----------
    plan : str
        One of ``PLANS``.

    Returns
    -------
    tuple[str, ...]
        ``build`` and ``read``; ``building`` for plan E; every mode for the
        reader.
    """
    if plan == READER:
        return MODES
    return ("build", "read", "building") if plan == "E" else ("build", "read")


def command(results: Path, plan: str, mode: str, seed: int) -> list[str]:
    """Return the command of one run.

    Parameters
    ----------
    results : Path
        Directory of the result files.
    plan : str
        One of ``PLANS``.
    mode : str
        One of ``MODES``.
    seed : int
        Seed of the positions, or the number of a ``build`` run.

    Returns
    -------
    list[str]
        ``uv run --with psutil -m benchmarks.large_table.process_tree ...``.
    """
    reads, memory = result_paths(results, plan, mode, seed)
    return [
        *("uv", "run", "--with", "psutil", "-m", "benchmarks.large_table.process_tree"),
        *("--wait-quiet", "--out", str(memory), "--"),
        *("uv", "run", "-m", "benchmarks.large_table.read_sorted_view"),
        *("--plan", plan, "--mode", mode, "--seed", str(seed), "--out", str(reads)),
    ]


def main(argv: Sequence[str] | None = None) -> int:
    """Run the measurements in order: plan, mode, then seed.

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
    parser.add_argument("--plans", nargs="+", choices=ALL_PLANS, default=list(PLANS))
    parser.add_argument("--modes", nargs="+", choices=MODES, default=list(MODES))
    parser.add_argument("--seeds", type=int, nargs="+", default=list(SEEDS))
    args = parser.parse_args(argv)
    for plan in args.plans:
        for mode in modes_of(plan):
            if mode not in args.modes:
                continue
            for seed in args.seeds:
                print(f"run: plan {plan} {mode} seed {seed}", flush=True)
                status = subprocess.run(command(args.results, plan, mode, seed), check=False)
                if status.returncode != 0:
                    return status.returncode
    return 0


if __name__ == "__main__":
    sys.exit(main())

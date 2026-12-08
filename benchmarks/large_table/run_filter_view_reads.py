"""Run the reads of filtered views, each in its own process under ``process_tree``.

Run ``uv run -m benchmarks.large_table.run_filter_view_reads`` after
``uv run -m benchmarks.large_table.generate --data tall``. For each seed (1,
then 2, then 3) it runs every fraction and read-ahead (5 x 2 = 10 runs) as
``uv run --with psutil -m benchmarks.large_table.process_tree --out
filter_view_<fraction>_<read-ahead>_seed<seed>_memory.json -- uv run -m
benchmarks.large_table.read_filter_view ...``, so ``tmp/large_table/results/``
gets one read file and one memory file per run.

R3 reads a superset of the rows and columns of R0, so when the R0 run of a
fraction and seed stopped (its p95 is over 1 second), the R3 run of the same
fraction and seed is not run; ``summarize_filter_view_reads`` records it as
over 1 second too.
"""

import argparse
import json
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

from benchmarks.large_table.read_filter_view import FRACTIONS, READ_AHEADS
from benchmarks.large_table.run_reads import RESULTS_DIR, SEEDS


def result_paths(results: Path, fraction: str, variant: str, seed: int) -> tuple[Path, Path]:
    """Return the read file and the memory file of one run.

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
    tuple[Path, Path]
        ``filter_view_<fraction>_<variant>_seed<seed>.json`` and
        ``..._memory.json``.
    """
    stem = f"filter_view_{fraction}_{variant}_seed{seed}"
    return results / f"{stem}.json", results / f"{stem}_memory.json"


def command(results: Path, fraction: str, variant: str, seed: int) -> list[str]:
    """Return the command of one run.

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
    list[str]
        ``uv run --with psutil -m benchmarks.large_table.process_tree ...``.
    """
    reads, memory = result_paths(results, fraction, variant, seed)
    return [
        *("uv", "run", "--with", "psutil", "-m", "benchmarks.large_table.process_tree"),
        *("--out", str(memory), "--"),
        *("uv", "run", "-m", "benchmarks.large_table.read_filter_view"),
        *("--fraction", fraction, "--variant", variant),
        *("--seed", str(seed), "--out", str(reads)),
    ]


def stopped(results: Path, fraction: str, variant: str, seed: int) -> bool:
    """Return whether a run stopped because its p95 is over 1 second.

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
        ``True`` if its read file says ``stopped``.
    """
    reads, _ = result_paths(results, fraction, variant, seed)
    return bool(json.loads(reads.read_text())["stopped"])


def main(argv: Sequence[str] | None = None) -> int:
    """Run the measurements in order: seed, fraction, then read-ahead.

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
    parser.add_argument("--fractions", nargs="+", choices=FRACTIONS, default=list(FRACTIONS))
    parser.add_argument(
        "--variants", nargs="+", choices=READ_AHEADS, default=list(READ_AHEADS)
    )
    args = parser.parse_args(argv)
    for seed in args.seeds:
        for fraction in args.fractions:
            for variant in args.variants:
                print(f"run: f00 <= {fraction} {variant} seed {seed}", flush=True)
                status = subprocess.run(
                    command(args.results, fraction, variant, seed), check=False
                ).returncode
                if status != 0:
                    return status
                if stopped(args.results, fraction, variant, seed):
                    print(f"skip: the larger read-aheads of f00 <= {fraction}", flush=True)
                    break
    return 0


if __name__ == "__main__":
    sys.exit(main())

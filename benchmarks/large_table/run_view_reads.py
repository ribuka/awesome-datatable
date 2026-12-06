"""Run the reads of sorted and filtered views, each in its own process under ``process_tree``.

Run ``uv run -m benchmarks.large_table.run_view_reads`` after
``uv run -m benchmarks.large_table.generate --data tall``. For each seed (1,
then 2, then 3) it runs every state, method, and read-ahead
(2 x 3 x 4 = 24 runs) as ``uv run --with psutil -m
benchmarks.large_table.process_tree --out
view_<state>_<method>_<read-ahead>_seed<seed>_memory.json -- uv run -m
benchmarks.large_table.read_view ...``, so ``tmp/large_table/results/`` gets
one read file and one memory file per run.

A read-ahead reads a superset of the rows and columns of the smaller ones
(R0 within R1 within R2 within R3), so when a run of a state, method, and
seed stopped (its p95 is over 1 second), the larger read-aheads
of the same state, method, and seed are not run; ``summarize_view_reads``
records them as over 1 second too.
"""

import argparse
import json
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

from benchmarks.large_table.read_view import METHODS, READ_AHEADS, STATES
from benchmarks.large_table.run_reads import RESULTS_DIR, SEEDS


def result_paths(
    results: Path, state: str, method: str, variant: str, seed: int
) -> tuple[Path, Path]:
    """Return the read file and the memory file of one run.

    Parameters
    ----------
    results : Path
        Directory of the result files.
    state : str
        ``"a"`` or ``"b"``.
    method : str
        ``"M1"``-``"M3"``.
    variant : str
        ``"R0"``-``"R3"``.
    seed : int
        Seed of the positions.

    Returns
    -------
    tuple[Path, Path]
        ``view_<state>_<method>_<variant>_seed<seed>.json`` and
        ``..._memory.json``.
    """
    stem = f"view_{state}_{method}_{variant}_seed{seed}"
    return results / f"{stem}.json", results / f"{stem}_memory.json"


def command(results: Path, state: str, method: str, variant: str, seed: int) -> list[str]:
    """Return the command of one run.

    Parameters
    ----------
    results : Path
        Directory of the result files.
    state : str
        ``"a"`` or ``"b"``.
    method : str
        ``"M1"``-``"M3"``.
    variant : str
        ``"R0"``-``"R3"``.
    seed : int
        Seed of the positions.

    Returns
    -------
    list[str]
        ``uv run --with psutil -m benchmarks.large_table.process_tree ...``.
    """
    reads, memory = result_paths(results, state, method, variant, seed)
    return [
        *("uv", "run", "--with", "psutil", "-m", "benchmarks.large_table.process_tree"),
        *("--out", str(memory), "--"),
        *("uv", "run", "-m", "benchmarks.large_table.read_view"),
        *("--state", state, "--method", method, "--variant", variant),
        *("--seed", str(seed), "--out", str(reads)),
    ]


def stopped(results: Path, state: str, method: str, variant: str, seed: int) -> bool:
    """Return whether a run stopped because its p95 is over 1 second.

    Parameters
    ----------
    results : Path
        Directory of the result files.
    state : str
        ``"a"`` or ``"b"``.
    method : str
        ``"M1"``-``"M3"``.
    variant : str
        ``"R0"``-``"R3"``.
    seed : int
        Seed of the positions.

    Returns
    -------
    bool
        ``True`` if its read file says ``stopped``.
    """
    reads, _ = result_paths(results, state, method, variant, seed)
    return bool(json.loads(reads.read_text())["stopped"])


def main(argv: Sequence[str] | None = None) -> int:
    """Run the measurements in order: seed, state, method, then read-ahead.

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
    parser.add_argument("--states", nargs="+", choices=STATES, default=list(STATES))
    parser.add_argument("--methods", nargs="+", choices=METHODS, default=list(METHODS))
    parser.add_argument(
        "--variants", nargs="+", choices=READ_AHEADS, default=list(READ_AHEADS)
    )
    args = parser.parse_args(argv)
    for seed in args.seeds:
        for state in args.states:
            for method in args.methods:
                for variant in args.variants:
                    print(f"run: {state} {method} {variant} seed {seed}", flush=True)
                    run = command(args.results, state, method, variant, seed)
                    status = subprocess.run(run, check=False).returncode
                    if status != 0:
                        return status
                    if stopped(args.results, state, method, variant, seed):
                        print(f"skip: the larger read-aheads of {state} {method}", flush=True)
                        break
    return 0


if __name__ == "__main__":
    sys.exit(main())

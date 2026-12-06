"""Run the 30 read measurements, each in its own process under ``process_tree``.

Run ``uv run -m benchmarks.large_table.run_reads`` after
``uv run -m benchmarks.large_table.generate``. For each seed (1, then 2,
then 3) it runs every data and variant (2 x 5 = 10 runs) as
``uv run --with psutil -m benchmarks.large_table.process_tree --out
<data>_<variant>_seed<seed>_memory.json -- uv run -m
benchmarks.large_table.read_ranges ...``, so ``tmp/large_table/results/``
gets one read file and one memory file per run.
"""

import argparse
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

from benchmarks.large_table.generate import DATA_DIR
from benchmarks.large_table.read_ranges import VARIANTS

RESULTS_DIR = DATA_DIR / "results"
"""Directory of the result files (``tmp/`` is ignored by git)."""

DATA = ("tall", "wide")
SEEDS = (1, 2, 3)


def result_paths(results: Path, data: str, variant: str, seed: int) -> tuple[Path, Path]:
    """Return the read file and the memory file of one run.

    Parameters
    ----------
    results : Path
        Directory of the result files.
    data : str
        ``"tall"`` or ``"wide"``.
    variant : str
        ``"R0"``-``"R3"`` or ``"B"``.
    seed : int
        Seed of the positions.

    Returns
    -------
    tuple[Path, Path]
        ``<data>_<variant>_seed<seed>.json`` and ``..._memory.json``.
    """
    stem = f"{data}_{variant}_seed{seed}"
    return results / f"{stem}.json", results / f"{stem}_memory.json"


def command(results: Path, data: str, variant: str, seed: int) -> list[str]:
    """Return the command of one run.

    Parameters
    ----------
    results : Path
        Directory of the result files.
    data : str
        ``"tall"`` or ``"wide"``.
    variant : str
        ``"R0"``-``"R3"`` or ``"B"``.
    seed : int
        Seed of the positions.

    Returns
    -------
    list[str]
        ``uv run --with psutil -m benchmarks.large_table.process_tree ...``.
    """
    reads, memory = result_paths(results, data, variant, seed)
    return [
        *("uv", "run", "--with", "psutil", "-m", "benchmarks.large_table.process_tree"),
        *("--out", str(memory), "--"),
        *("uv", "run", "-m", "benchmarks.large_table.read_ranges"),
        *("--data", data, "--variant", variant, "--seed", str(seed), "--out", str(reads)),
    ]


def main(argv: Sequence[str] | None = None) -> int:
    """Run the measurements in order: seed, then data, then variant.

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
    parser.add_argument("--data", nargs="+", choices=DATA, default=list(DATA))
    parser.add_argument("--variants", nargs="+", choices=list(VARIANTS), default=list(VARIANTS))
    args = parser.parse_args(argv)
    for seed in args.seeds:
        for data in args.data:
            for variant in args.variants:
                print(f"run: {data} {variant} seed {seed}", flush=True)
                run = command(args.results, data, variant, seed)
                status = subprocess.run(run, check=False).returncode
                if status != 0:
                    return status
    return 0


if __name__ == "__main__":
    sys.exit(main())

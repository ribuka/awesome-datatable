"""Run the 18 sort-cache measurements, each in its own process under ``process_tree``.

Run ``uv run -m benchmarks.large_table.run_sort_cache`` after
``uv run -m benchmarks.large_table.generate``. For each run (1, then 2, then
3) it builds every column and form (2 x 3 = 6 builds) as
``uv run --with psutil -m benchmarks.large_table.process_tree --out
sort_<column>_<form>_run<run>_memory.json -- uv run -m
benchmarks.large_table.sort_cache ...``, so ``tmp/large_table/results/`` gets
one build file and one memory file per run.
"""

import argparse
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

from benchmarks.large_table.run_reads import RESULTS_DIR
from benchmarks.large_table.sort_cache import COLUMNS, FORMS, RUNS


def result_paths(results: Path, column: str, form: str, run: int) -> tuple[Path, Path]:
    """Return the build file and the memory file of one run.

    Parameters
    ----------
    results : Path
        Directory of the result files.
    column : str
        The sorted column.
    form : str
        ``"A"``, ``"B"``, or ``"C"``.
    run : int
        The run (1-3).

    Returns
    -------
    tuple[Path, Path]
        ``sort_<column>_<form>_run<run>.json`` and ``..._memory.json``.
    """
    stem = f"sort_{column}_{form}_run{run}"
    return results / f"{stem}.json", results / f"{stem}_memory.json"


def command(results: Path, column: str, form: str, run: int) -> list[str]:
    """Return the command of one run.

    Parameters
    ----------
    results : Path
        Directory of the result files.
    column : str
        The sorted column.
    form : str
        ``"A"``, ``"B"``, or ``"C"``.
    run : int
        The run (1-3).

    Returns
    -------
    list[str]
        ``uv run --with psutil -m benchmarks.large_table.process_tree ...``.
    """
    build, memory = result_paths(results, column, form, run)
    return [
        *("uv", "run", "--with", "psutil", "-m", "benchmarks.large_table.process_tree"),
        *("--out", str(memory), "--"),
        *("uv", "run", "-m", "benchmarks.large_table.sort_cache"),
        *("--column", column, "--form", form, "--run", str(run), "--out", str(build)),
    ]


def main(argv: Sequence[str] | None = None) -> int:
    """Run the measurements in order: run, then column, then form.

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
    parser.add_argument("--runs", type=int, nargs="+", choices=RUNS, default=list(RUNS))
    parser.add_argument("--columns", nargs="+", choices=COLUMNS, default=list(COLUMNS))
    parser.add_argument("--forms", nargs="+", choices=FORMS, default=list(FORMS))
    args = parser.parse_args(argv)
    for run in args.runs:
        for column in args.columns:
            for form in args.forms:
                print(f"run: {column} {form} run {run}", flush=True)
                status = subprocess.run(command(args.results, column, form, run), check=False)
                if status.returncode != 0:
                    return status.returncode
    return 0


if __name__ == "__main__":
    sys.exit(main())

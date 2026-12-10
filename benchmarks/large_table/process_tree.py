"""Run a command and measure the peak memory of its whole process tree.

Run it as
``uv run --with psutil -m benchmarks.large_table.process_tree --out <json> -- <command>``.
The command (for example ``uv run -m benchmarks.large_table.read_ranges ...``)
starts as a child process, and until it ends, every 0.1 seconds this script
reads the memory of the child (the uv launcher) and of all its descendants
(``psutil.Process.children(recursive=True)``).

- Peak memory: for each process, the largest ``memory_info().peak_wset`` seen
  (where psutil reports it; ``rss`` elsewhere), summed over the processes. The peaks of the
  processes need not be at the same time, so the sum is an upper bound.
- For reference, the largest sum of ``rss`` over the processes at one time.

With ``--wait-quiet``, it first waits until the machine is quiet, and records
the load of the machine (CPU and disk) of those seconds and every second
while the command runs, and the other heavy processes seen while it runs
(``machine_load``).

psutil is not a dependency of the package or of the dev group; it is only
added with ``uv run --with psutil`` to run this script.
"""

import argparse
import json
import subprocess
import sys
import time
from collections.abc import Sequence
from pathlib import Path

import psutil

from benchmarks.large_table.machine_load import (
    SAMPLE_SECONDS,
    LoadWatch,
    own_processes,
    wait_until_quiet,
)


def _peak_of(info: object) -> int:
    """Return the peak memory of one process from its memory info.

    Parameters
    ----------
    info : object
        ``psutil.Process.memory_info()`` of the process.

    Returns
    -------
    int
        ``peak_wset`` where psutil reports it, otherwise ``rss``, in bytes.
    """
    return int(getattr(info, "peak_wset", info.rss))


def measure(
    command: Sequence[str], interval: float = 0.1, *, wait_quiet: bool = False
) -> dict[str, object]:
    """Run ``command`` and sample the memory of its process tree.

    Parameters
    ----------
    command : Sequence[str]
        The command and its arguments.
    interval : float
        Seconds between two samples.
    wait_quiet : bool
        Wait until the machine is quiet first, and record its load.

    Returns
    -------
    dict[str, object]
        ``returncode``, ``seconds``, ``peak_bytes`` (sum of the peaks of the
        processes), ``max_rss_sum_bytes``, ``samples``, ``metric``, and the
        peak of each process in ``processes``; with ``wait_quiet``, ``load``
        (``before`` and ``during``, from ``LoadWatch.summary``, and the
        ``other_heavy`` processes seen while it ran).
    """
    watch = LoadWatch(own=own_processes())
    before = wait_until_quiet(watch) if wait_quiet else None
    if wait_quiet:
        watch.start()
    next_load = time.perf_counter() + SAMPLE_SECONDS
    start = time.perf_counter()
    child = subprocess.Popen(list(command))
    root = psutil.Process(child.pid)
    peaks: dict[int, int] = {}
    names: dict[int, str] = {}
    max_rss_sum = 0
    samples = 0
    while child.poll() is None:
        try:
            processes = [root, *root.children(recursive=True)]
        except psutil.Error:
            processes = [root]
        rss_sum = 0
        for process in processes:
            try:
                info = process.memory_info()
                name = process.name()
            except psutil.Error:
                continue
            peaks[process.pid] = max(peaks.get(process.pid, 0), _peak_of(info))
            names[process.pid] = name
            rss_sum += info.rss
        max_rss_sum = max(max_rss_sum, rss_sum)
        samples += 1
        if wait_quiet and time.perf_counter() >= next_load:
            watch.own.update(process.pid for process in processes)
            watch.sample()
            watch.other_heavy()
            next_load += SAMPLE_SECONDS
        time.sleep(interval)
    watch.stop()
    load = (
        {
            "before": before.summary(),
            "during": watch.summary(),
            "other_heavy": sorted(watch.heavy.values()),
        }
        if before is not None
        else None
    )
    return {
        "command": list(command),
        "returncode": child.returncode,
        "seconds": time.perf_counter() - start,
        "metric": "peak_wset" if hasattr(psutil.Process().memory_info(), "peak_wset") else "rss",
        "peak_bytes": sum(peaks.values()),
        "max_rss_sum_bytes": max_rss_sum,
        "samples": samples,
        "processes": [
            {"pid": pid, "name": names[pid], "peak_bytes": peak}
            for pid, peak in peaks.items()
        ],
        "load": load,
    }


def main(argv: Sequence[str] | None = None) -> int:
    """Measure a command given after ``--``.

    Parameters
    ----------
    argv : Sequence[str] | None
        Command-line arguments; ``None`` reads ``sys.argv``.

    Returns
    -------
    int
        The exit status of the measured command.
    """
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, help="JSON file to write the result to")
    parser.add_argument("--interval", type=float, default=0.1)
    parser.add_argument(
        "--wait-quiet",
        action="store_true",
        help="wait until the machine is quiet first, and record its load",
    )
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not command:
        parser.error("give the command to measure after --")
    record = measure(command, args.interval, wait_quiet=args.wait_quiet)
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(record, indent=2))
    print(
        f"peak {record['peak_bytes'] / 2**30:.2f} GiB "
        f"(max rss sum {record['max_rss_sum_bytes'] / 2**30:.2f} GiB), "
        f"{record['seconds']:.1f} s, exit {record['returncode']}"
    )
    return int(record["returncode"])


if __name__ == "__main__":
    sys.exit(main())

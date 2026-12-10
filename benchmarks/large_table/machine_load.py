"""Watch the load of the machine before and during a measurement (Issue #73).

``process_tree --wait-quiet`` uses it: before the measured command starts, it
waits until the CPU of the whole machine is below ``QUIET_CPU_PERCENT`` for
``QUIET_SECONDS`` in a row with no other heavy process (``HEAVY_MARKS``), and
keeps those seconds as the load before; while the command runs, it samples
the load every second and notes every other heavy process it sees.

- CPU: ``psutil.cpu_percent()`` of the whole machine over each second.
- Disk: the bytes read and written per second over all disks
  (``psutil.disk_io_counters()``), and the usage: ``100 - % Idle Time`` of
  all physical disks, read every second by ``typeperf`` (Windows; psutil
  gives no busy time there). Without ``typeperf`` the usage is not recorded.

psutil is only added with ``uv run --with psutil`` to run ``process_tree``.
"""

import shutil
import statistics
import subprocess
import threading
import time
from dataclasses import dataclass, field

import psutil

HEAVY_MARKS = ("pytest", "playwright", "chrome-headless", "headless_shell", "benchmarks.large_table")
"""Parts of a command line that make a process another heavy process."""

LIGHT_NAMES = ("orca", "orca.exe")
"""Names of processes never counted as heavy: the CLI of the agents' IDE,
whose messages may quote such command lines."""

QUIET_CPU_PERCENT = 25.0
"""CPU of the whole machine under which it counts as quiet."""

QUIET_SECONDS = 20
"""Seconds in a row the machine must be quiet before a measurement."""

SAMPLE_SECONDS = 1.0
"""Seconds between two samples of the load."""

DISK_IDLE_COUNTER = r"\PhysicalDisk(_Total)\% Idle Time"
"""Counter of ``typeperf`` whose complement is the usage of the disks."""


@dataclass
class _Sample:
    """The load of the machine over one interval."""

    cpu_percent: float
    read_mib_s: float
    write_mib_s: float


class _DiskUsage:
    """The usage of the disks every second, read from ``typeperf`` in a thread."""

    def __init__(self) -> None:
        self.percents: list[float] = []
        self._process: subprocess.Popen[str] | None = None
        command = shutil.which("typeperf")
        if command is None:
            return
        self._process = subprocess.Popen(
            [command, DISK_IDLE_COUNTER, "-si", "1"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            errors="replace",
        )
        threading.Thread(target=self._follow, daemon=True).start()

    def _follow(self) -> None:
        """Add ``100 - idle`` for each line of values ``typeperf`` writes."""
        if self._process is None or self._process.stdout is None:
            return
        for line in self._process.stdout:
            parts = line.strip().strip('"').split('","')
            if len(parts) != 2:
                continue
            try:
                idle = float(parts[1])
            except ValueError:
                continue
            self.percents.append(max(0.0, 100.0 - idle))

    def stop(self) -> None:
        """Stop ``typeperf``."""
        if self._process is not None and self._process.poll() is None:
            self._process.terminate()
            self._process.wait()


@dataclass
class LoadWatch:
    """Samples of the load and the other heavy processes seen.

    Parameters
    ----------
    own : set[int]
        Processes that are not other heavy processes: this one, its parents,
        and the measured command's tree (added as it grows).
    """

    own: set[int]
    samples: list[_Sample] = field(default_factory=list)
    heavy: dict[int, str] = field(default_factory=dict)
    _last: tuple[float, object] | None = None
    _disk: _DiskUsage | None = None

    def start(self) -> None:
        """Start the samples (the first ``sample`` measures from here) and ``typeperf``."""
        psutil.cpu_percent()
        self._last = (time.perf_counter(), psutil.disk_io_counters())
        self._disk = _DiskUsage()

    def stop(self) -> None:
        """Stop ``typeperf``; the samples are kept."""
        if self._disk is not None:
            self._disk.stop()

    def sample(self) -> _Sample:
        """Add the load since the last sample (or ``start``) and return it.

        Returns
        -------
        _Sample
            CPU and disk bytes per second over the interval.
        """
        now, disks = time.perf_counter(), psutil.disk_io_counters()
        if self._last is None:
            raise RuntimeError("call start first")
        then, before = self._last
        seconds = max(now - then, 1e-9)
        sample = _Sample(
            cpu_percent=psutil.cpu_percent(),
            read_mib_s=(disks.read_bytes - before.read_bytes) / 2**20 / seconds,
            write_mib_s=(disks.write_bytes - before.write_bytes) / 2**20 / seconds,
        )
        self._last = (now, disks)
        self.samples.append(sample)
        return sample

    def other_heavy(self) -> dict[int, str]:
        """Return the other heavy processes running now, and note them.

        Returns
        -------
        dict[int, str]
            Command line by process ID.
        """
        found = {}
        for process in psutil.process_iter(["cmdline", "name"]):
            if process.pid in self.own or (process.info["name"] or "").lower() in LIGHT_NAMES:
                continue
            command = " ".join(process.info["cmdline"] or [])
            if any(mark in command for mark in HEAVY_MARKS):
                found[process.pid] = command
        self.heavy.update(found)
        return found

    def summary(self) -> dict[str, object]:
        """Return the mean and the largest of each value of the samples.

        Returns
        -------
        dict[str, object]
            ``samples``, and ``<value>_mean`` and ``<value>_max`` for the CPU,
            the disk reads and writes, and the disk usage (``None`` without
            ``typeperf``).
        """
        record: dict[str, object] = {"samples": len(self.samples)}
        for name in ("cpu_percent", "read_mib_s", "write_mib_s"):
            values = [getattr(sample, name) for sample in self.samples] or [0.0]
            record[f"{name}_mean"] = statistics.fmean(values)
            record[f"{name}_max"] = max(values)
        usage = list(self._disk.percents) if self._disk is not None else []
        record["disk_percent_mean"] = statistics.fmean(usage) if usage else None
        record["disk_percent_max"] = max(usage) if usage else None
        return record


def own_processes() -> set[int]:
    """Return this process and its parents (the runner of the measurements).

    Returns
    -------
    set[int]
        Their process IDs.
    """
    me = psutil.Process()
    return {me.pid, *(parent.pid for parent in me.parents())}


def wait_until_quiet(watch: LoadWatch) -> LoadWatch:
    """Wait until the machine is quiet, and return the load of those seconds.

    Parameters
    ----------
    watch : LoadWatch
        Gives the processes that are not other heavy processes.

    Returns
    -------
    LoadWatch
        A new watch with the samples of the ``QUIET_SECONDS`` quiet seconds
        (the load before the measurement), with ``typeperf`` stopped.
    """
    waited = time.perf_counter()
    quiet = LoadWatch(own=watch.own)
    quiet.start()
    while len(quiet.samples) < QUIET_SECONDS:
        time.sleep(SAMPLE_SECONDS)
        sample = quiet.sample()
        others = quiet.other_heavy()
        if sample.cpu_percent >= QUIET_CPU_PERCENT or others:
            quiet.stop()
            quiet = LoadWatch(own=watch.own)
            quiet.start()
            if time.perf_counter() - waited >= 60:
                waited = time.perf_counter()
                print(
                    f"waiting for a quiet machine: cpu {sample.cpu_percent:.0f}%, "
                    f"{len(others)} other heavy processes",
                    flush=True,
                )
    quiet.stop()
    return quiet

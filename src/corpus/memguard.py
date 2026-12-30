"""Run a command and stop it when its processes use too much memory or stall.

The figure watched is each process's *footprint*: what it holds in RAM, plus
what the system has compressed or swapped out, plus (macOS) its graphics
memory. Resident size (`ps -o rss`) must not be used for this. It falls as a
process is swapped out, so it is lowest exactly when memory has run out: a
marker worker with a footprint of 13 GB showed an RSS of 80 MB (2026-12-27),
and guards that compared RSS with a limit never fired. Free swap is no better,
because macOS adds swap files as they fill.

The numbers come from the kernel in bytes (libproc on macOS, /proc on Linux),
not from the text of a command, whose units change with the size. On another
system nothing can be measured: `supported()` is False and `run` only runs.
"""
from __future__ import annotations

import ctypes
import os
import signal
import subprocess
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path

GB = 1024 ** 3


@dataclass
class Usage:
    footprint: int  # bytes
    cpu: float      # seconds of processor time so far


class _RUsage(ctypes.Structure):  # struct rusage_info_v2, <sys/resource.h>
    _fields_ = [("uuid", ctypes.c_uint8 * 16)] + [(n, ctypes.c_uint64) for n in (
        "user_time", "system_time", "pkg_idle_wkups", "interrupt_wkups", "pageins",
        "wired_size", "resident_size", "phys_footprint", "start_abstime", "exit_abstime",
        "child_user", "child_system", "child_pkg_idle", "child_interrupt",
        "child_pageins", "child_elapsed", "disk_read", "disk_written")]


class _Timebase(ctypes.Structure):
    _fields_ = [("numer", ctypes.c_uint32), ("denom", ctypes.c_uint32)]


_libproc = None
_tick = 0.0


def _usage_macos(pid: int) -> Usage | None:
    global _libproc, _tick
    if _libproc is None:
        tb = _Timebase()
        ctypes.CDLL("/usr/lib/libSystem.B.dylib").mach_timebase_info(ctypes.byref(tb))
        _tick = tb.numer / tb.denom / 1e9
        _libproc = ctypes.CDLL("/usr/lib/libproc.dylib")
    info = _RUsage()
    if _libproc.proc_pid_rusage(pid, 2, ctypes.byref(info)) != 0:
        return None
    return Usage(info.phys_footprint, (info.user_time + info.system_time) * _tick)


def _usage_linux(pid: int) -> Usage | None:
    try:
        kb = sum(int(line.split()[1]) for line in Path(f"/proc/{pid}/status").read_text().splitlines()
                 if line.startswith(("VmRSS:", "VmSwap:")))
        fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
    except (OSError, ValueError, IndexError):
        return None
    return Usage(kb * 1024, (int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK"))


def supported() -> bool:
    return sys.platform == "darwin" or sys.platform.startswith("linux")


def usage(pid: int) -> Usage | None:
    """The process's footprint and processor time; None if it is gone or cannot be read."""
    if sys.platform == "darwin":
        return _usage_macos(pid)
    if sys.platform.startswith("linux"):
        return _usage_linux(pid)
    return None


def total_memory() -> int:
    """The machine's RAM in bytes."""
    if sys.platform == "darwin":
        return int(subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True).stdout)
    return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")


def group_pids(pgid: int) -> list[int]:
    """Every process of the group: marker's workers stay in it when their parent dies."""
    out = subprocess.run(["ps", "-axo", "pid=,pgid="], capture_output=True, text=True).stdout
    return [int(p) for p, g in (line.split() for line in out.splitlines()) if int(g) == pgid]


@dataclass
class Result:
    returncode: int
    stopped: str = ""  # why the guard stopped the run; "" if it did not
    peak: int = 0      # largest total footprint seen, bytes


def run(cmd: list[str], *, env: dict | None = None, limit: int | None = None,
        stall_seconds: float = 600, stall_share: float = 0.02, every: float = 3,
        on_output=None) -> Result:
    """Run cmd in its own process group, its output passed to on_output(bytes).

    Stops the whole group when its total footprint is over `limit` bytes in two
    readings in a row, or when over `stall_seconds` it used less than
    `stall_share` of one processor (a run that is only swapping).
    """
    proc = subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            start_new_session=True)
    result = Result(0)
    done = threading.Event()

    def stop(why: str) -> None:
        result.stopped = why
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass

    def watch() -> None:
        over = 0
        cpu_seen: dict[int, float] = {}
        history: deque[tuple[float, float]] = deque()
        while not done.wait(every):
            readings = {p: u for p in group_pids(proc.pid) if (u := usage(p))}
            if not readings:
                continue
            total = sum(u.footprint for u in readings.values())
            result.peak = max(result.peak, total)
            over = over + 1 if limit and total > limit else 0
            if over >= 2:
                return stop(f"memory: footprint {total / GB:.1f} GB, limit {limit / GB:.1f} GB")
            for p, u in readings.items():
                cpu_seen[p] = u.cpu  # kept after a process ends, so the sum never falls
            now = time.monotonic()
            history.append((now, sum(cpu_seen.values())))
            while len(history) > 1 and history[1][0] <= now - stall_seconds:
                history.popleft()
            span = now - history[0][0]
            if span >= stall_seconds and history[-1][1] - history[0][1] < stall_share * span:
                return stop(f"stalled: {history[-1][1] - history[0][1]:.0f} s of processor time "
                            f"in {span / 60:.0f} min (footprint {total / GB:.1f} GB)")

    # The group is not ours, so a signal sent to us does not reach it: turn a
    # polite stop into an exception, and the `finally` below stops the group.
    def on_signal(signum, _frame):
        raise SystemExit(128 + signum)

    previous = {}
    if threading.current_thread() is threading.main_thread():
        previous = {s: signal.signal(s, on_signal) for s in (signal.SIGTERM, signal.SIGHUP)}
    watcher = threading.Thread(target=watch, daemon=True)
    if supported():
        watcher.start()
    finished = False
    try:
        for chunk in iter(lambda: proc.stdout.read1(4096), b""):
            if on_output:
                on_output(chunk)
        result.returncode = proc.wait()
        finished = True
    finally:
        done.set()
        proc.stdout.close()
        if not finished:  # interrupted: leave no worker behind
            stop("interrupted")
            proc.wait()
        if watcher.ident:
            watcher.join()
        for s, handler in previous.items():
            signal.signal(s, handler)
    return result

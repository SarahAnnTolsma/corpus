"""The memory guard must fire: these tests run real processes over its limits."""
import sys
import time

import pytest

from corpus import memguard

pytestmark = pytest.mark.skipif(not memguard.supported(), reason="no footprint on this system")
MB = 1024 ** 2
# Random bytes: zeroed pages would compress to nothing.
HOLD = "import os,time; b=os.urandom({mb}*1024*1024); print('held',flush=True); time.sleep({s})"


def python(code):
    return [sys.executable, "-c", code]


def test_usage_reads_bytes_and_seconds():
    import os
    t = time.process_time()
    while time.process_time() - t < 0.3:
        pass
    u = memguard.usage(os.getpid())
    assert 5 * MB < u.footprint < 20 * memguard.GB
    assert abs(u.cpu - time.process_time()) < 1.0


def test_stops_a_run_over_the_limit():
    t = time.monotonic()
    r = memguard.run(python(HOLD.format(mb=300, s=60)), limit=150 * MB, every=0.2)
    assert r.stopped.startswith("memory") and r.returncode != 0 and r.peak > 150 * MB
    assert time.monotonic() - t < 30


def test_counts_and_stops_a_grandchild():
    """marker's worker is a grandchild, and outlives its parent when only that is killed."""
    inner = HOLD.format(mb=300, s=60)
    code = f"import subprocess,sys; p=subprocess.Popen([sys.executable,'-c',{inner!r}]); print(p.pid,flush=True); p.wait()"
    out = []
    r = memguard.run(python(code), limit=200 * MB, every=0.2, on_output=out.append)
    assert r.stopped.startswith("memory")
    pid = int(b"".join(out).split()[0])
    deadline = time.monotonic() + 5
    while memguard.usage(pid) and time.monotonic() < deadline:
        time.sleep(0.1)
    assert memguard.usage(pid) is None or memguard.usage(pid).footprint == 0


def test_stops_a_stalled_run():
    r = memguard.run(python("import time; time.sleep(60)"), stall_seconds=2, every=0.2)
    assert r.stopped.startswith("stalled")


def test_leaves_a_working_run_alone():
    out = []
    busy = "import time\nt=time.time()\nwhile time.time()-t<4: pass\nprint('done')"
    r = memguard.run(python(busy), limit=2 * memguard.GB, stall_seconds=2, every=0.2, on_output=out.append)
    assert (r.returncode, r.stopped) == (0, "") and b"done" in b"".join(out)


def test_a_terminated_caller_leaves_no_process():
    """Stopping the script that called run() must stop the guarded command too."""
    import signal
    import subprocess
    inner = "import os,time; print(os.getpid(),flush=True); time.sleep(60)"
    code = ("import sys; from corpus import memguard; "
            f"memguard.run([sys.executable,'-c',{inner!r}], on_output=lambda b: print(b.decode(),end='',flush=True))")
    p = subprocess.Popen(python(code), stdout=subprocess.PIPE)
    pid = int(p.stdout.readline())
    assert memguard.usage(pid)
    p.send_signal(signal.SIGTERM)
    assert p.wait(timeout=15) == 128 + signal.SIGTERM
    p.stdout.close()
    u = memguard.usage(pid)
    assert u is None or u.footprint == 0

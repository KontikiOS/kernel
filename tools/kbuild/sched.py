# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors
"""Global build budget inside kbuild: max 2 concurrent builds, thread tokens <= TOTAL.

Replaces the external /tmp/opencode/kernel-build-slot-* wrappers: the slot is taken
per build task (not per batch), released on process death by the OS flock, and every
compilation path (build.py, testenv dtc) goes through here so -j cannot bypass it.
Override for tests/benchmarks of the accounting itself: KONTIKI_SCHED_DIR, and
KONTIKI_NO_SCHED=1 only for measuring raw -j scaling outside this scheduler.
"""
import fcntl
import os
import time
from pathlib import Path

# Measured optimum on the Endbook (BUILD_PERFORMANCE_REPORT.md): solo -j6 beat
# -j4/-j8 (235.8s vs 311.8/295.6; -j8 throttled at 86C), pairs split the budget.
TOTAL_THREADS = int(os.environ.get('KONTIKI_BUILD_THREADS', '6'))
MAX_BUILDS = int(os.environ.get('KONTIKI_BUILD_SLOTS', '2'))
TIMEOUT_SEC = float(os.environ.get('KONTIKI_BUILD_WAIT_SEC', '3600'))


def sched_dir():
    d = Path(os.environ.get('KONTIKI_SCHED_DIR', '/tmp/opencode/kontiki-build-sched'))
    d.mkdir(parents=True, exist_ok=True)
    return d


class SchedError(Exception):
    pass


class Slot:
    """One build slot + up to `requested` thread tokens. Effective jobs land in .jobs."""

    def __init__(self, requested=None, timeout=None):
        try:
            self.requested = int(requested) if requested else TOTAL_THREADS
        except ValueError:
            self.requested = TOTAL_THREADS
        self.requested = max(1, min(self.requested, TOTAL_THREADS))
        self.timeout = TIMEOUT_SEC if timeout is None else timeout
        self.jobs = self.requested
        self.wait_seconds = 0.0
        self._fds = []

    def _try(self, rivals):
        held = []
        for f in rivals:
            fd = open(f, 'w')
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                fd.close()
                for h in held:
                    h.close()
                return None
            held.append(fd)
        return held

    def __enter__(self):
        if os.environ.get('KONTIKI_NO_SCHED') == '1':
            return self
        d = sched_dir()
        slots = [d / f'slot-{i}.lock' for i in range(1, MAX_BUILDS + 1)]
        tokens = [d / f'token-{i}.lock' for i in range(1, TOTAL_THREADS + 1)]
        t0 = time.time()
        while True:
            # first free slot, then as many tokens as possible (>=1 required)
            got_slot = None
            for s in slots:
                fd = open(s, 'w')
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    got_slot = fd
                    break
                except BlockingIOError:
                    fd.close()
            if got_slot is not None:
                held = [got_slot]
                for t in tokens:
                    if len(held) - 1 >= self.requested:
                        break
                    fd = open(t, 'w')
                    try:
                        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        held.append(fd)
                    except BlockingIOError:
                        fd.close()
                if len(held) > 1:
                    self._fds = held
                    self.jobs = len(held) - 1
                    self.wait_seconds = round(time.time() - t0, 1)
                    return self
                for h in held:
                    h.close()
            if time.time() - t0 > self.timeout:
                raise SchedError(f'no build slot within {self.timeout:.0f}s '
                                 f'(max {MAX_BUILDS} builds / {TOTAL_THREADS} threads)')
            time.sleep(0.5)

    def __exit__(self, * exc):
        for fd in self._fds:
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            except OSError:
                pass
            fd.close()
        self._fds = []
        return False


def acquire(requested=None, timeout=None):
    return Slot(requested, timeout)

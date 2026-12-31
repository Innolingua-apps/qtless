"""Jobs: progress, cancellation and timeouts for long simulations.

Engines call `checkpoint(done, total)` between gates. Outside a job that is one thread-local
lookup. Inside `Job.run`, it reports progress (at most every `min_interval` seconds), and
raises `Cancelled` once `cancel()` was called or `TimedOut` past the deadline. The engine's
arrays are then dropped, and `run` returns CuPy's cached blocks to the device, so a cancelled
run frees its memory.

GPU work is asynchronous: without a limit, Python queues every gate within seconds and a
cancel then waits for the whole queue (55 s for a 30-qubit, 2,300-block cuStateVec run).
So each checkpoint inside a job records a CUDA event and waits on the one `QUEUE_DEPTH`
checkpoints back: the GPU stays busy while the work left after a cancel stays a few gates.
"""
from __future__ import annotations

import collections
import sys
import threading
import time
from contextvars import ContextVar
from dataclasses import dataclass, field


@dataclass
class JobControl:
    """A running job's flag and cancel, for an in-process caller (the agent loop)."""
    cancel: threading.Event = field(default_factory=threading.Event)
    running: bool = False


job_control: ContextVar[JobControl | None] = ContextVar("qtless_job_control", default=None)


QUEUE_DEPTH = 8


class GPULock:
    """One simulation at a time on this machine: a thread lock for this process, and an
    exclusive `flock` on a file for the others (qtless-server and qtless-mcp run apart and
    share one GPU; each sizes its plan as if alone). The file is `$QTLESS_GPU_LOCK`, else
    `gpu.lock` in the store's home; the kernel frees the flock when its holder exits, however
    it exits. Same interface as threading.Lock's acquire/release."""

    POLL = 0.02

    def __init__(self):
        self._thread = threading.Lock()
        self._fd = None

    @staticmethod
    def path():
        import os
        from pathlib import Path

        env = os.environ.get("QTLESS_GPU_LOCK")
        if env:
            return Path(env)
        from .store import default_home
        return default_home() / "gpu.lock"

    def acquire(self, blocking: bool = True, timeout: float = -1) -> bool:
        deadline = None if timeout is None or timeout < 0 else time.monotonic() + timeout
        if not (self._thread.acquire(blocking, timeout if blocking else -1)):
            return False
        try:
            if self._lock_file(blocking, deadline):
                return True
        except BaseException:
            self._thread.release()
            raise
        self._thread.release()
        return False

    def _lock_file(self, blocking, deadline) -> bool:
        try:
            import fcntl
        except ImportError:  # Windows has no flock: the thread lock alone serialises this process
            return True
        import os

        path = self.path()
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                self._fd = fd
                return True
            except BlockingIOError:
                if not blocking or (deadline is not None and time.monotonic() >= deadline):
                    os.close(fd)
                    return False
                time.sleep(self.POLL)

    def release(self):
        import os

        fd, self._fd = self._fd, None
        if fd is not None:
            os.close(fd)  # closing drops the flock
        self._thread.release()

    def locked(self) -> bool:
        return self._thread.locked()

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, *exc):
        self.release()


GPU = GPULock()  # one simulation at a time: they share the GPU, within this process and across processes

_local = threading.local()


class Cancelled(Exception):
    """The job was cancelled at a checkpoint."""


class TimedOut(Cancelled):
    """The job ran past its timeout."""


class Job:
    def __init__(self, timeout: float | None = None, on_progress=None, min_interval: float = 0.5):
        self.timeout = timeout
        self.on_progress = on_progress  # (done, total) -> None, called from the job's thread
        self.min_interval = min_interval
        self.finished = threading.Event()
        self._cancel = threading.Event()
        self._deadline = None
        self._last = 0.0
        self._events = collections.deque()
        self.progress = (None, None)  # the last checkpoint's (done, total)
        self._gpu = True
        self._start = threading.Lock()
        self._began = self._never = False  # run() has begun; run() must not begin

    def cancel(self):
        self._cancel.set()

    def wait_stopped(self):
        """After cancel(): block until run() has returned, or return at once if it has not begun,
        which it then never will. A cancel can land before the worker thread enters run(); waiting
        on `finished` then never ends and the caller's lock is never freed."""
        with self._start:
            if not self._began:
                self._never = True
                return
        self.finished.wait()

    @property
    def cancelled(self) -> bool:
        return self._cancel.is_set()

    def run(self, fn):
        """fn() with this job current on this thread."""
        with self._start:
            if self._never:
                self.finished.set()
                raise Cancelled("cancelled before it started")
            self._began = True
        self._deadline = None if self.timeout is None else time.monotonic() + self.timeout
        prev = getattr(_local, "job", None)
        _local.job = self
        stopped = None
        try:
            return fn()
        except Cancelled as e:
            # a fresh exception: the original's traceback holds the engine's frames, and with them
            # its arrays, which must be gone before the cache is freed
            stopped = type(e)(*e.args)
            stopped.run_id = getattr(e, "run_id", None)  # set when the stopped run was recorded
        finally:
            _local.job = prev
            if stopped is None:
                _free_gpu_cache()
                self.finished.set()
        import gc

        gc.collect()
        _free_gpu_cache()
        self.finished.set()
        raise stopped

    def _bound_queue(self):
        cupy = sys.modules.get("cupy") if self._gpu else None
        if cupy is None:
            return
        try:
            ev = cupy.cuda.Event(disable_timing=True)
            ev.record()
            self._events.append(ev)
            if len(self._events) > QUEUE_DEPTH:
                self._events.popleft().synchronize()
        except Exception:  # noqa: BLE001 - no usable device: nothing is queued
            self._gpu = False

    def check(self, done, total):
        if done is not None:
            self.progress = (done, total)
        self._bound_queue()
        if self._cancel.is_set():
            raise Cancelled("cancelled")
        if self._deadline is not None and time.monotonic() > self._deadline:
            raise TimedOut(f"stopped after the {self.timeout:g} s timeout")
        if self.on_progress is not None and done is not None:
            now = time.monotonic()
            if now - self._last >= self.min_interval or done == total:
                self._last = now
                self.on_progress(done, total)


def current() -> Job | None:
    """The job running on this thread, if any."""
    return getattr(_local, "job", None)


def checkpoint(done=None, total=None):
    job = getattr(_local, "job", None)
    if job is not None:
        job.check(done, total)


def _free_gpu_cache():
    cupy = sys.modules.get("cupy")
    if cupy is not None:
        try:
            cupy.get_default_memory_pool().free_all_blocks()
        except Exception:  # noqa: BLE001 - no device, or a CPU-only cupy stub
            pass

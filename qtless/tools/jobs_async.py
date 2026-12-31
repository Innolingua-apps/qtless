"""A tool's job: one simulation at a time on the GPU (across threads, event loops and processes),
run in a worker thread with progress and cancel from the MCP client or an in-process
JobControl (the agent loop)."""
from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING

import anyio

from .. import jobs
from ..jobs import JobControl, job_control

if TYPE_CHECKING:
    from mcp.server.mcpserver import Context


DEFAULT_TIMEOUT_S = 600.0


@contextlib.asynccontextmanager
async def _gpu_lock():
    """One simulation at a time on the GPU, across threads and event loops (the chat's, each
    search run's and the IDE's runs) and across processes (jobs.GPU). Polled, so a cancelled
    wait never takes it."""
    ctl = job_control.get()
    if ctl is not None:
        ctl.cancel.clear()  # a cancel asked for before this job is not for it
        ctl.running = True  # a stop or time cap cancels the wait too
    try:
        while not jobs.GPU.acquire(blocking=False):
            if ctl is not None and ctl.cancel.is_set():
                raise jobs.Cancelled("cancelled while waiting for the GPU")
            await anyio.sleep(0.05)
    except BaseException:
        if ctl is not None:
            ctl.running = False
        raise
    try:
        yield
    finally:
        jobs.GPU.release()


async def _job(ctx: Context | None, fn, timeout_s: float | None):
    """Run fn in a worker thread as a jobs.Job: serialised, with progress sent to the client.
    If the call is cancelled, the job is cancelled too and the lock is held until its thread
    has stopped and freed its memory."""
    async with _gpu_lock():
        def progress(done, total):
            if ctx is None:
                return
            try:
                anyio.from_thread.run(ctx.report_progress, float(done), float(total))
            except Exception:  # noqa: BLE001 - progress is best effort (e.g. no progress token)
                pass

        ctl = job_control.get()
        job = jobs.Job(timeout=timeout_s, on_progress=progress)
        outcome: list = []

        async def work(tg):
            try:
                outcome.append((True, await anyio.to_thread.run_sync(job.run, fn, abandon_on_cancel=True)))
            except Exception as e:  # noqa: BLE001 - re-raised below, outside the task group
                outcome.append((False, e))
            tg.cancel_scope.cancel()

        try:
            async with anyio.create_task_group() as tg:
                if ctl is not None:  # _gpu_lock cleared stale cancels; one sent since is for this job
                    ctl.running = True
                    tg.start_soon(_watch_control, ctl, job)
                await work(tg)
            ok, value = outcome[0]
            if not ok:
                raise value
            return value
        except anyio.get_cancelled_exc_class():
            job.cancel()
            with anyio.CancelScope(shield=True):
                await anyio.to_thread.run_sync(job.wait_stopped)
            raise
        finally:
            if ctl is not None:
                ctl.running = False


async def _watch_control(ctl: JobControl, job: jobs.Job):
    while not ctl.cancel.is_set():
        await anyio.sleep(0.1)
    ctl.cancel.clear()
    job.cancel()

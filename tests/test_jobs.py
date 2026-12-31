"""Jobs: progress, cancellation and timeouts reach the engines; the MCP server runs one job at a time."""
import json
import threading
import time

import anyio
import pytest

import qtless as ql
from qtless import jobs


def test_checkpoint_outside_a_job_is_free():
    jobs.checkpoint(1, 2)  # no job: nothing happens


def test_progress_cancel_and_timeout_inside_engines():
    c = ql.random_circuit(12, 20, seed=1)
    seen = []
    job = jobs.Job(on_progress=lambda d, t: seen.append((d, t)), min_interval=0)
    job.run(lambda: ql.StateVector(12, "cpu").run(c, fuse_gates=False))
    assert seen and seen[-1][0] == seen[-1][1] == len(c.ops)

    job = jobs.Job(min_interval=0)
    job.on_progress = lambda d, t: job.cancel() if d > 3 else None
    with pytest.raises(jobs.Cancelled):
        job.run(lambda: ql.StateVector(12, "cpu").run(c))
    assert job.finished.is_set()

    with pytest.raises(jobs.TimedOut):
        jobs.Job(timeout=0.0).run(lambda: ql.simulate(c, "Z0", device="cpu", method="mps"))


@pytest.mark.parametrize("method", ["statevector", "mps", "pauliprop"])
def test_every_engine_checks_in(method):
    calls = []
    job = jobs.Job(on_progress=lambda d, t: calls.append(d), min_interval=0)
    job.run(lambda: ql.simulate(ql.random_circuit(8, 4, seed=2), "Z0", device="cpu", method=method))
    assert len(calls) > 3


# -- MCP --------------------------------------------------------------------------------
mcp = pytest.importorskip("mcp")
from qtless import qasm  # noqa: E402


def _tool(name, args):
    from qtless.mcp_server import server

    return server.call_tool(name, args)


def test_two_concurrent_runs_serialise(monkeypatch):
    import qtless.tools.sim as ms  # the run tool and its simulate

    spans, real = [], ms.simulate

    def slow(*a, **k):
        t0 = time.perf_counter()
        time.sleep(0.3)
        out = real(*a, **k)
        spans.append((t0, time.perf_counter(), threading.get_ident()))
        return out

    monkeypatch.setattr(ms, "simulate", slow)
    src = qasm.dumps(ql.random_circuit(4, 2, seed=1))

    async def go():
        async with anyio.create_task_group() as tg:
            for _ in range(2):
                tg.start_soon(_tool, "run", {"circuit": src, "observable": "Z0", "device": "cpu"})

    anyio.run(go)
    (a0, a1, _), (b0, b1, _) = sorted(spans)
    assert a1 <= b0  # the second started only after the first finished


def test_timeout_is_a_coded_error():
    from mcp.server.mcpserver.exceptions import ToolError

    src = qasm.dumps(ql.random_circuit(20, 30, seed=1))
    with pytest.raises(ToolError, match=r"\[timed_out\].*\nNext: .*timeout_s"):
        anyio.run(_tool, "run", {"circuit": src, "observable": "Z0", "device": "cpu", "method": "statevector",
                                 "timeout_s": 0.01})


@pytest.mark.slow
@pytest.mark.gpu
def test_cancelled_30_qubit_run_frees_its_memory():
    import cupy

    pool = cupy.get_default_memory_pool()
    src = qasm.dumps(ql.random_circuit(30, 400, seed=1))

    async def go():
        with anyio.move_on_after(3):  # cancel the call mid-run
            await _tool("run", {"circuit": src, "observable": "Z0", "device": "gpu", "method": "statevector"})
        return pool.total_bytes()

    t = time.perf_counter()
    held = anyio.run(go)
    assert time.perf_counter() - t < 30  # stopped at a checkpoint, not at the end
    assert held < 2**30 and pool.used_bytes() == 0  # the 8 GiB state is gone
    out = anyio.run(_tool, "run", {"circuit": qasm.dumps(ql.random_circuit(3, 2, seed=1)), "observable": "Z0",
                                   "device": "cpu"})
    assert not out.is_error  # the lock was released
    json.loads(out.content[0].text)


def test_a_job_cancelled_before_its_thread_starts_frees_the_gpu_lock():
    """A cancel that lands before job.run began used to wait for a run that never comes,
    holding jobs.GPU forever: the next simulation in the process then hung."""
    import threading

    import anyio

    from qtless import jobs, tools

    async def go():
        with anyio.move_on_after(0):  # cancelled at the first checkpoint, before the thread runs
            await tools.jobs_async._job(None, lambda: 1, None)

    t = threading.Thread(target=anyio.run, args=(go,), daemon=True)
    t.start()
    t.join(5)
    assert not t.is_alive(), "the cancelled job is still waiting for a run that never started"
    assert jobs.GPU.acquire(timeout=1)
    jobs.GPU.release()


def test_a_run_that_was_given_up_before_it_began_does_not_start():
    job = jobs.Job()
    job.cancel()
    job.wait_stopped()  # returns at once: run() has not begun
    ran = []
    with pytest.raises(jobs.Cancelled, match="before it started"):
        job.run(lambda: ran.append(1))
    assert ran == [] and job.finished.is_set()


def test_the_gpu_lock_holds_across_processes(tmp_path, monkeypatch):
    """qtless-server and qtless-mcp are two processes on one GPU: a run in one must wait
    for a run in the other, or both size their plans as if alone and over-commit its memory."""
    import subprocess
    import sys

    from qtless import jobs

    monkeypatch.setenv("QTLESS_GPU_LOCK", str(tmp_path / "gpu.lock"))
    holder = subprocess.Popen(
        [sys.executable, "-c", "import sys, time\nfrom qtless import jobs\njobs.GPU.acquire()\n"
                               "print('held', flush=True)\nsys.stdin.readline()\njobs.GPU.release()\n"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        assert holder.stdout.readline().strip() == "held"
        assert not jobs.GPU.acquire(timeout=0.3)
        assert not jobs.GPU.acquire(blocking=False)
        holder.stdin.write("\n")
        holder.stdin.flush()
        assert jobs.GPU.acquire(timeout=10)
        jobs.GPU.release()
    finally:
        holder.kill()
        holder.wait()


def test_the_gpu_lock_is_free_again_when_its_holder_dies(tmp_path, monkeypatch):
    import subprocess
    import sys

    from qtless import jobs

    monkeypatch.setenv("QTLESS_GPU_LOCK", str(tmp_path / "gpu.lock"))
    holder = subprocess.Popen([sys.executable, "-c", "from qtless import jobs\njobs.GPU.acquire()\n"
                                                     "print('held', flush=True)\nimport time\ntime.sleep(60)\n"],
                              stdout=subprocess.PIPE, text=True)
    assert holder.stdout.readline().strip() == "held"
    holder.kill()
    holder.wait()
    assert jobs.GPU.acquire(timeout=5)
    jobs.GPU.release()

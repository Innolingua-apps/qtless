"""Memory budgets: unified-memory detection, OS and cgroup limits (no GPU needed)."""
import ctypes
import sys
from types import SimpleNamespace

import pytest

from qtless import device
from qtless.device import _is_unified, available_memory, get_device

GiB = 2**30


def fake_cupy(free_gib, integrated):
    props = {"name": b"Fake GPU", "integrated": integrated, "pageableMemoryAccess": 1}
    runtime = SimpleNamespace(memGetInfo=lambda: (free_gib * GiB, 128 * GiB),
                              getDeviceProperties=lambda i: props)
    return SimpleNamespace(cuda=SimpleNamespace(runtime=runtime))


@pytest.mark.parametrize("integrated, unified", [(1, True), (0, False)])
def test_unified_flag_from_props(monkeypatch, integrated, unified):
    monkeypatch.setitem(sys.modules, "cupy", fake_cupy(2, integrated))
    monkeypatch.delenv("QTLESS_DEVICE", raising=False)
    d = get_device("gpu")
    assert d.is_gpu and d.unified is unified


def test_pageable_access_alone_is_not_unified():
    # discrete cards under HMM report pageableMemoryAccess too
    assert not _is_unified({"integrated": 0, "pageableMemoryAccess": 1})


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return str(path)


@pytest.fixture
def proc(tmp_path):
    meminfo = write(tmp_path / "meminfo", "MemTotal: 131072000 kB\nMemAvailable:   57671680 kB\n")
    return tmp_path, meminfo  # MemAvailable = 55 GiB


def test_no_cgroup(proc):
    root, meminfo = proc
    b, src = available_memory(meminfo, str(root / "missing"), str(root / "cg"))
    assert (b, src) == (55 * GiB, "MemAvailable")


def test_cgroup_v2_unlimited(proc):
    root, meminfo = proc
    sc = write(root / "self_cgroup", "0::/user.slice/app.scope\n")
    write(root / "cg/user.slice/app.scope/memory.max", "max\n")
    write(root / "cg/user.slice/memory.max", "max\n")
    assert available_memory(meminfo, sc, str(root / "cg")) == (55 * GiB, "MemAvailable")


def test_cgroup_v2_tighter_than_host(proc):
    root, meminfo = proc
    sc = write(root / "self_cgroup", "0::/user.slice/app.scope\n")
    write(root / "cg/user.slice/app.scope/memory.max", "max\n")
    write(root / "cg/user.slice/memory.max", str(20 * GiB))  # a parent slice limit applies
    write(root / "cg/user.slice/memory.current", str(4 * GiB))
    assert available_memory(meminfo, sc, str(root / "cg")) == (16 * GiB, "cgroup limit")


def test_cgroup_looser_than_host(proc):
    root, meminfo = proc
    sc = write(root / "self_cgroup", "0::/app.scope\n")
    write(root / "cg/app.scope/memory.max", str(100 * GiB))
    write(root / "cg/app.scope/memory.current", str(1 * GiB))
    assert available_memory(meminfo, sc, str(root / "cg")) == (55 * GiB, "MemAvailable")


def test_cgroup_v1(proc):
    root, meminfo = proc
    sc = write(root / "self_cgroup", "4:memory:/docker/abc\n3:cpu,cpuacct:/docker/abc\n")
    write(root / "cg/memory/docker/abc/memory.limit_in_bytes", str(8 * GiB))
    write(root / "cg/memory/docker/abc/memory.usage_in_bytes", str(3 * GiB))
    assert available_memory(meminfo, sc, str(root / "cg")) == (5 * GiB, "cgroup limit")


def test_cgroup_v1_unlimited(proc):
    root, meminfo = proc
    sc = write(root / "self_cgroup", "4:memory:/\n")
    write(root / "cg/memory/memory.limit_in_bytes", "9223372036854771712")
    assert available_memory(meminfo, sc, str(root / "cg"))[1] == "MemAvailable"


def test_no_proc_falls_back(tmp_path):
    b, src = available_memory(str(tmp_path / "none"), str(tmp_path / "none"), str(tmp_path))
    assert (src != "an assumed size") and b > 0


VM_STAT = """Mach Virtual Memory Statistics: (page size of 16384 bytes)
Pages free:                               65536.
Pages active:                            900000.
Pages inactive:                          131072.
Pages speculative:                        65536.
Pages wired down:                        200000.
"Translation faults":                1234567890.
"""


def _no_free_page_count(monkeypatch):
    def sysconf(name):
        raise ValueError("unrecognized configuration name")
    monkeypatch.setattr(device.os, "sysconf", sysconf, raising=False)


def test_macos_reads_vm_stat(monkeypatch):
    _no_free_page_count(monkeypatch)
    monkeypatch.setattr(device.sys, "platform", "darwin")
    monkeypatch.setattr(device.subprocess, "run", lambda *a, **k: SimpleNamespace(stdout=VM_STAT))
    assert device._host_memory() == (4 * GiB, "vm_stat")  # free + inactive + speculative


def test_windows_reads_global_memory_status(monkeypatch):
    _no_free_page_count(monkeypatch)

    def status(ref):
        assert ref._obj.dwLength == ctypes.sizeof(ref._obj) == 64  # Windows refuses any other size
        ref._obj.ullAvailPhys = 48 * GiB
        return 1
    monkeypatch.setattr(device.sys, "platform", "win32")
    monkeypatch.setattr(ctypes, "windll", SimpleNamespace(kernel32=SimpleNamespace(GlobalMemoryStatusEx=status)),
                        raising=False)
    assert device._host_memory() == (48 * GiB, "GlobalMemoryStatusEx")


@pytest.mark.parametrize("platform, out", [("darwin", "nonsense"), ("darwin", None), ("win32", None), ("other", None)])
def test_an_unreadable_system_falls_back_to_an_assumed_size(monkeypatch, platform, out):
    _no_free_page_count(monkeypatch)

    def run(*a, **k):
        if out is None:
            raise FileNotFoundError("vm_stat")
        return SimpleNamespace(stdout=out)
    monkeypatch.setattr(device.sys, "platform", platform)
    monkeypatch.setattr(device.subprocess, "run", run)
    monkeypatch.setattr(ctypes, "windll", SimpleNamespace(
        kernel32=SimpleNamespace(GlobalMemoryStatusEx=lambda ref: 0)), raising=False)
    assert device._host_memory() == (8 * GiB, "an assumed size")


@pytest.fixture
def gb10_like(monkeypatch):
    """A unified GPU whose memGetInfo says 2 GiB while the OS has 55 GiB available."""
    monkeypatch.setitem(sys.modules, "cupy", fake_cupy(2, 1))
    monkeypatch.setattr("qtless.device.available_memory", lambda: (55 * GiB, "MemAvailable"))
    monkeypatch.setattr("qtless.device._host_available", lambda: 55 * GiB)
    # cached and cuQuantum cannot import over the fake cupy: fix the answer, not the test order
    monkeypatch.setattr("qtless.statevector.custatevec_usable", lambda: True)
    monkeypatch.delenv("QTLESS_DEVICE", raising=False)
    monkeypatch.delenv("QTLESS_RESERVE_GB", raising=False)


def test_unified_uses_live_budget(gb10_like):
    d = get_device("auto")
    assert d.unified and d.budget_source == "MemAvailable"
    assert (d.available_bytes, d.reserve_bytes, d.memory_bytes) == (55 * GiB, 8 * GiB, 47 * GiB)
    assert d.max_statevector_qubits() == 32


def test_discrete_uses_memgetinfo(monkeypatch):
    monkeypatch.setitem(sys.modules, "cupy", fake_cupy(20, 0))
    monkeypatch.delenv("QTLESS_DEVICE", raising=False)
    d = get_device("gpu")
    assert (d.memory_bytes, d.budget_source, d.reserve_bytes) == (20 * GiB, "cudaMemGetInfo", 0)


def test_plan_31_qubits_statevector_on_unified(gb10_like):
    from qtless import make_plan, random_circuit
    assert make_plan(random_circuit(31, 20), shots=10).method == "statevector"


def test_reserve_changes_plan(gb10_like, monkeypatch):
    from qtless import make_plan, random_circuit
    c = random_circuit(32, 20)
    p = make_plan(c, shots=10)
    assert p.method == "statevector"
    assert "8.0 GB reserved for other processes" in p.explain()
    monkeypatch.setenv("QTLESS_RESERVE_GB", "30")
    p = make_plan(c, shots=10)
    assert p.method != "statevector" and "30.0 GB reserved" in p.explain()


def test_a_container_limit_is_not_reduced_by_the_reserve(gb10_like, monkeypatch):
    """Under mem_limit 20g the budget is the limit's headroom, not headroom - 8 GiB; the
    reserve still applies when the host itself is short."""
    from qtless import make_plan, random_circuit
    monkeypatch.setattr("qtless.device.available_memory", lambda: (int(19.8 * GiB), "cgroup limit"))
    monkeypatch.setattr("qtless.device._host_available", lambda: 75 * GiB)
    d = get_device("auto")
    assert (d.budget_source, d.memory_bytes, d.reserve_bytes) == ("cgroup limit", int(19.8 * GiB), 0)
    assert d.max_statevector_qubits() == 31
    assert make_plan(random_circuit(31, 20), shots=10).method == "statevector"
    monkeypatch.setattr("qtless.device._host_available", lambda: 24 * GiB)
    d = get_device("auto")
    assert (d.memory_bytes, d.reserve_bytes) == (16 * GiB, int(19.8 * GiB) - 16 * GiB)


@pytest.mark.parametrize("avail", [16, 8, 6.8, 2])
def test_the_default_reserve_leaves_a_small_machine_half(gb10_like, monkeypatch, avail):
    """A flat 8 GiB left a machine with 8 GiB or less available nothing at all."""
    b = int(avail * GiB)
    monkeypatch.setattr("qtless.device.available_memory", lambda: (b, "MemAvailable"))
    monkeypatch.setattr("qtless.device._host_available", lambda: b)
    d = get_device("cpu")
    assert (d.memory_bytes, d.reserve_bytes) == (b - b // 2, b // 2)
    assert d.max_statevector_qubits() >= 26


def test_a_small_host_leaves_a_container_half(gb10_like, monkeypatch):
    monkeypatch.setattr("qtless.device.available_memory", lambda: (5 * GiB, "cgroup limit"))
    monkeypatch.setattr("qtless.device._host_available", lambda: 6 * GiB)
    assert get_device("cpu").memory_bytes == 3 * GiB


def test_an_explicit_reserve_is_taken_as_given(gb10_like, monkeypatch):
    monkeypatch.setattr("qtless.device.available_memory", lambda: (6 * GiB, "MemAvailable"))
    monkeypatch.setenv("QTLESS_RESERVE_GB", "8")
    assert get_device("cpu").memory_bytes == 0
    monkeypatch.setenv("QTLESS_RESERVE_GB", "1")
    assert get_device("cpu").memory_bytes == 5 * GiB


@pytest.mark.parametrize("raw", ["lots", "-1"])
def test_reserve_rejects_bad_values(gb10_like, monkeypatch, raw):
    monkeypatch.setenv("QTLESS_RESERVE_GB", raw)
    with pytest.raises(ValueError, match="QTLESS_RESERVE_GB"):
        get_device("auto")


def test_explain_budget_per_source(gb10_like, monkeypatch):
    from qtless import make_plan, random_circuit
    c = random_circuit(10, 5)
    assert "available from MemAvailable" in make_plan(c, shots=1).explain()
    monkeypatch.setattr("qtless.device.available_memory", lambda: (16 * GiB, "cgroup limit"))
    assert "budget      : 16.0 GB (from cgroup limit)" in make_plan(c, shots=1).explain()  # no reserve taken
    monkeypatch.setitem(sys.modules, "cupy", fake_cupy(20, 0))
    assert "budget      : 20.0 GB (from cudaMemGetInfo)" in make_plan(c, shots=1, device="gpu").explain()


def test_explain_profile_is_hypothetical(gb10_like):
    from qtless import make_plan, random_circuit
    c = random_circuit(10, 5)
    gb10 = make_plan(c, shots=1, device="gb10").explain()
    assert "hypothetical: gb10 profile" in gb10 and "exceeds the 47.0 GB live budget" in gb10
    small = make_plan(c, shots=1, device="rtx4090").explain()
    assert "hypothetical: rtx4090 profile" in small and "exceeds" not in small

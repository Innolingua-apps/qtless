from qtless.device import get_device
from qtless.doctor import _cuda_ver, report


def test_cuda_version_format():
    assert (_cuda_ver(13020), _cuda_ver(13000), _cuda_ver(12080)) == ("13.2", "13.0", "12.8")


def test_report_lines_on_cpu():
    lines = report(get_device("cpu"))
    by_label = {line[:9].strip(): line[9:] for line in lines if line[:9].strip()}
    assert by_label["memory"] == "host memory (CPU)"
    assert "available from" in by_label["budget"]
    assert by_label["backends"].endswith("NumPy")
    assert "complex64" in by_label["limit"] and "complex128" in by_label["limit"]


def test_report_without_gpu_libraries(monkeypatch):
    import sys
    for mod in ("cupy", "cuquantum", "cuquantum.bindings"):
        monkeypatch.setitem(sys.modules, mod, None)  # import raises ImportError
    lines = report(get_device("cpu"))
    assert any(line.startswith("cupy     not usable") for line in lines)
    assert "backends NumPy" in lines


def test_cpu_default_is_22_qubits():
    from qtless.doctor import default_top
    assert default_top(get_device("cpu")) <= 22


def test_default_table_notes_max_qubits_and_stops_when_slow(monkeypatch, capsys):
    from qtless import doctor
    monkeypatch.setattr(doctor, "SLOW_RUN_S", -1.0)  # every run counts as slow
    monkeypatch.setattr(doctor, "get_device", lambda _n: get_device("cpu"))
    doctor.main([])
    out = capsys.readouterr().out
    assert "--max-qubits" in out and "stopped after 20 qubits" in out
    assert "\n    22 " not in out

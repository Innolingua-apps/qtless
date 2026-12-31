from qtless.device import get_device


def test_env_forces_cpu(monkeypatch):
    monkeypatch.setenv("QTLESS_DEVICE", "cpu")
    d = get_device("auto")
    assert d.name == "cpu" and not d.is_gpu
    assert get_device(None).name == "cpu"


def test_explicit_spec_beats_env(monkeypatch):
    monkeypatch.setenv("QTLESS_DEVICE", "cpu")
    assert get_device("rtx4090").name.startswith("rtx4090")


def test_env_unset_or_auto(monkeypatch):
    monkeypatch.delenv("QTLESS_DEVICE", raising=False)
    a = get_device("auto")
    monkeypatch.setenv("QTLESS_DEVICE", "auto")
    assert get_device("auto").name == a.name


def test_env_gpu_is_gpu_or_error(monkeypatch):
    monkeypatch.setenv("QTLESS_DEVICE", "gpu")
    try:
        d = get_device("auto")
    except RuntimeError:
        return
    assert d.is_gpu

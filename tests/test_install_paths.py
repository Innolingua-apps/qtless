"""qtless installs and runs on a machine without a GPU, uv or this checkout: pip from git or a
checkout, a CPU container, and nothing that assumes Linux or a checkout where it is not one."""
import re
import subprocess
import sys
import threading
from pathlib import Path

import qtless as ql
from qtless import jobs, provenance
from qtless.ai.fake import FakeProvider, reply
from qtless.chat import Chats

ROOT = Path(__file__).resolve().parents[1]


def test_the_gpu_lock_works_without_fcntl(monkeypatch):
    """Windows has no fcntl: the lock still serialises this process's simulations."""
    monkeypatch.setitem(sys.modules, "fcntl", None)
    lock = jobs.GPULock()
    assert lock.acquire(timeout=1)
    other = []
    t = threading.Thread(target=lambda: other.append(lock.acquire(blocking=False)))
    t.start()
    t.join()
    assert other == [False]
    lock.release()
    assert lock.acquire(timeout=1)
    lock.release()


def test_provenance_ignores_a_repository_around_site_packages(tmp_path, monkeypatch):
    """Installed into a venv inside someone's own repository, a run must not record that
    repository's commit (nor hash a uv.lock that is not qtless's)."""
    def git(*a):
        subprocess.run(["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@t", *a],
                       check=True, capture_output=True)
    git("init", "-q")
    git("commit", "-q", "--allow-empty", "-m", "theirs")
    (tmp_path / "uv.lock").write_text("theirs")
    site = tmp_path / ".venv" / "lib" / "site-packages"
    site.mkdir(parents=True)
    monkeypatch.setattr(provenance, "_REPO", site)
    monkeypatch.delenv("QTLESS_GIT_COMMIT", raising=False)
    p = provenance.collect(ql.get_device("cpu"))
    assert p["git_commit"] is None and p["git_dirty"] is None and p["uv_lock_sha256"] is None


def test_a_chat_turn_without_mcp_says_what_to_install(tmp_path, monkeypatch):
    monkeypatch.setenv("QTLESS_HOME", str(tmp_path))
    monkeypatch.setitem(sys.modules, "mcp", None)
    events = list(Chats(tmp_path, provider=FakeProvider([reply("hi")])).new("p").send("hi"))
    errors = [e["message"] for e in events if e["type"] == "error"]
    assert errors and "[no_tools]" in errors[0] and "pip install 'qtless[ai,mcp]'" in errors[0]


def _service(compose: str, name: str) -> str:
    m = re.search(rf"^  {name}:\n(.*?)(?=^  \S|^\S|\Z)", compose, re.M | re.S)
    assert m, f"no service {name}"
    return m.group(1)


def test_a_cpu_container_beside_the_gpu_one():
    cpu = (ROOT / "Dockerfile.cpu").read_text()
    assert re.search(r"^FROM python:3\.12-slim\b", cpu, re.M)
    assert "--gpus" not in cpu and "--extra gpu" not in cpu and "cuda" not in cpu.lower()
    for f in ("Dockerfile", "Dockerfile.cpu"):
        text = (ROOT / f).read_text()
        assert "-p 127.0.0.1:8000:8000" in text, f
        assert not re.search(r"-p 8000:8000", text), f"{f} publishes the port on every interface"
    compose = (ROOT / "compose.yaml").read_text()
    svc = _service(compose, "qtless-cpu")
    assert re.search(r"profiles: \[cpu\]", svc) and "dockerfile: Dockerfile.cpu" in svc
    assert "gpus" not in svc and '"127.0.0.1:8000:8000"' in svc
    assert "gpus: all" in _service(compose, "qtless")


def test_the_readme_gives_the_install_paths():
    readme = (ROOT / "README.md").read_text()
    m = re.search(r"^## Install\n(.*?)(?=^## )", readme, re.M | re.S)
    assert m, "README has no Install section"
    s = m.group(1)
    for needle in ('pip install "qtless[ai,mcp] @ git+https://github.com/Innolingua-apps/qtless"',
                   'pip install "qtless @ git+https://github.com/Innolingua-apps/qtless"',
                   'pip install -e ".[ai,mcp,test]"', "qtless-server", "qtless-doctor",
                   "docker compose up -d qtless-cpu", "Windows", "macOS"):
        assert needle in s, needle
    assert re.search(r"chat needs both `ai` and `mcp`", s)


def test_ci_installs_and_runs_on_linux_macos_and_windows():
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text()
    m = re.search(r"^  install:\n(.*?)(?=^  \S|\Z)", ci, re.M | re.S)
    assert m, "ci.yml has no install job"
    job = m.group(1)
    for needle in ("ubuntu-latest", "macos-latest", "windows-latest", "pip install .[ai,mcp]",
                   "qtless-doctor", "examples/quickstart.py"):
        assert needle in job, needle

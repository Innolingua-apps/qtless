"""The README is a short front page: what qtless is, how to install and start it, the tools, and
links into docs/ for the rest. The tool lists come from the registry, and nothing the long README
used to say is lost: each topic lives on in a docs/ page."""
import importlib.util
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
README = (ROOT / "README.md").read_text()


def _readme_tools():
    spec = importlib.util.spec_from_file_location("readme_tools", ROOT / "scripts" / "readme_tools.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_readme_is_a_front_page():
    assert len(README.splitlines()) <= 170
    assert re.search(r"^import qtless as ql$", README, re.M)
    first = README.split("```python", 1)[1].split("```", 1)[0]
    assert "rtx4090" not in first and "ql.simulate(" in first
    assert "docs/web-app.png" in README and (ROOT / "docs" / "web-app.png").is_file()
    assert "bench/bench.py" in README.split('## What "on par', 1)[1].split("\n## ", 1)[0]


def test_stale_text_is_gone():
    for stale in ("forks the CLI", "schema 8", "\n## Run\n", "as qf", "qf."):
        assert stale not in README, stale


def test_every_docs_link_resolves():
    links = re.findall(r"\]\(https://github\.com/Innolingua-apps/qtless/blob/main/(docs/[^)#\s]+)", README)
    assert {"docs/ai.md", "docs/deploy.md", "docs/hardware.md", "docs/mcp.md", "docs/python.md"} <= set(links)
    missing = [p for p in links if not (ROOT / p).exists()]
    assert not missing, missing


def test_the_tool_lists_follow_the_registry():
    from qtless.tools import registry

    rt = _readme_tools()
    names = [t.name for t in registry.specs()]
    readme_block = rt.between(README)
    assert readme_block == rt.readme_block(), "run python scripts/readme_tools.py"
    assert all(f"`{n}`" in readme_block for n in names)
    mcp = (ROOT / "docs" / "mcp.md").read_text()
    assert rt.between(mcp) == rt.mcp_block(), "run python scripts/readme_tools.py"
    assert all(f"| `{n}` |" in mcp for n in names)


# A phrase from each topic the long README covered, and so must still be covered somewhere.
KEPT = [
    "QTLESS_AI_FAKE", "ai-keys.json", "ai.toml.bak", "Fetch models", "no_tools", "QTLESS_AI_LIVE",
    "Long chats", "[budget]", "GET /api/ai/spend", "/api/chat/send",
    "QTLESS_TAILNET_USERS", "tailscale serve", "QTLESS_ALLOWED_HOSTS", "loginctl enable-linger",
    "--host 0.0.0.0", "mem_limit: 20g", "QTLESS_GIT_COMMIT", "NVIDIA container",
    "QTLESS_RESERVE_GB", "scripts/check.sh --slow", "uv lock",
    "--show-config", "Authorization: Bearer", "QTLESS_CIRCUIT_ROOT", "gpu.lock", "timeout_s",
    "`stopped`", "registry.call", "invalid_arguments",
    "from_qiskit", "heavy_hex", "chain_text", "compare_table", "save_array", "append-only",
    "gradient()", "discarded weight", "Pauli transfer matrix",
    "web_routes", "httpsec.py", "`.trash/`",
]


def test_nothing_the_long_readme_said_is_lost():
    corpus = README + "".join(p.read_text() for p in (ROOT / "docs").glob("*.md"))
    missing = [k for k in KEPT if k not in corpus]
    assert not missing, missing


def _code_env_vars():
    names = set()
    for f in (ROOT / "qtless").rglob("*.py"):
        names |= set(re.findall(r"\bQTLESS_[A-Z_]+[A-Z]\b", f.read_text()))
    return names


def test_every_environment_variable_has_a_row():
    deploy = (ROOT / "docs" / "deploy.md").read_text()
    table = deploy.split("## Environment variables", 1)[1].split("\n## ", 1)[0]
    rows = set(re.findall(r"^\| `(QTLESS_[A-Z_]+)` \|", table, re.M))
    assert _code_env_vars() <= rows, sorted(_code_env_vars() - rows)
    assert "QTLESS_CONTROL_DIR" not in _code_env_vars()  # the retired CLI chat's progress files


def test_each_tool_row_names_its_arguments():
    from qtless.tools import registry

    mcp = (ROOT / "docs" / "mcp.md").read_text()
    for t in registry.specs():
        row = re.search(rf"^\| `{t.name}` \|.*$", mcp, re.M).group(0)
        for arg in t.parameters.get("properties", {}):
            assert f"`{arg}" in row, (t.name, arg)


def test_the_hardware_page_lists_the_profiles_and_the_doctor():
    from qtless.device import PROFILES_GB

    hw = (ROOT / "docs" / "hardware.md").read_text()
    assert "--max-qubits" in hw and "QTLESS_DEVICE" in hw
    assert all(f"`{p}`" in hw for p in PROFILES_GB)


def test_the_scenarios_and_data_say_what_they_are():
    index = (ROOT / "docs" / "scenarios" / "README.md").read_text()
    assert all(f.name in index for f in (ROOT / "docs" / "scenarios").iterdir() if f.name != "README.md")
    docs = "".join(p.read_text() for p in (ROOT / "docs").glob("*.md"))
    data = list((ROOT / "docs" / "data").iterdir())
    assert all(f"docs/data/{f.name}" in docs for f in data)
    assert sum(f.stat().st_size for f in data) < 100_000

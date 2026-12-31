"""The live AI tests are skipped by conftest's hook, never by their own file."""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_live_file_does_not_skip_itself():
    src = (ROOT / "tests" / "test_ai_live.py").read_text()
    assert "skipif" not in src and "import" + "orskip" not in src


def test_live_tests_are_skipped_unless_the_env_vars_are_set():
    env = {k: v for k, v in os.environ.items() if not k.startswith("QTLESS_AI_LIVE") and not k.startswith("QTLESS_AI_LOCAL")}
    out = subprocess.run([sys.executable, "-m", "pytest", "-q", "tests/test_ai_live.py"], cwd=ROOT, env=env,
                         capture_output=True, text=True).stdout
    assert "2 skipped" in out

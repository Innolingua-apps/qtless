"""One real turn with Claude Sonnet 5.5. It spends a few cents, so it runs only by hand:
QTLESS_AI_LIVE=1 .venv/bin/python -m pytest -q -m ai_live tests/test_ai_live.py
The local-model turn is free but needs Ollama: add QTLESS_AI_LOCAL=1."""
import os

import pytest

pytestmark = pytest.mark.ai_live

from qtless.chat import Chats  # noqa: E402
from qtless.store import Store  # noqa: E402


def test_a_real_turn_runs_a_tool_answers_and_continues(tmp_path, monkeypatch):
    monkeypatch.setenv("QTLESS_HOME", str(tmp_path))
    c = Chats(tmp_path).new("live", model="claude-sonnet-5-5")
    first = list(c.send("Call the info tool once, then tell me in one short line which device qtless would use."))
    assert [e for e in first if e["type"] == "error"] == []
    assert [e["name"] for e in first if e["type"] == "tool_call"] == ["info"]
    assert "text" in [e["type"] for e in first] and first[-1]["type"] == "done"
    # the stored transcript, thinking blocks included, is accepted as the next call's history
    second = list(c.send("Thanks. In one word: is that device a GPU?"))
    assert [e for e in second if e["type"] == "error"] == [] and second[-1]["type"] == "done"
    rows = Store(tmp_path).spend(c.id)
    assert len(rows) >= 3 and all(r["input_tokens"] > 0 for r in rows)
    assert any(r["cache_read_tokens"] > 0 for r in rows[1:])  # the cached prefix is read again


@pytest.mark.ai_local
def test_a_local_openai_compatible_turn_runs_a_tool(tmp_path, monkeypatch):  # free, needs no key
    url = os.environ.get("QTLESS_AI_LOCAL_URL", "http://127.0.0.1:11434/v1")
    (tmp_path / "ai.toml").write_text(f'[[provider]]\nname = "local"\nkind = "openai"\nbase_url = "{url}"\n'
                                      'key_env = ""\nmodels = ["qwen3-coder:30b"]\n')
    monkeypatch.setenv("QTLESS_AI_CONFIG", str(tmp_path / "ai.toml"))
    monkeypatch.setenv("QTLESS_HOME", str(tmp_path))
    c = Chats(tmp_path).new("live", model="local:qwen3-coder:30b")
    first = list(c.send("Call the info tool once, then tell me in one short line which device qtless would use."))
    assert [e for e in first if e["type"] == "error"] == []
    assert "info" in [e["name"] for e in first if e["type"] == "tool_call"]
    assert "text" in [e["type"] for e in first] and first[-1]["type"] == "done"
    second = list(c.send("Thanks. In one word: is that device a GPU?"))
    assert [e for e in second if e["type"] == "error"] == [] and second[-1]["type"] == "done"
    rows = Store(tmp_path).spend(c.id)
    assert rows and all(r["input_tokens"] > 0 for r in rows)

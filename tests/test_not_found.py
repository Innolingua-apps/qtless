"""One NotFound error for a missing run, project, chat, search run or decision, with a code per kind."""
import pytest

from qtless import store
from qtless.errors import NotFound
from qtless.tools.core import _tool_error


@pytest.fixture
def s(tmp_path, monkeypatch):
    monkeypatch.setenv("QTLESS_HOME", str(tmp_path))
    return store.Store()


def test_a_missing_project_is_the_same_error_everywhere(s):
    with pytest.raises(NotFound) as a:
        s.project("nope")
    with pytest.raises(NotFound) as b:
        s.add_to_project("nope", "x")
    assert a.value.kind == b.value.kind == "project"
    assert isinstance(a.value, KeyError) and isinstance(a.value, ValueError)


@pytest.mark.parametrize("kind,code", [("run", "run_not_found"), ("project", "project_not_found"),
                                       ("search run", "search_run_not_found"), ("decision", "decision_not_found")])
def test_the_tool_code_follows_the_kind(kind, code):
    text = str(_tool_error(NotFound(kind, "x")))
    assert text.startswith(f"[{code}] no {kind} 'x'\nNext: ")

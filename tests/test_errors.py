"""One hinted error shape and one `[code] message / Next: step` line for every module."""
import pytest

from qtless.errors import HintedError, format_error, parse_error
from qtless.evaluate import EvaluationError, NotComparable
from qtless.recipe import RecipeError
from qtless.search import SearchError
from qtless.suites import SuiteError


def test_format_and_parse_round_trip():
    text = format_error("busy", "the store is busy", "try again in a moment")
    assert text == "[busy] the store is busy\nNext: try again in a moment"
    assert parse_error(text) == ("busy", "the store is busy", "try again in a moment")


def test_parse_error_without_code_or_next_step():
    assert parse_error("plain text") == ("", "plain text", "")
    assert parse_error("[x] no next step") == ("x", "no next step", "")
    assert parse_error("[unclosed message\nNext: step") == ("", "[unclosed message", "step")
    assert parse_error("two\nNext: a\nNext: b") == ("", "two", "a\nNext: b")


@pytest.mark.parametrize("cls, code", [(RecipeError, "recipe_invalid"), (SuiteError, "suite_invalid"),
                                       (SearchError, "search_invalid"), (EvaluationError, "evaluation_invalid")])
def test_hinted_errors_share_one_shape(cls, code):
    e = cls("a.b", "is wrong", "fix it")
    assert isinstance(e, HintedError) and isinstance(e, ValueError)
    assert (e.code, e.path, e.message, e.hint, str(e)) == (code, "a.b", "is wrong", "fix it", "a.b: is wrong")
    assert str(cls("", "at the top", "fix it")) == "at the top"


def test_default_hints_stay_per_module():
    assert SuiteError("x", "m").hint.startswith("a suite is ")
    assert SearchError("x", "m").hint.startswith("a candidate is ")
    assert EvaluationError("x", "m").hint.startswith("a protocol is ")
    assert NotComparable("m").code == "evaluation_invalid"
    assert HintedError("x", "m").hint == ""  # the base has no default: a tool's generic hint applies

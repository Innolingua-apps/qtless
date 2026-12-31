"""What a contributor finds at the top of the repository: how to set up, test and send a change,
the code of conduct, how to report a vulnerability, the changelog, and the GitHub templates."""
import re
from pathlib import Path

import qtless

ROOT = Path(__file__).resolve().parents[1]
FILES = ["CONTRIBUTING.md", "CODE_OF_CONDUCT.md", "SECURITY.md", "CHANGELOG.md", ".editorconfig",
         ".github/ISSUE_TEMPLATE/bug.md", ".github/ISSUE_TEMPLATE/feature.md", ".github/PULL_REQUEST_TEMPLATE.md"]


def _read(name):
    return (ROOT / name).read_text()


def test_the_files_exist_without_placeholders():
    for name in FILES:
        text = _read(name)
        assert text.strip(), name
        assert not re.search(r"\[INSERT|TODO|TBD|example\.com", text), name


def test_contributing_covers_setup_tests_and_extending():
    text = _read("CONTRIBUTING.md")
    block = _read("pyproject.toml").split("markers = [", 1)[1].split("]", 1)[0]
    markers = re.findall(r'^\s*"(\w+):', block, re.M)
    assert len(markers) >= 5
    for m in markers:
        assert f"`{m}`" in text, m
    for needle in ("uv sync", 'pip install -e ".[dev,mcp,ai]"', "scripts/check.sh", "ruff check", "bench/run_checks.sh",
                   "npm install", "scripts/readme_tools.py", "registry.tool", "planner.py", "ref_state",
                   "CODE_OF_CONDUCT.md", "SECURITY.md"):
        assert needle in text, needle
    assert "CONTRIBUTING.md" in _read("README.md")


def test_the_changelog_starts_at_the_current_version():
    first = re.search(r"^## \[(.+?)\]", _read("CHANGELOG.md"), re.M).group(1)
    assert first == qtless.__version__ == "0.1.0"


def test_security_says_how_to_report_and_what_is_exposed():
    text = _read("SECURITY.md")
    assert "Report a vulnerability" in text and "127.0.0.1" in text and "--host" in text


def test_the_code_of_conduct_is_the_contributor_covenant():
    text = _read("CODE_OF_CONDUCT.md")
    assert "Contributor Covenant" in text and "version 2.1" in text


def test_the_issue_templates_have_front_matter():
    for name in ("bug", "feature"):
        head = _read(f".github/ISSUE_TEMPLATE/{name}.md").split("---")[1]
        assert re.search(r"^name: ", head, re.M) and re.search(r"^about: ", head, re.M), name
    assert re.search(r"^root = true$", _read(".editorconfig"), re.M)

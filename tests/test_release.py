"""A release: the tag builds and publishes from GitHub Actions, the PyPI page reads like the README on
GitHub, and the package carries the licenses of what it bundles."""
import importlib.util
import re
from pathlib import Path

import qtless

ROOT = Path(__file__).resolve().parents[1]
REPO = "https://github.com/Innolingua-apps/qtless"


def _read(name):
    return (ROOT / name).read_text(encoding="utf-8")


def _notes():
    spec = importlib.util.spec_from_file_location("release_notes", ROOT / "scripts" / "release_notes.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _job(name):
    m = re.search(rf"^  {name}:\n(.*?)(?=^  \S|\Z)", _read(".github/workflows/release.yml"), re.M | re.S)
    assert m, f"release.yml has no {name} job"
    return m.group(1)


def test_every_readme_link_works_outside_github():
    """PyPI shows the README without the repository around it, so a relative link is a dead one."""
    links = re.findall(r"\]\(([^)\s]+)\)", _read("README.md"))
    assert links and all(u.startswith("https://") for u in links), [u for u in links if not u.startswith("https://")]
    raw = REPO.replace("github.com", "raw.githubusercontent.com") + "/main/"
    for u in links:
        for prefix in (f"{REPO}/blob/main/", raw):
            if u.startswith(prefix):
                assert (ROOT / u[len(prefix):].split("#")[0]).is_file(), u
    assert raw + "docs/web-app.png" in links


def test_the_package_carries_the_notices_of_what_it_bundles():
    toml = _read("pyproject.toml")
    files = re.search(r"^license-files = \[(.*?)\]", toml, re.M | re.S).group(1)
    named = re.findall(r'"([^"]+)"', files)
    assert named == ["LICENSE", "qtless/web/vendor/THIRD_PARTY_NOTICES.md"]
    assert all((ROOT / f).is_file() for f in named)
    assert re.search(r'^license = "MIT"$', toml, re.M) and "License ::" not in toml


def test_only_a_version_tag_publishes_and_only_after_the_tests():
    flow = _read(".github/workflows/release.yml")
    assert re.search(r'^  push:\n    tags: \["v\*"\]$', flow, re.M) and "branches:" not in flow
    assert "workflow_call:" in _read(".github/workflows/ci.yml")
    assert "uses: ./.github/workflows/ci.yml" in _job("tests")
    for name in ("publish", "github-release"):
        assert f"if: startsWith(github.ref, 'refs/tags/v') && github.repository == '{REPO[19:]}'" in _job(name), name
    assert "needs: [tests, build]" in _job("publish") and "needs: publish" in _job("github-release")


def test_publishing_holds_no_secret_and_little_permission():
    flow = _read(".github/workflows/release.yml")
    assert "secrets." not in flow and "password:" not in flow
    assert re.search(r"^permissions:\n  contents: read$", flow, re.M)
    assert flow.count("id-token: write") == 1 and "id-token: write" in _job("publish")
    assert flow.count("contents: write") == 1 and "contents: write" in _job("github-release")
    assert "environment: pypi" in _job("publish")
    actions = re.findall(r"uses: ([^.\s][^\s]*)", flow)
    assert actions and all(re.search(r"@[0-9a-f]{40}$", a) for a in actions), actions  # a moved tag changes nothing


def test_the_build_checks_the_tag_against_the_version():
    assert "release_notes.py" in _job("build") and "twine check --strict" in _job("build")


def test_the_release_notes_are_the_changelog_section_with_whole_paragraphs():
    text = "# C\n\n## [0.2.0] - 2030-01-02\n\nOne\ntwo.\n\n### Added\n\n- a\n  b\n- c\n\n## [0.1.0] - 2029-01-01\n\nold\n"
    assert _notes().section(text, "0.2.0") == "One two.\n\n### Added\n\n- a b\n- c\n"
    assert _notes().section(text, "0.1.0") == "old\n"
    assert _notes().section(text, "0.2") is None
    assert _notes().section(_read("CHANGELOG.md"), qtless.__version__)


def test_the_notes_refuse_a_tag_that_is_not_this_version(capsys):
    assert _notes().main([f"v{qtless.__version__}"]) == 0
    assert capsys.readouterr().out.strip()
    assert _notes().main(["v9.9.9"]) == 1

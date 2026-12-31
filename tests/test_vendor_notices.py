"""The vendored CodeMirror bundle ships a third-party notice naming every locked package."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VENDOR = ROOT / "qtless" / "web" / "vendor"
NOTICE = VENDOR / "THIRD_PARTY_NOTICES.md"
LOCK = ROOT / "scripts" / "codemirror" / "package-lock.json"


def test_notice_names_every_locked_package_with_version():
    text = NOTICE.read_text()
    packages = json.loads(LOCK.read_text())["packages"]
    for key, info in packages.items():
        if not key:
            continue
        name = key.split("node_modules/", 1)[1]
        assert f"{name} {info['version']}" in text, (name, info["version"])


def test_vendor_readme_links_notice():
    assert "THIRD_PARTY_NOTICES.md" in (VENDOR / "README.md").read_text()


def test_notice_mentions_katex_fonts():
    text = NOTICE.read_text()
    assert "KaTeX" in text and "fonts" in text.lower()

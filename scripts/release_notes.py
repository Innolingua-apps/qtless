"""Print a version's section of CHANGELOG.md as release notes: python scripts/release_notes.py v0.1.1
The release workflow runs it with the pushed tag, so a tag that is not the package's version, or a
version the changelog does not describe, stops the release before anything is published."""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def section(changelog, version):
    """The text under `## [version]`, one line per paragraph or list item (GitHub shows every line
    break of release notes), or None when the changelog has no such version."""
    m = re.search(rf"^## \[{re.escape(version)}\][^\n]*\n(.*?)(?=^## |\Z)", changelog, re.M | re.S)
    return re.sub(r"(?<=\S)\n(?![\n#]|- ) *", " ", m.group(1).strip()) + "\n" if m else None


def main(argv):
    version = re.search(r'^__version__ = "(.+)"$', (ROOT / "qtless" / "__init__.py").read_text(encoding="utf-8"), re.M).group(1)
    tag = argv[0] if argv else f"v{version}"
    notes = section((ROOT / "CHANGELOG.md").read_text(encoding="utf-8"), version)
    if tag != f"v{version}" or not notes:
        print(f"tag {tag}, package version {version}: " + ("they differ" if notes else "not in CHANGELOG.md"), file=sys.stderr)
        return 1
    print(notes, end="")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

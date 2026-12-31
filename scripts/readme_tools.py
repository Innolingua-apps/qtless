"""Write the MCP tool lists in README.md and docs/mcp.md from the tool registry.

    python scripts/readme_tools.py          # rewrite both lists in place
    python scripts/readme_tools.py --check  # exit 1 when either list is out of date

Each list sits between <!-- tools:start --> and <!-- tools:end -->; the rest of the file is left alone.
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

START, END = "<!-- tools:start -->", "<!-- tools:end -->"
GROUPS = {  # the module a tool lives in, and what that group is for
    "sim": "Simulate",
    "projects": "Projects and the experiment store",
    "search_tools": "Algorithm search (MaxCut)",
}


def _grouped():
    from qtless.tools import registry

    groups = {mod: [] for mod in GROUPS}
    for spec in registry.specs():
        groups[spec.fn.__module__.rsplit(".", 1)[1]].append(spec)
    return groups


def _first_sentence(text):
    m = re.match(r"(.+?\.)(\s|$)", " ".join(text.split()))
    return (m.group(1) if m else text.strip()).replace("|", "\\|")


def readme_block():
    """One line per group: the tool names only."""
    lines = [f"- **{GROUPS[mod]}**: " + ", ".join(f"`{s.name}`" for s in specs)
             for mod, specs in _grouped().items()]
    return "\n".join(lines)


def _arguments(spec):
    """The tool's arguments, required ones first; an optional one ends in `?`."""
    props, required = spec.parameters.get("properties", {}), spec.parameters.get("required", [])
    names = [a for a in props if a in required] + [f"{a}?" for a in props if a not in required]
    return ", ".join(f"`{a}`" for a in names) or "none"


def mcp_block():
    """A table per group: each tool, the first sentence of its description and its arguments."""
    parts = []
    for mod, specs in _grouped().items():
        rows = "\n".join(f"| `{s.name}` | {_first_sentence(s.description)} | {_arguments(s)} |" for s in specs)
        parts.append(f"**{GROUPS[mod]}**\n\n| Tool | What it does | Arguments |\n|---|---|---|\n{rows}")
    return "\n\n".join(parts + ["An argument ending in `?` is optional."])


def between(text):
    """The text between the markers, without the blank lines that frame it."""
    return text.split(START, 1)[1].split(END, 1)[0].strip("\n")


def _replace(text, block):
    head, rest = text.split(START, 1)
    return f"{head}{START}\n{block}\n{END}{rest.split(END, 1)[1]}"


def main(argv):
    stale = []
    for path, block in ((ROOT / "README.md", readme_block()), (ROOT / "docs" / "mcp.md", mcp_block())):
        text = path.read_text()
        new = _replace(text, block)
        if new != text:
            stale.append(path.relative_to(ROOT))
            if "--check" not in argv:
                path.write_text(new)
    if stale:
        print(("out of date: " if "--check" in argv else "rewrote: ") + ", ".join(map(str, stale)))
    return 1 if stale and "--check" in argv else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

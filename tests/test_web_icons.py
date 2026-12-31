"""The vendored Lucide subset: every icon the IDE names exists, and the licence ships."""
import re
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "qtless" / "web"
IDE = WEB / "ide"


def vendored():
    src = (IDE / "icons.js").read_text()
    return dict(re.findall(r'^  "([a-z0-9-]+)": \'(.*)\',$', src, re.M))


# shapes with geometry attributes only, as scripts/vendor_icons.py copies them
GEOM_ATTR = r'(?:d|cx|cy|r|rx|ry|x|y|x1|y1|x2|y2|width|height|points)="[^"\'\\<>]*"'
SHAPES = rf'(<(?:path|circle|rect|line|polyline|polygon|ellipse)(?: {GEOM_ATTR})*/>)+'


def test_icons_are_nonempty_svg_elements():
    icons = vendored()
    assert len(icons) >= 90
    for name, body in icons.items():
        assert re.fullmatch(SHAPES, body), name


IDE_SOURCES = [WEB / "ide.html", WEB / "chat.js", *sorted(p for p in IDE.rglob("*.js") if p.name != "icons.js")]
GLYPHS = "▲▼✕×▸▾"
# arrows are key names too (commands.js shows ArrowDown as ↓ on a Mac): refuse them only as a control's face
ARROW_FACE = re.compile(r'(?:\b(?:text|label|textContent) ?[:=] ?["\'`]|<[a-z][^<>]*>)\s*[←↑→↓]')


def test_every_icon_named_in_the_ide_is_vendored():
    names = set(vendored())
    used = set()
    for path in IDE_SOURCES:
        src = path.read_text()
        used |= set(re.findall(r'\bicon: "([a-z0-9-]+)"', src))
        used |= set(re.findall(r'data-icon="([a-z0-9-]+)"', src))
        used |= set(re.findall(r'\bicon\("([a-z0-9-]+)"\)', src))
        # name tables: SUBMENU_ICONS ("File/Export": "share"), KIND_ICONS, the explorer's ICON, THEME_ICON
        for table in re.findall(r"\b\w*ICONS? = \{(.*?)\};", src, re.S):
            used |= set(re.findall(r':\s*"([a-z0-9-]+)"', table))
    assert used, "no icon names found"
    assert used <= names, sorted(used - names)


def test_the_new_control_icons_are_vendored():
    need = {"case-sensitive", "chevron-right", "files", "flask-conical", "folder", "moon", "notebook",
            "panel-left-close", "panel-left-open", "panel-right-close", "panel-right-open", "paperclip",
            "regex", "replace-all", "sun", "upload"}
    assert need <= set(vendored()), sorted(need - set(vendored()))


def test_fill_icons_is_exported():
    assert "export function fillIcons(root)" in (IDE / "icons.js").read_text()


@pytest.mark.parametrize("path", IDE_SOURCES, ids=lambda p: p.relative_to(WEB).as_posix())
def test_controls_draw_vendored_icons_not_their_own(path):
    src = path.read_text()
    # a figure (role="img", like the circuit diagram) is content, not a control's icon
    own = [m for m in re.findall(r"<svg\b[^>]*>", src) if "data-icon=" not in m and 'role="img"' not in m]
    glyphs = [c for c in GLYPHS if c in src] + ARROW_FACE.findall(src)
    assert not own and not glyphs, (own[:3], glyphs)


@pytest.mark.parametrize("face, refused", [
    ('text: "↓"', True), ("el.textContent = '↑'", True), ("<button>→</button>", True), ('label: "← Back"', True),
    ('ArrowDown: "↓"', False), ('"ArrowUp": "↑"', False), ("`\\n>\\n> → ${text}`", False),
])
def test_arrow_faces_are_refused_but_key_names_pass(face, refused):
    assert bool(ARROW_FACE.search(face)) is refused


def test_lucide_licence_ships():
    text = (WEB / "vendor" / "lucide" / "LICENSE").read_text()
    assert "ISC" in text and "lucide-static@0.469.0" in text


def test_tutorials_name_menu_paths_that_exist():
    # menu labels changed with the submenus: the tutorials follow
    text = "".join(p.read_text() for p in (WEB / "tutorials").glob("*.ipynb"))
    for stale in ("Toggle AI pane", "Toggle explorer", "Toggle theme"):
        assert stale not in text, stale


def _vendor_script():
    import importlib.util
    spec = importlib.util.spec_from_file_location("vendor_icons", WEB.parents[1] / "scripts" / "vendor_icons.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize("shape", [
    '<path d="M1 1" onload="alert(1)"/>',     # an event handler
    '<path d="M1 1" style="fill:red"/>',      # anything but geometry
    "<path d='M1 1'/>",                       # a quote that would end the JS string
    '<path d="M1 1\\" x="2"/>',               # a backslash
])
def test_vendoring_refuses_anything_but_geometry(shape):
    with pytest.raises(SystemExit):
        _vendor_script().body(f'<svg xmlns="http://www.w3.org/2000/svg">{shape}</svg>')


def test_vendoring_keeps_plain_geometry():
    assert _vendor_script().body('<svg><rect width="18" height="18" x="3" y="3" rx="2" /></svg>') == \
        '<rect width="18" height="18" x="3" y="3" rx="2"/>'

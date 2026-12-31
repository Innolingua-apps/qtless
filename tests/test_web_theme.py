"""Theme tokens: the themed surfaces read tokens, and every theme defines the same set."""
import re
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "qtless" / "web"
NEW = ["--backdrop", "--chrome", "--chrome-rail", "--bar-open", "--pop-bg", "--pop-blur", "--pop-border",
       "--pop-shadow", "--pop-pad", "--radius-pop", "--radius-modal", "--radius-item", "--row-hl", "--row-hl-ink",
       "--row-hl-keys", "--modal-shadow", "--radius-sheet", "--row-hl-match", "--radius-pal", "--pal-inset", "--splitter"]


def blocks(css):
    """{selector: {token names}} for the :root blocks of a stylesheet."""
    out = {}
    for sel, body in re.findall(r"(:root(?:\[data-theme=\"\w+\"\])?)\s*\{([^}]*)\}", css):
        out.setdefault(sel, set()).update(re.findall(r"(--[\w-]+)\s*:", body))
    return out


def rule(css, sel):
    """every declaration block for `sel` (a selector may have several rules)"""
    found = re.findall(r"(?:^|\}\s*)" + re.escape(sel) + r"\s*\{([^}]*)\}", css, re.M)
    assert found, sel
    return " ".join(found)


def test_the_new_tokens_are_defined_on_root():
    root = blocks((WEB / "style.css").read_text())[":root"]
    assert set(NEW) <= root, sorted(set(NEW) - root)


def test_themed_surfaces_read_tokens():
    css = (WEB / "ide" / "ide.css").read_text()
    assert "var(--chrome)" in rule(css, ".menubar")
    assert "var(--chrome-rail)" in rule(css, ".rail")
    assert "var(--chrome)" in rule(css, ".statusbar")
    assert "var(--pop-bg)" in rule(css, ".menu-pop") and "var(--pop-blur)" in rule(css, ".menu-pop")
    assert "var(--row-hl)" in rule(css, '.menu-item:focus, .menu-item[aria-expanded="true"]')
    assert "var(--pop-bg)" in rule(css, ".ide-modal")


def test_midnight_defines_every_token_the_default_does():
    style = blocks((WEB / "style.css").read_text())
    fonts = {"--sans", "--mono"}  # the same in every theme
    missing = style[":root"] - fonts - style.get(':root[data-theme="midnight"]', set())
    assert not missing, sorted(missing)
    chat = blocks((WEB / "chat.css").read_text())
    hl = {t for t in chat[":root"] if t.startswith("--hl-")}
    assert hl <= chat.get(':root[data-theme="midnight"]', set()), sorted(hl - chat.get(':root[data-theme="midnight"]', set()))


def values(css, sel):
    """{token: '#rrggbb'} for the hex-valued tokens of one :root block"""
    body = re.search(re.escape(sel) + r"\s*\{([^}]*)\}", css).group(1)
    return dict(re.findall(r"(--[\w-]+)\s*:\s*(#[0-9a-fA-F]{6})\s*;", body))


def contrast(a, b):
    def lum(h):
        c = [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
        return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]
    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


MIDNIGHT = ':root[data-theme="midnight"]'


def test_midnight_text_reads_at_4_5():
    v = values((WEB / "style.css").read_text(), MIDNIGHT)
    pairs = [(f, b) for f in ("--ink", "--muted", "--accent", "--exact", "--approx", "--error") for b in ("--bg", "--panel")]
    pairs += [("--row-hl-ink", "--row-hl"), ("--row-hl-keys", "--row-hl"), ("--row-hl-match", "--row-hl"), ("--accent-ink", "--accent")]
    hl = values((WEB / "chat.css").read_text(), MIDNIGHT)
    low = [f"{f} on {b} {contrast(v[f], v[b]):.2f}" for f, b in pairs if contrast(v[f], v[b]) < 4.5]
    low += [f"{t} on --panel {contrast(c, v['--panel']):.2f}" for t, c in hl.items() if contrast(c, v["--panel"]) < 4.5]
    assert len(hl) == 5 and not low, low


def test_theme_js_lists_three_themes_midnight_first():
    js = (WEB / "shared" / "theme.js").read_text()
    assert 'const THEMES = ["midnight", "dark", "light"];' in js
    assert "THEMES.includes(t) ? t : THEMES[0]" in js

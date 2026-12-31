"""The IDE's CSS carets are Lucide chevrons (masks), not text glyphs."""
from pathlib import Path

CSS = Path(__file__).resolve().parent.parent / "qtless" / "web" / "ide" / "ide.css"


def test_css_draws_no_text_carets():
    src = CSS.read_text()
    assert not [c for c in "▸▾" if c in src]


def test_chevron_masks_use_the_vendored_paths():
    src = CSS.read_text()
    assert "m9%2018%206-6-6-6" in src or "m9 18 6-6-6-6" in src  # chevron-right
    assert "m6%209%206%206%206-6" in src or "m6 9 6 6 6-6" in src  # chevron-down
    assert "mask" in src

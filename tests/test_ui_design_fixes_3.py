"""Design pass fixes, batch 3 (owner 2026-11-30): the slow first frames on entering Performance, and findings 16, 17,
25, 26, 43 of D:/nqbot/reports/design_pass_2026-11-30/report.html, checked in the sources (like batches 1 and 2)."""
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "ui" / "web" / "src"


def read(rel: str) -> str:
    return (SRC / rel).read_text(encoding="utf-8")


# The follow-up of 2026-11-30 (owner) took back batch 3's motion (MASTER §7 tokens, exits at 70 %, warm hints and dock
# labels, Monte Carlo on transforms, the Review replay's frame loop and MASTER's card spring) and restored b724fe9's,
# kept in lib/motion.ts: tests/test_ui_followup_motion.py. Kept from batch 3: the duplicated CSS block stays removed,
# and the cheaper first draw of Performance below.


def test_no_duplicate_css_block():
    css = read("styles.css")
    assert css.count("button { transition:") == 1
    assert css.count("textarea:focus-visible { outline: none; }") == 1


def test_performance_first_draw_is_cheap():
    # the costliest parts of Performance's first draw on a cold GPU: the number tickers' fade masks (now only while they
    # roll), the beam's CSS mask and conic gradient (now an opaque cover and a canvas-painted, scaled texture) and the
    # sparklines' clip-rectangle draw-in (now a compositor wipe)
    t = read("components/ui/delta-number-ticker.tsx")
    assert "style={rolling ? { maskImage: MASK, WebkitMaskImage: MASK } : undefined}" in t
    beam = read("components/ui/border-beam-panel.tsx")
    assert "const SPIN_TEXTURE_PX = 512;" in beam and "createConicGradient(-Math.PI / 2, px / 2, px / 2)" in beam
    assert "<canvas ref={ringSpin}" in beam and "mk-beam-cover" in beam and "conic-gradient(" not in beam
    css = read("styles.css")
    assert "mask-composite: exclude" not in css and ".mk-beam .mk-beam-cover {" in css
    tile = read("components/ui/kpi-tile.tsx")
    assert "clipPath" not in tile and 'a.animate([{ transform: "translateX(-100%)" }, { transform: "translateX(0)" }], timing);' in tile
    assert 'b.animate([{ transform: "translateX(100%)" }, { transform: "translateX(0)" }], timing);' in tile

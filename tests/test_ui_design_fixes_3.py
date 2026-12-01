"""Design pass fixes, batch 3 (owner 2026-11-30): the slow first frames on entering Performance, and findings 16, 17,
25, 26, 43 of D:/nqbot/reports/design_pass_2026-11-30/report.html, checked in the sources (like batches 1 and 2)."""
import re
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "ui" / "web" / "src"


def read(rel: str) -> str:
    return (SRC / rel).read_text(encoding="utf-8")


def sources():
    return [(f, f.read_text(encoding="utf-8")) for f in SRC.rglob("*.ts*")]


def test_motion_tokens_are_masters():
    m = read("lib/motion.ts")
    for line in ("standard: [0.2, 0, 0, 1],", "enter: [0, 0, 0.2, 1],", "exit: [0.4, 0, 1, 1],", "emphasized: [0.3, 0, 0, 1],",
                 "export const DUR = { instant: 0.08, fast: 0.15, base: 0.22, slow: 0.32, number: 0.4 } as const;",
                 "export const EXIT_SHARE = 0.7;", 'ui: { type: "spring", stiffness: 420, damping: 34 },', 'card: { type: "spring", stiffness: 260, damping: 22 },'):
        assert line in m, line
    css = read("styles.css")
    for token in ("--ease-standard: cubic-bezier(0.2, 0, 0, 1);", "--ease-enter: cubic-bezier(0, 0, 0.2, 1);",
                  "--ease-exit: cubic-bezier(0.4, 0, 1, 1);", "--ease-emphasized: cubic-bezier(0.3, 0, 0, 1);"):
        assert token in css, token


def test_no_hand_typed_curves_or_springs():
    # findings 17 and 43: every curve and spring from lib/motion.ts (the owner's Home glide stays in lib/glide.ts; linear
    # motion, constant turns and progress, is not a curve)
    allowed = {"lib/motion.ts", "lib/glide.ts"}
    for f, s in sources():
        rel = f.relative_to(SRC).as_posix()
        if rel in allowed:
            continue
        assert not re.search(r"ease: ?\[[\d.]", s), f"hand-typed curve in {rel}"
        assert not re.search(r"ease: ?\"(easeOut|easeIn|easeInOut)\"", s), f"named curve in {rel}"
        assert not re.search(r"cubic-bezier\(\s*[\d.]", s), f"hand-typed cubic-bezier in {rel}"
        assert not re.search(r"easing: ?\"ease", s), f"CSS keyword easing in {rel}"
        if rel != "components/ui/floating-dock.tsx":   # its magnification follow-spring (owner 2026-11-15), not a transition
            assert "stiffness" not in s, f"hand-typed spring in {rel}"
    css = read("styles.css")
    assert "cubic-bezier(.2,.7,.1,1)" not in css


def test_exits_shorter_than_entries_and_calm_instant():
    m = read("lib/motion.ts")
    assert "export const exit = (d: number, animated = true) => (animated ? { duration: +(d * EXIT_SHARE).toFixed(3), ease: EASE.exit } : NONE);" in m
    assert "export const enter = (d: number, animated = true) => (animated ? { duration: d, ease: EASE.enter } : NONE);" in m
    # the banner's exit off Home: about 70 % of its 270-ms arrival (it took 136 %); critical ones still arrive at once
    banners = read("shell/Banners.tsx")
    assert "height: { duration: +(GLIDE_S * EXIT_SHARE - 0.06).toFixed(3), delay: 0.06, ease: FOLD_EASE }" in banners
    assert 'n.kind === "crit"' in banners
    assert '[data-effects="calm"] * { transition-duration: 0ms !important; }' in read("styles.css")


def test_button_transition_no_longer_overrides_utilities_and_no_duplicate_block():
    css = read("styles.css")
    assert "@layer base {\n  button { transition: color var(--d-fast)" in css, "the button rule sits in @layer base"
    assert css.count("button { transition:") == 1
    assert css.count("textarea:focus-visible { outline: none; }") == 1


def test_hints_and_dock_labels_stay_warm():
    hl = read("components/ui/hint-layer.tsx")
    assert "const HINT_DELAY_MS = 450, HINT_WARM_MS = 300, GAP = 6, EDGE = 8;" in hl
    assert "if (el) { if (warm) { clearTimeout(timer); show(el, true); } else later(el); }" in hl
    assert "initial={animated && !hint.warm ? { opacity: 0, scale: 0.95 } : false}" in hl
    assert "transition: instant ? { duration: 0 } : exit(DUR.fast, animated)" in hl
    dock = read("components/ui/floating-dock.tsx")
    assert "const warm = useRef(false);" in dock and "setFresh(!warm.current); warm.current = true;" in dock


def test_monte_carlo_moves_transform_and_opacity_only():
    mc = read("pages/performance/mcpanels.tsx")
    for bad in ("flexBasis: \"0%\"", "animate={{ flexBasis", "animate={{ width", "animate={{ left", "{ left: \"0%\" }", "{ width: \"0%\" }", "strokeDasharray: \"0 1\""):
        assert bad not in mc, bad
    assert mc.count("animate={{ scaleX: 1 }}") == 3 and mc.count("initial={animated ? { x: \"0%\" } : false}") == 2
    assert "initial={animated ? { opacity: 0, rotate: -90 } : false} animate={{ opacity: 1, rotate: 0 }}" in mc
    assert "const MC_S = DUR.number, MC_STEP_S = 0.08;" in mc   # 0.4 s + at most 2 steps: within 0.6 s


def test_review_replay_on_elapsed_time_and_masters_card_spring():
    rv = read("pages/review/ReviewPage.tsx")
    assert "const REVEAL_STEP_MS = 90;" in rv
    assert "const n = Math.min(maxClock, c0 + 60 * Math.floor((now - t0) / ms));" in rv and "requestAnimationFrame(tick)" in rv
    assert "window.setTimeout(() => {\n      setClock" not in rv
    assert "transition={animated ? { ...SPRING.card, opacity: enter(DUR.base) } : { duration: 0 }}" in rv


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

"""Design pass follow-up (owner 2026-11-30): b724fe9's motion restored and kept in lib/motion.ts, the dock labels' stray
text, the page change, the unsaved-changes bar, the account editor's Live summary spacing and the breadcrumb's switcher,
checked in the sources (like batches 1-3). Measurements and frame captures:
D:/nqbot/reports/design_pass_2026-11-30/followup/report.html."""
import re
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "ui" / "web" / "src"


def read(rel: str) -> str:
    return (SRC / rel).read_text(encoding="utf-8")


def sources(pattern: str = "*.ts*"):
    return [(f.relative_to(SRC).as_posix(), f.read_text(encoding="utf-8")) for f in SRC.rglob(pattern)]


def test_motion_values_are_b724fe9s_in_one_place():
    m = read("lib/motion.ts")
    for line in ("standard: [0.2, 0, 0, 1],", "enter: [0, 0, 0.2, 1],", "exit: [0.4, 0, 1, 1],", "emphasized: [0.3, 0, 0, 1],",
                 "show: [0.22, 1, 0.36, 1],", "flight: [0.65, 0, 0.35, 1],", "release: [0.23, 1, 0.32, 1],", "sweep: [0.4, 0, 0.2, 1],",
                 "pageIn: 0.32, pageOut: 0.2, pageFade: 0.24, pageRisePx: 8,", "hintIn: 0.12, hintOut: 0.08,", "menuIn: 0.16, menuOut: 0.12,",
                 "menu: 0.14,", "bellOut: 0.14,", "dockLabel: 0.14,", "sheetFade: 0.16,", "toastIn: 0.22, toastOut: 0.15,",
                 "barSlide: 0.22, barFade: 0.18,", "swapIn: 0.22, swapOut: 0.15,", "panel: 0.2,", "cardOut: 0.12,",
                 "calMonth: 0.24, dayPanel: 0.25,", "paletteOut: 0.15,", "splash: 0.22,", "item: 0.32, stagger: 0.05,",
                 "roll: 0.6, morph: 0.5, draw: 0.9, tickerMs: 420,", "numFade: 0.16, numFlight: 0.42, numGhostOut: 0.4,",
                 "mcRing: 0.9, mcBar: 0.8,", "bannerFade: 0.22, bannerOutFade: 0.16, bannerOutFold: 0.26, bannerOutDelay: 0.14,", "fold: 0.25,",
                 'pill: { type: "spring", bounce: 0.05, duration: 0.25 },', 'dock: { type: "spring", stiffness: 420, damping: 36 },',
                 'bell: { type: "spring", stiffness: 420, damping: 34 },', 'palette: { type: "spring", stiffness: 420, damping: 36 },',
                 'paletteRow: { type: "spring", stiffness: 520, damping: 34, mass: 0.45 },', 'paletteHighlight: { type: "spring", stiffness: 260, damping: 34, mass: 0.8 },',
                 'segmented: { type: "spring", stiffness: 500, damping: 38, mass: 0.8 },', 'slider: { type: "spring", stiffness: 500, damping: 30, mass: 0.6 },',
                 'sheet: { type: "spring", stiffness: 360, damping: 30, mass: 0.7 },', 'resultCard: { type: "spring", stiffness: 420, damping: 22, mass: 0.9 },'):
        assert line in m, line
    # the design pass's grid and exit share are gone (exits are b724fe9's own, never shortened)
    assert "EXIT_SHARE" not in m and "export const DUR" not in m
    for rel, s in sources():
        assert not re.search(r'import \{[^}]*\b(DUR|EXIT_SHARE|enter|exit|move)\b[^}]*\} from "@/lib/motion"', s), rel


def test_no_curves_or_springs_typed_outside_lib_motion():
    allowed = {"lib/motion.ts", "lib/glide.ts"}
    for rel, s in sources():
        if rel in allowed:
            continue
        assert not re.search(r"ease: ?\[[\d.]", s), f"hand-typed curve in {rel}"
        assert not re.search(r"cubic-bezier\(\s*[\d.]", s), f"hand-typed cubic-bezier in {rel}"
        if rel != "components/ui/floating-dock.tsx":   # its magnification follow-spring (owner 2026-11-15), not a transition
            assert "stiffness" not in s, f"hand-typed spring in {rel}"


def test_no_code_comment_rendered_as_text():
    # item 1: a `//` comment written between JSX tags renders as text (the dock's labels showed one)
    for rel, s in sources("*.tsx"):
        lines = s.split("\n")
        for i, line in enumerate(lines):
            if not line.strip().startswith("//"):
                continue
            prev = next((x for x in reversed(lines[:i]) if x.strip()), "").rstrip()
            nxt = next((x for x in lines[i + 1:] if x.strip()), "").strip()
            assert not (prev.endswith(">") and not prev.endswith("=>") and nxt.startswith("<")), f"{rel}:{i + 1}: a comment as JSX text"
    dock = read("components/ui/floating-dock.tsx")
    assert "{/* Calm: the label appears and goes at once" in dock and "warm" not in dock


def test_page_change_is_b724fe9s():
    assert not (SRC / "shell" / "PageMotion.tsx").exists()
    main = read("main.tsx")
    assert main.count("<motion.div key=") == 3 and "PageMotion" not in main
    assert "const PAGE_FADE_S = T.pageFade;" in main and "const PAGE_OUT_S = T.pageOut, PAGE_IN_S = T.pageIn, PAGE_RISE_PX = T.pageRisePx;" in main
    assert main.count('exit={{ opacity: 0, transition: { duration: animated ? PAGE_OUT_S : 0, ease: "easeOut" } }}') == 3
    assert "transition={{ duration: animated ? PAGE_IN_S : 0, ease: PAGE_IN_EASE }}" in main
    assert '<AnimatePresence initial={animated} mode="popLayout">' in main


def test_scrollbar_space_on_every_page():
    # item 3: Home included (it lives in the same scroll area); the jump came from the design pass's page change
    shell = read("shell/Shell.tsx")
    assert '<main id="cf-main"' in shell and "[scrollbar-gutter:stable_both-edges]" in shell


def test_restored_uses():
    expect = {
        "components/ui/hint-layer.tsx": ["exit={{ opacity: 0, transition: tw(T.hintOut, animated) }} transition={tw(T.hintIn, animated)}"],
        "components/ui/info-tip.tsx": ["exit={{ opacity: 0, transition: tw(T.hintOut, animated) }} transition={tw(T.hintIn, animated)}"],
        "components/ui/toast.tsx": ["transition: tw(T.toastOut) }", "transition={tw(T.toastIn, animated)}"],
        "components/ui/option-picker.tsx": ["transition: tw(T.menuOut) }", "transition={tw(T.menuIn, animated)}"],
        "shell/AccountSwitcher.tsx": ["transition: tw(T.menuOut) }", "transition={tw(T.menuIn, animated)}"],
        "pages/performance/Menu.tsx": ["exit={{ opacity: 0, y: -4 }} transition={tw(T.menu, animated)}"],
        "pages/accounts/AccountsPage.tsx": ["tw(T.swapIn, animated, EASE.enter)", "tw(T.swapOut, true, EASE.exit)"],
        "shell/Banners.tsx": ["opacity: { duration: T.bannerOutFade, ease: EASE.exit }, height: { duration: T.bannerOutFold, delay: T.bannerOutDelay, ease: EASE.enter }"],
        "pages/performance/mcpanels.tsx": ['initial={animated ? { strokeDasharray: "0 1" } : false}', 'initial={animated ? { flexBasis: "0%" } : false}'],
        "pages/review/ReviewPage.tsx": ['transition={spring("resultCard", animated)}', "timer.current = window.setTimeout(() => {"],
        "shell/NotificationBell.tsx": ["transition: tw(T.bellOut) }", 'spring("bell", animated)'],
        "styles.css": ["transition: opacity .25s ease, background-size .35s cubic-bezier(.2,.7,.1,1);",
                       "\nbutton { transition: color var(--d-fast) var(--ease-standard)"],
    }
    for rel, needles in expect.items():
        s = read(rel)
        for n in needles:
            assert n in s, (rel, n)


def test_calm_stays_instant():
    css = read("styles.css")
    assert '[data-effects="calm"] * { transition-duration: 0ms !important; }' in css
    assert '[data-effects="calm"] *, [data-effects="calm"] *::before, [data-effects="calm"] *::after { animation: none !important; }' in css
    m = read("lib/motion.ts")
    assert "export const tw = (d: number, animated = true, ease?: Curve | \"easeOut\") => (animated ? (ease ? { duration: d, ease } : { duration: d }) : NONE);" in m
    assert "export const spring = (name: keyof typeof SPRING, animated = true) => (animated ? SPRING[name] : NONE);" in m


def test_one_unsaved_bar_outside_the_pages():
    # item 5: the bar sat inside the editor's sliding layer (laid out ~2,900 px down until the slide ended)
    bar = read("components/ui/unsaved-changes.tsx")
    assert "export function UnsavedBarHost()" in bar and "useSyncExternalStore(subscribe, snapshot, snapshot)" in bar
    assert "const open = props.open && present && !leaving;" in bar and "return null;" in bar
    # (2026-11-30, account editor smoothness: after its entrance the bar follows the dock on the dock's spring)
    assert "transition={animated ? { y: entered ? SPRING.dock : SLIDE, opacity: { duration: T.barFade }, scale: { duration: T.barFade } } : { duration: 0 }}" in bar
    assert "box.animate([{ width: `${from}px` }, { width: `${next}px` }], { duration: FOLD_S * 1000, easing: cssEase(FOLD_EASE) });" in bar
    main = read("main.tsx")
    assert main.count("<UnsavedBarHost />") == 1 and main.count("<PagePresence>") == 2
    assert main.index("<UnsavedBarHost />") < main.index("{ready && (")


def test_live_summary_spacing():
    # item 6: 6 px between label, value and note in every group, even gaps between groups, the two lines between
    # dividers centred
    form = read("pages/accounts/AccountForm.tsx")
    for line in ('const SUM_LABEL = "text-[12.5px] leading-5 text-text-2";',
                 'const SUM_VALUE = "m-0 mt-[5px] flex items-baseline gap-1.5 font-mono text-[20px] leading-6 text-text-1";',
                 'const SUM_NOTE = "m-0 mt-[7px] text-[12px] leading-4 text-text-3";'):
        assert line in form, line
    assert form.count("<dt className={SUM_LABEL}>") == 4
    assert "pt-5 text-[12px] leading-4 text-text-3\" data-summary-engine>" in form
    assert "mt-[21px] border-t border-line-strong/50 pt-[21px]\" data-summary-issues>" in form


def test_switcher_follows_the_breadcrumb_and_glides():
    # item 7: right after the breadcrumb, 17 px (as the breadcrumb after the wordmark); its width glides with the page
    # change's rise when the name changes length; Calm: at once
    shell = read("shell/Shell.tsx")
    assert "invisible col-start-1 row-start-1" not in shell
    assert "<Crumb pageName={pageName} animated={animated} />" in shell
    assert "const measure = () => setW(el.getBoundingClientRect().width);" in shell
    assert "transition={animated ? { duration: T.pageIn, ease: EASE.standard } : { duration: 0 }}>" in shell
    assert shell.index("<Crumb pageName") < shell.index("<AccountSwitcher accounts=")

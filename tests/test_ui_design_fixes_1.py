"""Design pass fixes, batch 1 (owner 2026-11-30; findings 1, 2, 4, 7, 9, 10, 13, 14, 15, 20, 27, 30 of
D:/nqbot/reports/design_pass_2026-11-30/report.html). The emergency page is checked by rendering it; the panel's
behaviour is checked in its sources here (like test_ui_polish_3.py) and in a real browser for KILL / FLAT ALL over
dialogs (test_ui_risk_controls_dialogs.py)."""
import re
from pathlib import Path

from nqbot.ui import emergency

SRC = Path(__file__).resolve().parents[1] / "ui" / "web" / "src"


def read(rel: str) -> str:
    return (SRC / rel).read_text(encoding="utf-8")


def _account(name, **kw):
    return {"name": name, "firm": "MyFundedFutures", "phase": "evaluation", "draft": False, "demo": False, "active": True,
            "archived": False, **kw}


def test_emergency_lists_only_accounts_that_can_trade():
    # finding 27: archived accounts never show as live; drafts and switched-off accounts don't trade either
    accts = [_account("live1"), _account("demo1", demo=True), _account("old1", archived=True, status="failed"),
             _account("old2", archived=True, status="passed"), _account("draft1", draft=True), _account("off1", active=False)]
    page = emergency.render({"accounts": accts, "ssd": {"found": True, "message": "SSD found"}, "engine": {}}, "tok")
    table = page[page.index("<h2>Accounts</h2>"):]
    for name in ("live1", "demo1"):
        assert f"<td>{name}</td>" in table
    for name in ("old1", "old2", "draft1", "off1"):
        assert name not in table
    assert "<td>live</td>" in table and "<td>demo</td>" in table
    assert "Not listed: 2 archived and 2 draft or switched-off accounts (they don't trade)." in table
    assert [emergency.can_trade(a) for a in accts] == [True, True, False, False, False, False]


def test_emergency_with_no_account_trading_says_so():
    page = emergency.render({"accounts": [_account("old1", archived=True)], "ssd": {"found": True}, "engine": {}}, "tok")
    assert "No account trades now." in page and "Not listed: 1 archived account (they don't trade)." in page


def test_dialogs_open_below_the_top_bar_and_the_risk_controls_keep_the_pointer():
    # finding 7 (pages/shell.md): nothing covers KILL / FLAT ALL; only the kill confirm (z 70) covers the top bar
    dialog = read("components/ui/dialog.tsx")
    assert "const TOPBAR_PX = 52;" in dialog and "style={{ top: TOPBAR_PX }}" in dialog
    assert 'D.Overlay className="fixed inset-0' not in dialog
    assert 'closest?.("[data-risk-controls]")' in dialog and "if (risk && busy) onOpenChange(false);" in dialog
    assert "pointer-events-auto" in read("shell/RiskControls.tsx")
    sheet = read("components/ui/keyboard-shortcuts.tsx")
    assert "fixed inset-0" not in sheet and sheet.count("top-[52px]") == 2
    assert "top-[52px]" in read("components/ui/command-palette.tsx")
    assert 'className="fixed inset-0 z-[70]"' in read("components/ui/confirm-dialog.tsx")


def test_sparklines_follow_their_own_direction():
    # finding 2: never the badge's colour
    tile = read("components/ui/kpi-tile.tsx")
    assert "cn(SPARK, LINE_TONE[lineDirection(points)])" in tile
    assert 'const LINE_TONE = { up: "text-pnl-up", down: "text-pnl-down", flat: "text-gold" } as const;' in tile
    assert "hasDelta ? toneText : \"text-gold\"" not in tile


def test_numbers_roll_400_ms_and_swap_at_once_across_units_and_accounts():
    # findings 4 and 13: a new measure ($/R, account) jumps in the same render (the roll's own times are b724fe9's again:
    # follow-up 2026-11-30, tests/test_ui_followup_motion.py)
    tile = read("components/ui/kpi-tile.tsx")
    assert "const [ROLL, MORPH, DRAW] = [T.roll, T.morph, T.draw].map(tween);" in tile
    assert "if (measure !== valueKey) { setMeasure(valueKey); shown.jump(target); }" in tile
    assert tile.index("shown.jump(target)") < tile.index("const text = useTransform(")
    assert tile.count("-${valueKey}`}") == 2   # the line and area restart instead of morphing
    perf = read("pages/performance/PerformancePage.tsx")
    assert "const measure = `${unit}|${viewAccount}`;" in perf and perf.count("measure={measure}") == 1
    assert "valueKey={measure}" in perf
    stats = read("pages/performance/summaries.tsx")
    assert "<Num key={measure}" in stats and "duration={animated ? T.tickerMs : 0}" in stats


def test_the_switcher_label_waits_for_the_numbers():
    # finding 13: never one account's name over another's numbers
    focus = read("lib/focus.ts")
    assert "holdLabel: (name: string | null) => void;" in focus
    main = read("main.tsx")
    assert "focus={heldLabel ?? focus}" in main and "{ focus, setFocus, holdLabel }" in main
    perf = read("pages/performance/PerformancePage.tsx")
    assert "const heldName = data && !refused && viewReal && focus !== viewAccount ? viewAccount : null;" in perf
    assert "useLayoutEffect(() => { holdLabel(heldName); }, [heldName, holdLabel]);" in perf


def test_the_home_title_draws_each_face_from_its_own_family():
    # finding 1: "Cream" never renders italic
    fonts = read("home/titleFonts.ts")
    assert 'export const TITLE_UPRIGHT = "CF Title Upright";' in fonts and 'export const TITLE_ITALIC = "CF Title Italic";' in fonts
    assert "instrument-serif-latin-400-normal.woff2?url" in fonts and "instrument-serif-latin-400-italic.woff2?url" in fonts
    assert not re.search(r"`italic ", fonts), "the italic face is its own family: no italic keyword (double slant)"
    layout = read("home/titleLayout.ts")
    assert "const { upright, italic } = titleFonts(size);" in layout and '"Instrument Serif"`' not in layout
    assert "loadTitleFonts().finally" in read("home/flowTitle.tsx")


def test_account_form_labels_dont_repeat_the_inputs_unit():
    # finding 10: "Minimum trading days days"
    form = read("pages/accounts/AccountForm.tsx")
    assert 'const SUFFIXED = new Set(["money", "pct", "number", "int"]);' in form
    assert "unit={SUFFIXED.has(f.kind) ? undefined : f.unit}" in form


def test_chart_edge_labels_are_never_cut():
    # finding 30: "−$4,000.00" and "07:45"
    assert "rightPriceScale: { borderVisible: false, entireTextOnly: true }" in read("pages/performance/charts.tsx")
    chart = read("chart/MainChart.tsx")
    assert "entireTextOnly: true" in chart and "tickMarkFormatter: edgeTick" in chart
    assert "chart.timeScale().subscribeVisibleLogicalRangeChange(onRange);" in chart
    assert "unsubscribeVisibleLogicalRangeChange(onRange)" in chart


def test_calm_is_still():
    # finding 14: the dock label, the engine ping, CSS animations (reduced motion: once, never a 1-ms loop)
    dock = read("components/ui/floating-dock.tsx")
    # (follow-up 2026-11-30: b724fe9's label motion; tw(..., animated) and the `animated ?` initial are instant in Calm)
    assert "transition={tw(T.dockLabel, animated)}" in dock and "initial={animated ? { opacity: 0, y: 6 } : false}" in dock
    assert 'pulse={pill.variant === "ok" && animated}' in read("shell/Shell.tsx")
    css = read("styles.css")
    assert '[data-effects="calm"] *, [data-effects="calm"] *::before, [data-effects="calm"] *::after { animation: none !important; }' in css
    assert "animation-iteration-count: 1 !important;" in css


def test_the_day_panel_fits_the_window_and_closes_faster_than_it_opens():
    # finding 15
    cal = read("pages/performance/PnlCalendar.tsx")
    assert "const PANEL_MIN_PX = 360, PANEL_GAP_PX = 12;" in cal and "setPlace(placePanel());" in cal
    assert 'getPropertyValue("--dock-pad")' in cal and "main.scrollBy(" in cal
    assert "style={{ top: place?.top ?? 0, maxHeight: place?.maxH }}" in cal and "h-full w-[min(460px" not in cal
    # (follow-up 2026-11-30: b724fe9's 250-ms open and close again)
    assert "exit={animated ? { x: 40, opacity: 0 } :" in cal and "transition={tw(T.dayPanel, animated)}" in cal


def test_popovers_draw_over_the_dock():
    # finding 9: the dock and the unsaved-changes bar on the chrome layer (30), under popovers (40)
    shell = read("shell/Shell.tsx")
    assert 'pointer-events-none fixed left-0 right-0 z-[30] flex px-4' in shell
    assert 'className="fixed inset-x-0 z-[30] mx-auto' in read("components/ui/unsaved-changes.tsx")
    for f in SRC.rglob("*.tsx"):
        assert not re.search(r"z-\[4[5-9]\]", f.read_text(encoding="utf-8")), f"off-scale z-index in {f.name}"
    assert "fixed z-[40]" in read("shell/AccountSwitcher.tsx")


def test_the_border_beam_turns_on_the_compositor():
    # finding 20: no per-frame style work; one Web Animations rotation per spinner
    beam = read("components/ui/border-beam-panel.tsx")
    assert 'e.animate([{ transform: `translate(-50%, -50%) rotate(0deg) scale(${k})` }, { transform: `translate(-50%, -50%) rotate(360deg) scale(${k})` }]' in beam
    assert 'setProperty("--mk-beam-a"' not in beam and "var(--mk-beam-a" not in beam
    assert "a.playbackRate = x / liveRef.current.idleSpeed" in beam
    css = read("styles.css")
    assert ".mk-beam .mk-beam-spin {" in css and "will-change: transform" in css

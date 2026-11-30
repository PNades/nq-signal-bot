"""Design pass fixes, batch 2 (owner 2026-11-30; the FLAT ALL rename and findings 3, 5, 11, 12, 18, 21, 22, 24, 28, 29,
31, 32, 34, 35, 36, 37, 38, 39, 40, 41, 42 of D:/nqbot/reports/design_pass_2026-11-30/report.html), checked in the
sources like test_ui_design_fixes_1.py; the emergency page by rendering it."""
import re
from pathlib import Path

from nqbot.ui import emergency

SRC = Path(__file__).resolve().parents[1] / "ui" / "web" / "src"


def read(rel: str) -> str:
    return (SRC / rel).read_text(encoding="utf-8")


def all_sources():
    return [(f, f.read_text(encoding="utf-8")) for f in SRC.rglob("*.ts*")]


def test_flat_all_has_one_name_everywhere():
    page = emergency.render({"accounts": [], "ssd": {"found": True}, "engine": {}}, "tok")
    assert ">FLAT ALL</button>" in page and "FLATTEN" not in page
    assert "FLATTEN" not in emergency.RESULT_WORDS["flat"]
    assert "**FLAT ALL**" in (SRC.parents[2] / "docs" / "SPEC.md").read_text(encoding="utf-8")


def test_page_changes_start_after_the_first_frame():
    # finding 3: the entering page paints its starting point first; both clocks start after that frame
    pm = read("shell/PageMotion.tsx")
    assert "function afterNextPaint(fn: () => void)" in pm and pm.count("afterNextPaint(() =>") == 2
    assert "usePresence()" in pm and "safeToRemove?.()" in pm
    assert 'el.style.transform = ""' in pm, "no transform may stay behind (it would capture the pages' fixed bars)"
    main = read("main.tsx")
    assert main.count("<PageMotion key=") == 3 and "<motion.div key=" not in main


def test_price_axis_tags_never_cover_tick_labels():
    chart = read("chart/MainChart.tsx")
    assert "tickmarksPriceFormatter: tickLabels" in chart and "const TAG_CLEAR_PX = 17;" in chart
    assert chart.count("priceScale().applyOptions({})") >= 3   # the trade's tags, their removal, the last close


def test_one_page_column_and_one_header():
    # findings 11 and 21: one width and title position on every page; Performance uses the shared header
    assert 'export const PAGE_COLUMN = "mx-auto w-full max-w-[1680px] px-6 pt-7 min-[1440px]:px-8";' in read("shell/page.tsx")
    for f, s in all_sources():
        assert not re.search(r"max-w-\[(880|1280|1400)px\] flex-col gap-\d px-6", s), f"own page column in {f.name}"
    perf = read("pages/performance/PerformancePage.tsx")
    assert "<PageHeader page={pageById(\"performance\")}" in perf and "useState(() => (animated ? scrambleAt(text, 0) : text))" in perf


def test_the_switcher_never_moves_with_the_breadcrumb():
    shell = read("shell/Shell.tsx")
    assert "PAGES.map((p) => <span key={p.id} className=\"invisible col-start-1 row-start-1 whitespace-nowrap\"" in shell


def test_text_sizes_follow_the_scale():
    # findings 22 and 29: nothing under 11 px; 11 px only on mono uppercase labels; section titles 26/30
    for f, s in all_sources():
        assert not re.search(r"text-\[(9|10|10\.5|11\.5)px\]", s), f"text under the scale in {f.name}"
    css = read("styles.css")
    assert "@utility t-h2 { font-family: var(--font-display); font-size: 26px; line-height: 30px; font-weight: 400; }" in css
    assert "font-size: 10.5px; letter-spacing: .18em" not in css   # the footer's details
    for rel in ("pages/accounts/AccountForm.tsx", "pages/settings/SettingsPage.tsx", "pages/performance/lifecycle.tsx",
                "pages/performance/PnlCalendar.tsx", "components/ui/dialog.tsx", "components/ui/confirm-dialog.tsx"):
        assert "t-h2" in read(rel), rel
    assert "fontSize: 12" in read("pages/performance/charts.tsx") and "const AXIS_FONT_PX = 12;" in read("chart/MainChart.tsx")


def test_footer_fade_runs_once_per_glide():
    page = read("shell/page.tsx")
    assert 'if (fade.current && fade.current.playState === "running") return;' in page


def test_pnl_arrows_wherever_pnl_is_coloured():
    signed = read("components/ui/signed.tsx")
    assert "export function Signed(" in signed and "export function PnlArrow(" in signed
    assert read("pages/performance/summaries.tsx").count("<Signed v=") == 6
    trades = read("pages/performance/TradesTable.tsx")
    assert '<Signed v={t.net_usd} tone={false}>' in trades and '<Signed v={t.r} tone={false}>' in trades
    assert "SignedValue" in read("pages/performance/PnlCalendar.tsx")


def test_prices_and_table_headers():
    # findings 18 and 35
    assert 'export const TH = "eyebrow whitespace-nowrap px-3 py-2 font-normal";' in read("lib/table.ts")
    for rel in ("chart/MainChart.tsx", "pages/performance/TradesTable.tsx", "pages/performance/AccountBreakdown.tsx", "pages/gameplan/GameplanPage.tsx"):
        assert "TH" in read(rel) and 'from "@/lib/table"' in read(rel), rel
    chart = read("chart/MainChart.tsx")
    assert ".toFixed(2)}</td>" not in chart and "{price(band![0])} – {price(band![1])}" in chart
    assert "{price(t.entry)} → {price(t.exit)}" in read("pages/performance/PnlCalendar.tsx")


def test_focus_dateblock_cursor_contrast():
    # findings 31, 32, 34, 36, 37, 41
    shell = read("shell/Shell.tsx")
    assert "scrollPaddingBottom: dockPad + 8" in shell and "border border-line-strong px-2 font-mono text-[11px] text-text-3" in shell
    assert "export const DATE_BLOCK_MIN_W = 1100;" in read("shell/DateBlock.tsx")
    css = read("styles.css")
    assert "{ cursor: pointer; }" in css and "button:disabled, select:disabled, [aria-disabled=\"true\"] { cursor: not-allowed; }" in css
    assert ".hwf-brand span { opacity: .55; }" in css and "p, li, dd, figcaption { text-wrap: pretty; }" in css


def test_popups_grow_from_their_trigger():
    assert "originX: pos ? `${pos.ox}px` : 0.5, originY: pos?.oy ?? 0" in read("components/ui/info-tip.tsx")
    assert "originX: 1, originY: 0" in read("shell/NotificationBell.tsx")


def test_form_buttons_summary_key_and_error_boxes():
    # findings 39, 40, 42
    bar = read("components/ui/unsaved-changes.tsx")
    assert '(onDiscard ? "Undo changes" : "Reset")' in bar and ">Discard and close</button>" in bar
    form = read("pages/accounts/AccountForm.tsx")
    assert "const d = report?.derived ?? lastDerived.current;" in form and "data-summary-stale" in form
    assert 'className="border-l-2 border-crit bg-crit/10' in form and "rounded-sm border-l-2" not in form
    home = read("home/HomeScene.tsx")
    assert '{ key: "", id: "live", name: "Live"' in home and "{n.key && <kbd" in home
    assert '"rounded-sm")}><tbody>' in read("pages/gameplan/GameplanPage.tsx")

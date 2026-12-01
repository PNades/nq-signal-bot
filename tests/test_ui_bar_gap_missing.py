"""The save bar 8 px above the open dock, and the account form's "fill in / fix" message (owner 2026-12-01), checked in
the sources (like the design-pass rounds). Measurements and frame captures:
D:/nqbot/reports/design_pass_2026-11-30/bar_gap_missing/report.html."""
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "ui" / "web" / "src"


def read(rel: str) -> str:
    return (SRC / rel).read_text(encoding="utf-8")


def test_bar_sits_8px_above_the_open_dock():
    shell = read("shell/Shell.tsx")
    assert "const DOCK_BOTTOM = 16, DOCK_H = 64," in shell
    assert "const BAR_GAP = 8, DOCK_BORDER = 1;" in shell
    assert "open: DOCK_BOTTOM + DOCK_H + 2 * DOCK_BORDER + BAR_GAP, low: DOCK_BOTTOM" in shell
    # the bar still follows the dock on the dock's spring after its entrance
    assert "y: entered ? SPRING.dock : SLIDE" in read("components/ui/unsaved-changes.tsx")


def test_blocked_save_explains_itself_only_where_the_page_asks():
    bar = read("components/ui/unsaved-changes.tsx")
    assert "onBlockedSave?: () => void;" in bar
    # dimmed like a disabled button, but clickable; without onBlockedSave (Settings) a blocked Save stays disabled
    assert "onClick={blocked && onBlockedSave ? onBlockedSave : onSave} disabled={saving || (!!blocked && !onBlockedSave)}" in bar
    assert "aria-disabled={blocked && onBlockedSave ? true : undefined}" in bar and "aria-disabled:opacity-45" in bar
    assert "onBlockedSave" not in read("pages/settings/SettingsPage.tsx")


def test_message_names_the_fields_links_them_and_folds():
    form = read("pages/accounts/AccountForm.tsx")
    # the names in the form's order, "Fill in" for empty fields, "fix" for wrong values
    assert "const FIELD_ORDER = GROUPS.flatMap((g) => g.fields.map((f) => f.key));" in form
    assert "{fill.length > 0 && <>Fill in {nFields(fill.length)}: {names(fill)}</>}" in form
    assert '{fix.length > 0 && <>{fill.length > 0 ? "fix" : "Fix"} {nFields(fix.length)}: {names(fix)}</>}' in form
    assert "item.missing &&= v == null || v === \"\";" in form
    # each name scrolls to its field and focuses it; the first is focused on Add account
    assert 'data-field-link={x.key} onClick={() => go(x.key)}' in form
    assert 'box.scrollIntoView({ block: "center", behavior: animated ? "smooth" : "auto" });' in form
    assert "el?.focus({ preventScroll: true });" in form
    assert "if (list.length) requestAnimationFrame(() => goToField(list[0].key));" in form
    assert "onBlockedSave={() => showFix(toFix.list)}" in form
    assert 'setSaveError("Fix the marked fields first")' not in form
    # the banner motion: the height glide (AutoHeight, 250 ms) with the banners' fades; the gap cancelled while empty
    assert '<AutoHeight footerFade={false} className="-mt-6">' in form and '<motion.div key="fix" className="pt-6"' in form
    assert form.count("exit={{ opacity: 0, transition: tw(T.bannerOutFade, animated, EASE.exit) }}") == 2
    # gone once nothing needs fixing
    assert "useEffect(() => { if (errors.length === 0) setFixShown(false); }, [errors.length]);" in form
    # the named fields are outlined
    assert "flagged={flagged.has(f.key)}" in form
    controls = read("components/ui/form-controls.tsx")
    assert 'flagged ? "outline-crit/70" : "outline-transparent"' in controls


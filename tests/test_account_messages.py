"""Account editor smoothness (owner 2026-11-30): plain form errors (every message names the field as the panel shows it
and says how to fix it), and the editor's motion (the stale note's fold, the bar's crossfade and its place above the
dock), checked in the sources."""
import copy
import re
from pathlib import Path

import pytest

from nqbot.accounts import messages
from nqbot.accounts.derive import validate
from nqbot.accounts.presets import apply_preset, builtin_presets
from nqbot.accounts.schema import Account

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "ui" / "web" / "src"
RAW = ("Input should", "Value error", "Extra inputs", "Datetimes", "valid number", "valid integer", "valid string",
       "valid date", "valid boolean", "unable to", "greater than", "less than", "literal[", "float,")
BAD = [None, "", "abc", -1, 0, 0.5, 1.5, 2, 1e9, "2026-13-40", True, [], {"x": 1}, "https://x.com/hook", "TP_webhook", "25:00"]
NESTED_CASES = {"scaling_tiers": [{"min_profit_usd": None, "max_minis": 1, "max_micros": 10}],
                "after_first_payout": {"profit_cap_mode": "consistency", "profit_target_usd": 1000, "consistency_pct": 0.3},
                "payouts": [{"date": "2026-01-02", "amount_usd": 100}]}


@pytest.fixture(scope="module")
def base():
    for pr in builtin_presets():
        acc = apply_preset(pr, {"name": "probe1"})
        acc.setdefault("firm", pr.firm)
        try:
            Account.model_validate(acc)
            return acc
        except Exception:
            continue
    pytest.fail("no built-in preset parses")


def errors(raw):
    _, issues = validate(raw, [], {}, webhooks=lambda: {})
    return [i for i in issues if i.level == "error"]


def test_every_field_has_a_label():
    assert set(Account.model_fields) <= set(messages.FIELDS)
    from nqbot.accounts.schema import CapStage, Payout, PendingRisk, ScalingTier
    for top, model in (("scaling_tiers", ScalingTier), ("after_first_payout", CapStage), ("payouts", Payout), ("pending_risk", PendingRisk)):
        assert set(model.model_fields) <= set(messages.NESTED[top]), top


def test_labels_match_the_form():
    form = (SRC / "pages" / "accounts" / "fields.ts").read_text(encoding="utf-8")
    pairs = re.findall(r'\{ key: "([a-z_]+)", label: "([^"]+)"', form)
    assert len(pairs) > 60
    for key, lab in pairs:
        assert messages.FIELDS[key][0] == lab, key


def test_every_error_names_its_field_and_the_fix(base):
    cases = [(f, v) for f in Account.model_fields for v in BAD]
    cases += [(f"{top}.{sub}", v) for top in NESTED_CASES for sub in messages.NESTED[top] if top != "pending_risk" for v in BAD]
    seen = 0
    for field, v in cases:
        raw = copy.deepcopy(base)
        if "." in field:
            top, sub = field.split(".")
            raw[top] = copy.deepcopy(NESTED_CASES[top])
            (raw[top][0] if isinstance(raw[top], list) else raw[top])[sub] = v
        else:
            raw[field] = v
        for i in errors(raw):
            seen += 1
            assert not any(r in i.message for r in RAW), i.message
            top = i.field.split(".")[0]
            lab = messages.label(top)
            assert i.message.startswith(lab) or i.message.startswith("This account: "), (i.field, i.message)
            assert ": " in i.message[len(lab):] and len(i.message.split(": ")[-1]) > 8, i.message   # a fix after the name
    assert seen > 150


def test_owner_examples(base):
    for v in ("https://x.com/hook", "abc", "tp_webhook_mffur1"):
        raw = dict(base, traderspost_webhook_env=v)
        assert [i.message for i in errors(raw)] == ["Webhook variable: enter a name like TP_WEBHOOK_MFFUR1, not the URL"]
    raw = dict(base, firm=None)
    assert [i.message for i in errors(raw)] == ["Firm: enter the firm's name, e.g. MyFundedFutures"]
    raw = dict(base, start_balance_usd=None)
    assert [i.message for i in errors(raw)] == ["Start balance: enter a dollar amount above $0"]
    raw = dict(base, last_life_top_pct="x")
    assert [i.message for i in errors(raw)] == ["Last-life cutoff: choose Auto, or enter a share above 0 and up to 100 %"]
    raw = dict(base, firm="https://evil.example.com/x")
    assert [i.message for i in errors(raw)] == ["Firm: this looks like a URL, key or login; keep secrets in .env and store only the variable name here"]


def test_derived_checks_name_their_field(base):
    raw = dict(base, risk_usd_per_trade=base["drawdown_usd"])
    msgs = [i.message for i in errors(raw)]
    assert len(msgs) == 1 and msgs[0].startswith("Risk per trade: lower it to $") and "(the drawdown ÷ " in msgs[0]
    _, issues = validate(dict(base), [dict(base)], {}, webhooks=lambda: {})
    assert "Name: another account already has this name; pick a different one" in [i.message for i in issues]


def test_the_form_shows_the_messages_as_they_are():
    form = (SRC / "pages" / "accounts" / "AccountForm.tsx").read_text(encoding="utf-8")
    # each message as it is, under the "fill in / fix" title (owner 2026-12-01: the field names are the links now)
    assert ".map((m, k) => <li key={k}>{m}</li>)" in form and "{i.field}: {i.message}" not in form


def test_stale_note_folds_and_the_dimming_fades():
    form = (SRC / "pages" / "accounts" / "AccountForm.tsx").read_text(encoding="utf-8")
    assert "<AutoHeight footerFade={false}>" in form
    assert 'exit={{ opacity: 0, transition: tw(T.bannerOutFade, animated, EASE.exit) }}' in form
    assert "animate={{ opacity: stale ? 0.45 : 1 }}" in form and 'stale && "opacity-45"' not in form
    page = (SRC / "shell" / "page.tsx").read_text(encoding="utf-8")
    assert "if (prev === null || !animated || !footerFade || Math.abs(next - prev) < 8) return;" in page


def test_bar_crossfades_its_state_and_follows_the_dock():
    bar = (SRC / "components" / "ui" / "unsaved-changes.tsx").read_text(encoding="utf-8")
    assert '<AnimatePresence initial={false} mode="popLayout">' in bar and "key={stateKey}" in bar
    assert "style={btnFade}" in bar and bar.count("style={btnFade}") == 2
    assert "y: entered ? SPRING.dock : SLIDE" in bar
    assert 'box.animate([{ width: `${from}px` }, { width: `${next}px` }], { duration: FOLD_S * 1000, easing: cssEase(FOLD_EASE) });' in bar
    assert "el.animate([{ transform: `translateX(${a - b + now}px)` }, { transform: \"translateX(0)\" }]" in bar
    shell = (SRC / "shell" / "Shell.tsx").read_text(encoding="utf-8")
    assert "const BAR_GAP = 8, DOCK_BORDER = 1;" in shell   # 8 px since 2026-12-01 (tests/test_ui_bar_gap_missing.py)
    assert "open: DOCK_BOTTOM + DOCK_H + 2 * DOCK_BORDER + BAR_GAP" in shell and "DOCK_LABEL_ZONE" not in shell

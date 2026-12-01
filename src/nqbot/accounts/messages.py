"""Plain error messages for the account form (owner 2026-11-30): every message names the field as the panel shows it and
says how to fix it, instead of pydantic's raw text ("Input should be a valid string"). One builder for pydantic's errors
(`plain`) and the labels the derived checks in derive.py use (`label`).

The labels follow the form (ui/web/src/pages/accounts/fields.ts; a test keeps the two in step) and, for the fields the
Settings page edits, Settings' labels."""
from __future__ import annotations

from typing import Any

# field → (label as the panel shows it, kind). Kinds: text, money, pct, int, number, date, bool, choice, list, other.
FIELDS: dict[str, tuple[str, str]] = {
    # the account (fields.ts "account")
    "name": ("Name", "text"), "firm": ("Firm", "text"), "phase": ("Phase", "choice"), "active": ("Active", "bool"),
    "status": ("Status", "choice"), "started": ("Started", "date"), "ended": ("Ended", "date"), "demo": ("Demo account", "bool"),
    "traderspost_webhook_env": ("Webhook variable", "text"), "sim_fills": ("Sim fills", "bool"),
    # targets & caps
    "profit_cap_mode": ("Daily profit limit", "choice"), "consistency_pct": ("Consistency", "pct"),
    "profit_target_usd": ("Profit target", "money"), "stop_at_target": ("Stop at target", "bool"),
    "funded_buffer_usd": ("Funded buffer", "money"), "payout_min_usd": ("Payout min", "money"),
    "payout_max_usd": ("Payout max", "money"), "payout_target_usd": ("Payout target", "money"),
    "payout_profit_since_last_usd": ("Profit needed since the last payout", "money"),
    "payout_pct_of_profit": ("Payout share of profit", "pct"), "payout_profit_days_min": ("Profitable days per payout cycle", "int"),
    "payout_profit_day_min_usd": ("…each with at least", "money"), "payout_wait_calendar_days": ("Payout wait", "int"),
    "first_funded_trade_date": ("First funded trade", "date"), "last_payout_date": ("Last payout date", "date"),
    "payout_clock_hold": ("While the payout clock runs", "choice"), "profit_split_pct": ("Profit split", "pct"),
    "payout_cap_group": ("Payout cap group", "text"), "payout_cap_group_usd": ("Group's cumulative cap", "money"),
    "copied_accounts": ("Copied accounts", "int"), "auto_protect_within_usd": ("Auto-protect within", "money"),
    "payouts_taken": ("Payouts taken", "int"), "after_first_payout": ("After the first payout", "other"),
    "firm_balance_from_zero": ("Firm shows the balance from $0", "bool"), "flip_hold_max_sec": ("Flipping: trades held ≤", "number"),
    "flip_profit_share_max": ("…firm's share limit", "pct"), "flip_profit_share_warn": ("…warn above", "pct"),
    # drawdown & losses
    "start_balance_usd": ("Start balance", "money"), "drawdown_usd": ("Max drawdown", "money"),
    "drawdown_type": ("Drawdown type", "choice"), "drawdown_lock_usd": ("Floor locks at", "money"),
    "drawdown_lock_trigger": ("Locks when", "choice"), "dll_enabled": ("Daily loss limit", "bool"),
    "firm_daily_loss_limit_usd": ("Firm's daily loss limit", "money"), "bot_daily_loss_cap_usd": ("Bot daily loss cap", "money"),
    "max_losses_per_day": ("Max losses per day", "int"),
    # firm rules
    "min_trading_days": ("Minimum trading days", "int"), "max_inactive_days": ("Max inactive days", "int"),
    "payout_min_days": ("Payout minimum days", "int"), "commission_per_mini_rt": ("Commission per NQ", "money"),
    "commission_per_micro_rt": ("Commission per MNQ", "money"),
    # position limits
    "max_trades_per_day": ("Max trades per day", "int"), "max_minis": ("Max minis", "int"), "max_micros": ("Max micros", "int"),
    "micro_mini_ratio": ("Micros per mini", "int"), "max_contracts_total": ("Total contracts (counted alike)", "int"),
    "allow_micros": ("Micros allowed", "bool"), "allow_mixed": ("Mixing allowed", "bool"),
    "scaling_tier_update": ("Scaling tier updates", "choice"), "scaling_tiers": ("Scaling plan", "list"),
    # sizing & trade rules
    "max_risk_fraction_divisor": ("Risk fraction of the drawdown", "choice"), "risk_usd_per_trade": ("Risk per trade", "money"),
    "flat_by": ("Flat by", "text"), "breakeven_enabled": ("Breakeven", "bool"), "lives_mode": ("Lives mode", "bool"),
    "last_life_top_pct": ("Last-life cutoff", "other"), "max_loss_run_rate": ("Max loss-run rate", "pct"),
    # the Settings page's fields (its own labels)
    "risk_profile": ("Risk profile", "choice"), "custom_risk_usd": ("Risk per trade (Custom)", "money"),
    "min_ev_r": ("Min EV", "number"), "min_target_prob": ("Min probability of the target", "pct"),
    "lambda_risk_penalty": ("λ, risk penalty", "number"),
    # kept by the panel itself (not typed in a form; a hand-edited account file can still break them)
    "draft": ("Draft", "bool"), "preset": ("Preset", "text"), "payouts": ("Payouts", "list"),
    "pending_risk": ("Pending risk change", "other"), "evaluation_fee_usd": ("Evaluation fee", "money"),
    "evaluation_fee_billing": ("Evaluation fee billing", "choice"), "activation_fee_usd": ("Activation fee", "money"),
}

# the fields inside a list or a group: where they appear in the form
NESTED: dict[str, dict[str, tuple[str, str]]] = {
    "scaling_tiers": {"min_profit_usd": ("From profit", "money"), "max_minis": ("Max minis", "int"),
                      "max_micros": ("Max micros", "int"), "max_contracts_total": ("Total", "int")},
    "after_first_payout": {"profit_cap_mode": ("Mode", "choice"), "profit_target_usd": ("Profit target", "money"),
                           "consistency_pct": ("Consistency", "pct")},
    "payouts": {"date": ("Date", "date"), "amount_usd": ("Amount", "money"), "accounts": ("Accounts", "int")},
    "pending_risk": {"max_risk_fraction_divisor": ("Fraction", "choice"), "risk_usd_per_trade": ("Risk per trade", "money"),
                     "confirmed_utc": ("Confirmed", "text")},
}

# the segmented controls' option labels (the form's), for "pick one of …"
OPTIONS: dict[str, dict[str, str]] = {
    "phase": {"evaluation": "Evaluation", "funded": "Funded"},
    "status": {"active": "Active", "passed": "Passed", "failed": "Failed", "closed": "Closed"},
    "profit_cap_mode": {"consistency": "Consistency rule", "none": "None"},
    "payout_clock_hold": {"off": "Off", "pause": "Pause", "protect": "Protect"},
    "drawdown_type": {"eod_trailing": "EOD trailing", "static": "Static"},
    "drawdown_lock_trigger": {"floor": "The floor gets there", "first_payout": "First payout", "floor_or_first_payout": "Whichever first"},
    "scaling_tier_update": {"intraday": "Intraday", "eod": "End of day"},
    "max_risk_fraction_divisor": {"2": "1/2", "3": "1/3", "4": "1/4"},
    "risk_profile": {"aggressive": "Aggressive", "normal": "Normal", "conservative": "Conservative", "protect": "Protect", "custom": "Custom"},
    "evaluation_fee_billing": {"one_time": "One time"},
}

# how to fix a text (or special) field, whatever went wrong with it
HOW: dict[str, str] = {
    "name": "use lowercase letters and digits only, e.g. mffur1",
    "firm": "enter the firm's name, e.g. MyFundedFutures",
    "traderspost_webhook_env": "enter a name like TP_WEBHOOK_MFFUR1, not the URL",
    "payout_cap_group": "enter a short group name shared by the accounts it covers, e.g. lucid, or leave it blank",
    "flat_by": "enter a time as HH:MM, 24-hour ET, e.g. 15:59",
    "last_life_top_pct": "choose Auto, or enter a share above 0 and up to 100 %",
    "max_risk_fraction_divisor": "pick 1/2, 1/3 or 1/4 of the drawdown",
    "preset": "pick the preset again from the preset menu",
    "after_first_payout": "switch it off, or fill in its mode, profit target and consistency",
    "scaling_tiers": "add the plan's tiers again, or remove the plan",
    "payouts": "the panel keeps this list; restore the account file from its backup",
    "pending_risk": "the panel keeps this; cancel the pending change and set the risk again",
}


def label(path: str | tuple[Any, ...]) -> str:
    """The field as the panel names it: 'Webhook variable', 'Scaling plan, tier 2, Max minis'."""
    parts = path.split(".") if isinstance(path, str) else [str(p) for p in path]
    top = parts[0] if parts else "account"
    if top in ("account", ""):
        return "This account"
    base = FIELDS.get(top, (top.replace("_", " ").capitalize(), "other"))[0]
    rest = parts[1:]
    if not rest:
        return base
    sub = NESTED.get(top, {})
    if rest[0].isdigit():
        n = int(rest[0]) + 1
        where = f"tier {n}" if top == "scaling_tiers" else f"payout {n}" if top == "payouts" else f"item {n}"
        if len(rest) == 1:
            return f"{base}, {where}"
        return f"{base}, {where}, {sub.get(rest[1], (rest[1].replace('_', ' '), ''))[0]}"
    return f"{base}, {sub.get(rest[0], (rest[0].replace('_', ' '), ''))[0]}"


def _kind(parts: list[str]) -> str:
    top = parts[0]
    if len(parts) > 1:
        key = parts[-1] if not parts[-1].isdigit() else ""
        return NESTED.get(top, {}).get(key, ("", "other"))[1]
    return FIELDS.get(top, ("", "other"))[1]


def _limits(parts: list[str]) -> dict[str, float]:
    """The field's own bounds (gt / ge / le), from the model."""
    from nqbot.accounts.schema import Account, CapStage, Payout, PendingRisk, ScalingTier

    model: Any = Account
    name = parts[0]
    if len(parts) > 1:
        model = {"scaling_tiers": ScalingTier, "after_first_payout": CapStage, "payouts": Payout, "pending_risk": PendingRisk}.get(parts[0])
        name = parts[-1]
    f = getattr(model, "model_fields", {}).get(name) if model else None
    out: dict[str, float] = {}
    for m in getattr(f, "metadata", []) or []:
        for k in ("gt", "ge", "le", "lt"):
            if getattr(m, k, None) is not None:
                out[k] = float(getattr(m, k))
    return out


def _optional(parts: list[str]) -> bool:
    from nqbot.accounts.schema import Account

    if len(parts) > 1:
        return parts[-1] in ("min_profit_usd", "max_contracts_total")
    f = Account.model_fields.get(parts[0])
    return f is not None and not f.is_required() and f.default is None


def _num(v: float) -> str:
    return f"{v:,.0f}" if float(v).is_integer() else f"{v:,.2f}"


def _number_fix(parts: list[str], kind: str) -> str:
    lim = _limits(parts)
    blank = ", or leave it blank" if _optional(parts) else ""
    if kind == "money":
        if "gt" in lim:
            return f"enter a dollar amount above ${_num(lim['gt'])}{blank}"
        if "ge" in lim:
            return f"enter a dollar amount of ${_num(lim['ge'])} or more{blank}"
        return f"enter a dollar amount{blank}"
    if kind == "pct":
        lo = "above 0" if lim.get("gt") == 0 else "from 0" if "ge" in lim else ""
        hi = "up to 100" if lim.get("le") == 1 else ""
        rng = f"{lo} and {hi}" if lo == "above 0" and hi else "from 0 to 100" if lo and hi else lo or hi
        return f"enter a percentage{(' ' + rng) if rng else ''} (e.g. 30 for 30 %){blank}"
    if kind == "int":
        lo = lim.get("ge", (lim["gt"] + 1) if "gt" in lim else None)
        return f"enter a whole number{f' of {_num(lo)} or more' if lo is not None else ''}{blank}"
    if "gt" in lim:
        return f"enter a number above {_num(lim['gt'])}{blank}"
    if "ge" in lim:
        return f"enter a number of {_num(lim['ge'])} or more{blank}"
    return f"enter a number{blank}"


def _choices(parts: list[str], ctx: dict[str, Any]) -> str:
    key = parts[-1] if len(parts) > 1 and not parts[-1].isdigit() else parts[0]
    opts = OPTIONS.get(key) or OPTIONS.get(parts[0])
    if opts:
        names = list(opts.values())
    else:
        names = [x.strip(" '") for x in str(ctx.get("expected", "")).replace(" or ", ", ").split(",") if x.strip(" '")]
    if not names:
        return "pick one of its options"
    return "pick " + (names[0] if len(names) == 1 else ", ".join(names[:-1]) + " or " + names[-1])


def fix(parts: list[str], err_type: str = "", ctx: dict[str, Any] | None = None) -> str:
    """How to fix the field (no label)."""
    ctx = ctx or {}
    key = parts[0]
    if len(parts) == 1 and key in HOW:
        return HOW[key]
    kind = _kind(parts)
    if kind in ("money", "pct", "int", "number"):
        return _number_fix(parts, kind)
    if kind == "date":
        return "enter a date as YYYY-MM-DD, e.g. 2026-11-30" + (", or leave it blank" if _optional(parts) else "")
    if kind == "bool":
        return "switch it on or off"
    if kind == "choice" or err_type in ("literal_error", "enum"):
        return _choices(parts, ctx)
    if kind == "list":
        return HOW.get(key, "add its items again")
    return HOW.get(key, "check the value and enter it again")


def _field_loc(loc: tuple[Any, ...] | list[Any]) -> list[str]:
    """The error's place as field names and list positions only: a union's branch names (`float`, `literal['auto']`)
    and anything else pydantic adds are dropped."""
    parts = [str(x) for x in loc]
    if not parts:
        return parts
    out = [parts[0]]
    for p in parts[1:]:
        if p.isdigit() or p in NESTED.get(parts[0], {}):
            out.append(p)
    return out


def plain(err: dict[str, Any]) -> tuple[str, str]:
    """(field path, plain message) for one pydantic error."""
    raw = [str(x) for x in err.get("loc", ())]
    loc = raw if err.get("type") == "extra_forbidden" else _field_loc(raw)
    path = ".".join(loc) or "account"
    t = str(err.get("type", ""))
    if t == "extra_forbidden":
        return path, f"{label(loc)}: not an account field; remove it from the account file"
    if not loc:
        return path, f"This account: {str(err.get('msg', '')).removeprefix('Value error, ')}"
    how = fix(loc, t, err.get("ctx") or {})
    if t == "missing":
        return path, f"{label(loc)}: required; {how}"
    return path, f"{label(loc)}: {how}"


def secret(where: str) -> tuple[str, str]:
    """A value that looks like a URL, key or login (schema.refuse_secrets)."""
    top = where.split(".")[0].split("[")[0] or "account"
    parts = [top] + [p for p in where.replace("[", ".").replace("]", "").split(".")[1:] if p]
    return top, (f"{label(parts)}: this looks like a URL, key or login; keep secrets in .env and store only the "
                 "variable name here")

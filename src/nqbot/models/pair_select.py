"""Selection and the per-fold choices of the pair scorer (SPEC §6.3, §6.4, §6.5b, §7 rule 2 per-fold steps (1)-(2), §7
rule 3b, §7.1 Which entry style trades; step 15 part 2, owner 2026-12-06, SPEC §13 Q-dryrun15 (20)).

- **EV (§6.3, §6.6):** `P_target x net RR - P_stop + P_timeout x E[R | timeout]` (+ `P_be x R_be` under a breakeven
  rule; `R_be` = the MNQ breakeven offset at default costs net of commission and `exit_slippage_ticks`, per micro).
- **Decision-point candidate (§6.3 (1)):** at each decision point, the pair with the highest raw EV among its pairs at
  net RR >= 1:1 at default costs; the fixed 1:2.5 baseline rows train the scorer but are never a candidate (§6.3
  Proof). Ties: the first pair in row order.
- **Sequential run (§7 rule 3b, the `gate_account`):** one account, the days in order; a candidate is sent only if it
  passes the thresholds (raw scores at default costs, λ = 0, per-fold steps (1)-(2): `tuning_start`) and the account is
  free; a fill keeps the account busy to its exit under the run's breakeven rule, an unfilled entry to its removal;
  each touch group trades at most once (after a fill); `no_book` entries are skipped and counted (as
  `tuning/policy.simulate`, step 13c). **Same moment (§7.1):** candidates with the same `decision_ts` go highest EV
  first, but the owner's ranking (a = b > c > d) decides among those within `style_tie_ev_r` of the best.
- **Money score (§6.5b):** mean total R per month − one standard error (whole-session day-block bootstrap,
  `tune_13.bootstrap_replicates`, as every step-15 interval, Q-dryrun15 (12)), subject to the `max_loss_run_rate`
  limit at the gate account: over day-block bootstrap paths (`bootstrap_paths`), the share of L-trade windows of the
  chronological trade sequence that are all full losses (a stop with R <= −0.9; L = 3 at the gate account's 1/3) must
  be at most `gate_account.max_three_loss_rate`.
- **Choices:** the setting with the highest money score among those meeting the limit; ties to the earlier grid entry
  (`style_set_grid`: all styles first; `be_trigger`: `none` first); if none meets the limit, the first entry stays and
  the choice is flagged (the threshold sweep then decides whether the fold trades).
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

import numpy as np

from nqbot.labeler.costs import MNQ_USD_TICK, be_ticks
from nqbot.tuning import stats
from nqbot.tuning.policy import STYLE_RANK

FULL_LOSS_R = -0.9          # §6.5b: a full loss = a stop outcome with account R <= -0.9
GATE_RUN_TRADES = 3         # §6.5b: the gate account sits at 1/3 risk, so its runs are 3 trades
MIN_RR = 1.0                # §6.3: the 1:1 floor
EPS = 1e-9


def r_be(risk_per_micro: np.ndarray, settings: dict[str, Any]) -> np.ndarray:
    """§6.6 R_be per pair: (the breakeven offset in ticks − `exit_slippage_ticks`) x $0.50 − commission, per micro."""
    c = float(settings["default_commission_per_micro_rt"])
    off = be_ticks(c, float(settings["be_offset_ticks"]))
    usd = (off - float(settings["exit_slippage_ticks"])) * MNQ_USD_TICK - c
    return usd / np.asarray(risk_per_micro, dtype=np.float64)


def ev(P: np.ndarray, net_rr: np.ndarray, e_timeout: np.ndarray, rbe: np.ndarray | None = None) -> np.ndarray:
    P = np.asarray(P, dtype=np.float64)
    out = P[:, 0] * net_rr - P[:, 1] + P[:, 2] * np.nan_to_num(e_timeout)
    if P.shape[1] > 3:
        out = out + P[:, 3] * rbe
    return out


def candidates(pdec: np.ndarray, evs: np.ndarray, eligible: np.ndarray) -> np.ndarray:
    """Pair indices: each decision point's highest-EV pair among `eligible` (ties: the lower index)."""
    sel = np.flatnonzero(eligible)
    if not len(sel):
        return sel
    order = np.lexsort((sel, -evs[sel], pdec[sel]))
    s = sel[order]
    first = np.r_[True, pdec[s][1:] != pdec[s][:-1]]
    return s[first]


def eligible_pairs(net_rr: np.ndarray, is_baseline: np.ndarray, style: np.ndarray, styles) -> np.ndarray:
    """§6.3: net RR >= 1:1 at default costs, not the baseline row, a style of the set."""
    return (net_rr >= MIN_RR - EPS) & ~is_baseline & np.isin(style, list(styles))


def _same_moment(group: list[dict], tie: float) -> list[dict]:
    """§7.1: highest EV first; within `tie` of the best, the owner's ranking (then EV)."""
    left = sorted(group, key=lambda c: (-c["ev"], c["firing_n"], c["decision_id"]))
    out = []
    while left:
        top = left[0]["ev"]
        near = [c for c in left if c["ev"] >= top - tie - EPS]
        pick = min(near, key=lambda c: (STYLE_RANK[c["style"]], -c["ev"], c["firing_n"], c["decision_id"]))
        out.append(pick)
        left.remove(pick)
    return out


def simulate(cands: list[dict[str, Any]], tie: float) -> list[dict[str, Any]]:
    """The entries sent, in order: {day, decision_id, event_id, style, filled, r, out, no_book}. Each candidate: day,
    decision_ts, style, firing_n, decision_id, event_id, touch_group_id, fill_status, removal_t, t_exit, r, out, ev."""
    by_day: dict[str, list[dict]] = defaultdict(list)
    for c in cands:
        by_day[str(c["day"])].append(c)
    trades: list[dict[str, Any]] = []
    for day in sorted(by_day):
        moments: dict[int, list[dict]] = defaultdict(list)
        for c in by_day[day]:
            moments[int(c["decision_ts"])].append(c)
        busy_until = None
        traded: set[str] = set()
        for t in sorted(moments):
            for c in _same_moment(moments[t], tie):
                if (busy_until is not None and t < busy_until) or c["touch_group_id"] in traded:
                    continue
                base = {"day": day, "decision_id": c["decision_id"], "event_id": c["event_id"], "style": c["style"]}
                if c["fill_status"] == "no_book":
                    trades.append({**base, "filled": False, "r": 0.0, "out": None, "no_book": True})
                    continue
                if c["fill_status"] == "filled":
                    busy_until = int(c["t_exit"])
                    traded.add(c["touch_group_id"])
                    trades.append({**base, "filled": True, "r": float(c["r"]), "out": c["out"], "no_book": False})
                else:
                    busy_until = int(c["removal_t"])
                    trades.append({**base, "filled": False, "r": 0.0, "out": None, "no_book": False})
    return trades


def per_day(trades: list[dict[str, Any]], days: list[str]) -> np.ndarray:
    tot: dict[str, float] = defaultdict(float)
    for t in trades:
        if t["filled"]:
            tot[t["day"]] += t["r"]
    return np.array([tot.get(d, 0.0) for d in days])


def money_score(trades: list[dict[str, Any]], days: list[str], n_months: float, reps: int,
                seed: int = stats.SEED) -> dict[str, float]:
    """§6.5b: {point: total R per month, se, money: point − se} (whole sessions resampled)."""
    x = per_day(trades, days)
    point = float(x.sum() / n_months)
    if not len(x):
        return {"point": point, "se": 0.0, "money": point}
    boot = x[stats.draws(len(x), reps, seed)].sum(axis=1) / n_months
    se = float(np.std(boot, ddof=1)) if reps > 1 else 0.0
    return {"point": point, "se": se, "money": point - se}


def _full_losses_by_day(trades: list[dict[str, Any]], days: list[str]) -> list[np.ndarray]:
    seq: dict[str, list[bool]] = defaultdict(list)
    for t in trades:
        if t["filled"]:
            seq[t["day"]].append(t["out"] == "stop" and t["r"] <= FULL_LOSS_R + EPS)
    return [np.array(seq.get(d, []), dtype=bool) for d in days]


def run_share(flags: np.ndarray, L: int) -> tuple[int, int]:
    """(all-full-loss windows, windows) over the overlapping L-trade windows of one sequence."""
    n = len(flags) - L + 1
    if n <= 0:
        return 0, 0
    c = np.convolve(flags.astype(int), np.ones(L, dtype=int), mode="valid")
    return int((c == L).sum()), int(n)


def loss_run_rate(trades: list[dict[str, Any]], days: list[str], L: int, paths: int, seed: int = stats.SEED
                  ) -> dict[str, float]:
    """§6.5b: the share of L-trade windows that are all full losses, on the actual sequence and averaged over
    day-block bootstrap paths (whole sessions drawn with replacement, trades in each drawn day's order)."""
    per = _full_losses_by_day(trades, days)
    a, n = run_share(np.concatenate(per) if per else np.zeros(0, bool), L)
    actual = a / n if n else 0.0
    if not per:
        return {"actual": actual, "boot": 0.0}
    shares = []
    for row in stats.draws(len(per), paths, seed):
        seq = np.concatenate([per[i] for i in row])
        a, n = run_share(seq, L)
        if n:
            shares.append(a / n)
    return {"actual": actual, "boot": float(np.mean(shares)) if shares else 0.0}


def evaluate(trades: list[dict[str, Any]], days: list[str], n_months: float, settings: dict[str, Any]
             ) -> dict[str, Any]:
    reps = int(settings["tune_13"]["bootstrap_replicates"])
    ga = settings["gate_account"]
    ms = money_score(trades, days, n_months, reps)
    lr = loss_run_rate(trades, days, GATE_RUN_TRADES, int(settings["bootstrap_paths"]))
    filled = [t for t in trades if t["filled"]]
    return {**ms, "loss_run": lr["boot"], "loss_run_actual": lr["actual"],
            "meets_limit": bool(lr["boot"] <= float(ga["max_three_loss_rate"]) + EPS),
            "trades": len(filled), "sent": len(trades), "no_book": sum(1 for t in trades if t.get("no_book")),
            "r_per_trade": float(np.mean([t["r"] for t in filled])) if filled else 0.0}


def choose(table: list[dict[str, Any]]) -> tuple[int, bool]:
    """(the chosen entry's index, flagged): the highest money score among those meeting the limit, ties to the earlier
    entry; none meeting it: the first entry, flagged."""
    ok = [i for i, r in enumerate(table) if r["meets_limit"]]
    if not ok:
        return 0, True
    return min(ok, key=lambda i: (-table[i]["money"], i)), False

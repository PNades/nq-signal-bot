"""Step-14c trade-context features (owner 2026-12-04, SPEC §13 Q-step14c; feature_spec F11.8-F11.13).

The owner's review round `r20261123-ba2b9d-s1` named readings the models had no column for. Every one is signed to the
trade (d = +1 long, -1 short) and known at t (data with known time <= t only); the structure model reads them at the
touch and the pair scorer at `decision_ts` (`SessionFeatures.row`, the same code):

- F11.8 VWAP / band distance (the Q-trenddir correction): for the 09:30 and 18:00 anchors, `vwap<A>_dist_trade_atr` =
  d·(price − VWAP)/ATR and `vwap<A>_z_trade` = d·(price − VWAP)/σ (band units: ±1, ±2 = the band lines; null while
  σ = 0);
- F11.9 recent direction: `ib_side_vs_trade` (+1 past the IB extreme on the trade's side by more than its band
  half-width, −1 past the other, 0 otherwise; null before the 10:00 lock; the 10:30 move followed), `move_60_trade_atr`
  = d·(price − the last price at t − `recent_move_min`)/ATR (null until that time is at or after 09:30), and
  `value_accept_trade_min` = the run of consecutive closed 1-minute bars up to t whose close lay outside the developing
  daily value area as of that bar's close, + on the trade's side (long above VAH, short below VAL), − on the other,
  0 when the last closed bar closed inside;
- F11.10 retracement: the F3.10 zigzag (`rotation_min_pts` × ATR on RTH trades) as known at t, its running swing
  extreme included and no pivot ever confirmed later: the last leg in the trade's direction (the current swing if it
  runs that way, else the leg that ended where the current counter-swing began); `pullback_depth_atr` = d·(leg extreme
  − price)/ATR, `pullback_frac` = that depth ÷ the leg's length, `min_since_swing_extreme`;
- F11.11 range position: `day_range_pos_trade` in the RTH high–low so far and `dev_va_pos_trade` between today's
  developing VAL and VAH (null outside the value area, where `va_depth` already reads; owner condition 2026-12-04), both
  0 at the trade's own extreme (a long at the low, a short at the high) and 1 at the other;
- F11.12 / F11.13 come from the Skylit engine (`SkylitSession.trade_maps`) and the zone's members (`em_outward`).
"""

from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass
from typing import Any

import numpy as np

from nqbot.features.session_tape import MIN_NS

VWAP_ANCHORS = ("vwap0930", "vwap18")
EM_UP = ("em_up1", "em_up2")
EM_DN = ("em_dn1", "em_dn2")
COLUMNS = (*(f"{a}_{k}" for a in VWAP_ANCHORS for k in ("dist_trade_atr", "z_trade")),
           "ib_side_vs_trade", "move_60_trade_atr", "value_accept_trade_min",
           "pullback_depth_atr", "pullback_frac", "min_since_swing_extreme",
           "day_range_pos_trade", "dev_va_pos_trade",
           "rolls_with_trade", "rolls_against_trade", "maps_pinned_at_king", "em_outward")


@dataclass(frozen=True)
class Swing:
    """The zigzag's state after one trade: `d` the swing direction (0 before the first move of the threshold), `ext` its
    running extreme, `piv` the extreme where the current swing began (confirmed), `prev` the one before it."""
    d: int
    ext: float
    t_ext: int
    piv: float | None
    t_piv: int | None
    prev: float | None


def zigzag_states(ts: np.ndarray, p: np.ndarray, thr: float | None) -> tuple[list[int], list[Swing]]:
    """The F3.10 zigzag (`daytype_rows.zigzag_times`, the same rule) recording its state at each trade that changes it.
    Causal: the state at a trade depends only on that trade and earlier ones."""
    times: list[int] = []
    states: list[Swing] = []
    if not len(p) or not thr or thr <= 0:
        return times, states
    keep = np.r_[True, p[1:] != p[:-1]]
    ts, p = ts[keep], p[keep]
    start = float(p[0])
    hi = lo = start
    t_hi = t_lo = int(ts[0])
    d, ext, t_ext = 0, start, int(ts[0])
    piv = prev = None
    t_piv = None
    for t, x in zip(ts.tolist(), p.tolist()):
        t = int(t)
        changed = False
        if d == 0:
            if x > hi:
                hi, t_hi = x, t
            if x < lo:
                lo, t_lo = x, t
            if x - start >= thr:
                d, ext, t_ext, piv, t_piv, changed = 1, hi, t_hi, lo, t_lo, True
            elif start - x >= thr:
                d, ext, t_ext, piv, t_piv, changed = -1, lo, t_lo, hi, t_hi, True
        elif d > 0:
            if x > ext:
                ext, t_ext, changed = x, t, True
            elif ext - x >= thr:
                prev, piv, t_piv = piv, ext, t_ext
                d, ext, t_ext, changed = -1, x, t, True
        else:
            if x < ext:
                ext, t_ext, changed = x, t, True
            elif x - ext >= thr:
                prev, piv, t_piv = piv, ext, t_ext
                d, ext, t_ext, changed = 1, x, t, True
        if changed:
            if times and times[-1] == t:      # several trades in one timestamp: the last state stands
                states[-1] = Swing(d, ext, t_ext, piv, t_piv, prev)
            else:
                times.append(t)
                states.append(Swing(d, ext, t_ext, piv, t_piv, prev))
    return times, states


def pullback(swing: Swing | None, direction: int, price: float | None, t: int,
             atr: float | None) -> dict[str, Any]:
    """F11.10 from the zigzag's state at t."""
    out = {"pullback_depth_atr": None, "pullback_frac": None, "min_since_swing_extreme": None}
    if swing is None or swing.d == 0 or price is None or not direction:
        return out
    if swing.d == direction:          # the current swing runs the trade's way: its running extreme
        extreme, t_extreme, start = swing.ext, swing.t_ext, swing.piv
    else:                             # the leg that ended where the counter-swing began
        extreme, t_extreme, start = swing.piv, swing.t_piv, swing.prev
    if extreme is None or t_extreme is None:
        return out
    depth = direction * (extreme - price)
    out["pullback_depth_atr"] = None if not atr else depth / atr
    leg = None if start is None else abs(extreme - start)
    out["pullback_frac"] = None if not leg else depth / leg
    out["min_since_swing_extreme"] = (t - t_extreme) / MIN_NS
    return out


def position(price: float | None, lo: float | None, hi: float | None, direction: int,
             inside_only: bool = False) -> float | None:
    """F11.11: (price − lo)/(hi − lo) mirrored for a short, so 0 = the trade's own extreme; null for an empty span (and,
    with `inside_only`, for a price outside [lo, hi], edges inside)."""
    if price is None or lo is None or hi is None or hi <= lo or not direction:
        return None
    if inside_only and not (lo <= price <= hi):
        return None
    x = (price - lo) / (hi - lo)
    return x if direction > 0 else 1.0 - x


def side_vs_trade(price: float, lo: float, hi: float, half_width: float, direction: int) -> int:
    """F11.9 `ib_side_vs_trade`: +1 past the extreme on the trade's side by more than the band half-width, −1 past the
    other, 0 otherwise (band edges count as inside)."""
    if price > hi + half_width:
        return direction
    if price < lo - half_width:
        return -direction
    return 0


def em_outward(sub_types: list[str], direction: int) -> int | None:
    """F11.13: 1 if the zone holds an expected-move line and the trade points away from the prior close (a long at an
    EM+ line, a short at an EM− line), 0 if it points toward it, null with no EM member."""
    up = any(s in EM_UP for s in sub_types)
    dn = any(s in EM_DN for s in sub_types)
    if not (up or dn) or not direction:
        return None
    return int((direction > 0 and up) or (direction < 0 and dn))


def value_sides(cs) -> tuple[np.ndarray, np.ndarray]:
    """Each closed 1-minute bar's end and its close against the developing daily value area as of that end: +1 above
    VAH, −1 below VAL, 0 inside or with no profile yet."""
    b = cs.bars_1m
    if cs.daily is None or not len(b.start):
        return np.zeros(0, dtype=np.int64), np.zeros(0, dtype=np.int8)
    ends = (b.start + b.length_ns).astype(np.int64)
    side = np.zeros(len(ends), dtype=np.int8)
    for k, (e, c) in enumerate(zip(ends.tolist(), b.close.tolist())):
        s = cs.daily.at(int(e))
        if s is not None:
            side[k] = 1 if c > s.vah else -1 if c < s.val else 0
    return ends, side


def run_lengths(side: np.ndarray) -> np.ndarray:
    """The length of the run of equal non-zero sides ending at each bar (0 for an inside bar)."""
    out = np.zeros(len(side), dtype=np.int64)
    for k in range(len(side)):
        if side[k] != 0:
            out[k] = (out[k - 1] + 1) if k and side[k - 1] == side[k] else 1
    return out


class TradeContext:
    """The F11.8-F11.11 columns of one session (`SessionFeatures.dt`'s RTH trades and the NQ chart session)."""

    def __init__(self, cs, dt, features: dict):
        self.cs, self.f = cs, features
        self.open_ns = dt.open_ns
        self.ts, self.hi_run, self.lo_run = dt.ts, dt.hi_run, dt.lo_run
        thr = None if cs.atr is None else float(features["rotation_min_pts"]) * cs.atr
        self.sw_t, self.sw = zigzag_states(dt.ts, dt.p, thr)
        self.v_end, self.v_side = value_sides(cs)
        self.v_run = run_lengths(self.v_side)
        self.recent_ns = int(features["recent_move_min"]) * MIN_NS
        self.ib_half = float(features["chart_level_half_width"]["ib"])

    def swing_at(self, t: int) -> Swing | None:
        k = bisect_right(self.sw_t, t) - 1
        return self.sw[k] if k >= 0 else None

    def features_at(self, t: int, direction: int, price: float | None) -> dict[str, Any]:
        cs = self.cs
        atr = cs.atr
        out: dict[str, Any] = {k: None for k in COLUMNS if k not in
                               ("rolls_with_trade", "rolls_against_trade", "maps_pinned_at_king", "em_outward")}
        if price is None or not direction:
            return out
        d = direction
        for a in VWAP_ANCHORS:
            v = cs.vwap[a].at(t) if a in cs.vwap else None
            if v is None:
                continue
            gap = d * (price - v[0])
            out[f"{a}_dist_trade_atr"] = None if not atr else gap / atr
            out[f"{a}_z_trade"] = None if not v[1] else gap / v[1]
        ib = {lv.side: lv.price for lv in cs.opening.ib_at(t)}
        if "high" in ib and "low" in ib:
            out["ib_side_vs_trade"] = side_vs_trade(price, ib["low"], ib["high"], self.ib_half, d)
        ref_t = t - self.recent_ns
        if ref_t >= self.open_ns and atr:
            ref = cs.tape.last_price_at(ref_t)
            if ref is not None:
                out["move_60_trade_atr"] = d * (price - ref) / atr
        k = int(np.searchsorted(self.v_end, t, side="right"))
        if k:
            out["value_accept_trade_min"] = int(self.v_side[k - 1]) * d * int(self.v_run[k - 1])
        if t >= self.open_ns:
            out.update(pullback(self.swing_at(t), d, price, t, atr))
            n = int(np.searchsorted(self.ts, t, side="right"))
            if n:
                out["day_range_pos_trade"] = position(price, float(self.lo_run[n - 1]), float(self.hi_run[n - 1]), d)
        snap = cs.daily.at(t) if cs.daily is not None else None
        if snap is not None:
            out["dev_va_pos_trade"] = position(price, snap.val, snap.vah, d, inside_only=True)
        return out

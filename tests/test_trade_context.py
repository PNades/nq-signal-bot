"""Step-14c trade-context features (owner 2026-12-04, SPEC §13 Q-step14c; feature_spec F11.8-F11.13): hand-built
examples for each column, and the zigzag's no-lookahead check (owner condition: a pivot confirmed later never changes
an earlier value)."""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np
from pytest import approx

from nqbot.config import load_features
from nqbot.features import skylit_session as sks
from nqbot.features import trade_context as tc
from nqbot.features.session_tape import MIN_NS

NS = 10**9
T0 = 1_760_000_000 * NS          # a 09:30 open, ns
LONG, SHORT = 1, -1


def zz(path, thr=10.0):
    ts = np.array([T0 + s * NS for s, _ in path], dtype=np.int64)
    p = np.array([x for _, x in path], dtype=float)
    return tc.zigzag_states(ts, p, thr)


def swing_at(times, states, sec):
    k = int(np.searchsorted(np.array(times, dtype=np.int64), T0 + sec * NS, side="right")) - 1
    return states[k] if k >= 0 else None


# an up leg 100 -> 120, a pullback to 112 (8 < 10: no reversal yet), then 108 confirms 120 as a pivot
PATH = [(0, 100.0), (10, 105.0), (20, 115.0), (30, 120.0), (40, 112.0), (50, 108.0)]


def test_f1110_long_pullback_inside_an_up_swing():
    times, states = zz(PATH)
    s = swing_at(times, states, 40)
    out = tc.pullback(s, LONG, 112.0, T0 + 45 * NS, atr=4.0)
    assert out["pullback_depth_atr"] == approx(2.0)          # 120 - 112 = 8 = 2 ATR
    assert out["pullback_frac"] == approx(0.4)               # 8 of the 20-point leg 100 -> 120
    assert out["min_since_swing_extreme"] == approx(15 / 60)
    # a short at that moment: the last down leg is unknown (the first swing was up): depth from the swing's start only
    out = tc.pullback(s, SHORT, 112.0, T0 + 45 * NS, atr=4.0)
    assert out["pullback_depth_atr"] == approx(3.0) and out["pullback_frac"] is None   # 112 - 100 = 12


def test_f1110_after_the_reversal_the_long_reads_the_completed_up_leg():
    times, states = zz(PATH)
    s = swing_at(times, states, 50)
    assert (s.d, s.piv, s.prev, s.ext) == (-1, 120.0, 100.0, 108.0)
    out = tc.pullback(s, LONG, 108.0, T0 + 50 * NS, atr=4.0)
    assert out["pullback_depth_atr"] == approx(3.0) and out["pullback_frac"] == approx(0.6)
    out = tc.pullback(s, SHORT, 108.0, T0 + 50 * NS, atr=4.0)
    assert out["pullback_depth_atr"] == approx(0.0) and out["pullback_frac"] == approx(0.0)


def test_f1110_no_lookahead_a_later_confirmation_never_changes_an_earlier_value():
    # owner condition 2026-12-04: the values at each earlier time are identical whether or not later trades (which
    # confirm 120 as a pivot, then extend the down swing) exist
    full = PATH + [(60, 101.0), (70, 99.0), (80, 111.0)]
    tf, sf = zz(full)
    for cut in range(1, len(full) + 1):
        tp, sp = zz(full[:cut])
        for sec in range(0, full[cut - 1][0] + 1, 5):
            for d in (LONG, SHORT):
                price = next(x for s, x in reversed(full[:cut]) if s <= sec)
                a = tc.pullback(swing_at(tp, sp, sec), d, price, T0 + sec * NS, 4.0)
                b = tc.pullback(swing_at(tf, sf, sec), d, price, T0 + sec * NS, 4.0)
                assert a == b, (cut, sec, d)


def test_f1110_no_swing_before_the_first_threshold_move():
    times, states = zz([(0, 100.0), (10, 104.0), (20, 97.0)])
    assert times == [] and tc.pullback(swing_at(times, states, 20), LONG, 97.0, T0, 4.0)["pullback_depth_atr"] is None


def test_f1111_range_and_value_position_signed_to_the_trade():
    assert tc.position(100.0, 100.0, 120.0, LONG) == 0.0            # a long at the low: its own extreme
    assert tc.position(120.0, 100.0, 120.0, SHORT) == 0.0           # a short at the high
    assert tc.position(115.0, 100.0, 120.0, LONG) == approx(0.75)
    assert tc.position(115.0, 100.0, 120.0, SHORT) == approx(0.25)
    assert tc.position(110.0, 110.0, 110.0, LONG) is None           # no range yet
    # the value-area form only inside [VAL, VAH], edges inside (outside, va_depth reads; owner 2026-12-04)
    assert tc.position(121.0, 100.0, 120.0, LONG, inside_only=True) is None
    assert tc.position(120.0, 100.0, 120.0, LONG, inside_only=True) == 1.0


def test_f119_ib_side_vs_trade_by_its_band():
    hw = 2.0
    assert tc.side_vs_trade(123.0, 100.0, 120.0, hw, LONG) == 1     # above the IB high's band: with a long
    assert tc.side_vs_trade(123.0, 100.0, 120.0, hw, SHORT) == -1
    assert tc.side_vs_trade(121.5, 100.0, 120.0, hw, LONG) == 0     # inside the band
    assert tc.side_vs_trade(97.0, 100.0, 120.0, hw, LONG) == -1     # below the IB low: against a long
    assert tc.side_vs_trade(97.0, 100.0, 120.0, hw, SHORT) == 1


def test_f1113_em_outward():
    assert tc.em_outward(["em_up1", "vwap18"], LONG) == 1           # a long at EM +1: away from the prior close
    assert tc.em_outward(["em_up1"], SHORT) == 0                    # a short at EM +1: back toward it
    assert tc.em_outward(["em_dn2"], SHORT) == 1
    assert tc.em_outward(["em_dn2"], LONG) == 0
    assert tc.em_outward(["vwap18", "qqq_node"], LONG) is None
    assert tc.em_outward([], SHORT) is None


def test_f119_value_runs():
    assert tc.run_lengths(np.array([0, 1, 1, -1, -1, -1, 0, 1], dtype=np.int8)).tolist() == [0, 1, 2, 1, 2, 3, 0, 1]


# --- TradeContext on a hand-built session -------------------------------------------------------------------------
class _Tape:
    def __init__(self, trades):
        self.ts = np.array([t for t, _ in trades], dtype=np.int64)
        self.p = np.array([p for _, p in trades], dtype=float)

    def last_price_at(self, t):
        k = int(np.searchsorted(self.ts, t, side="right"))
        return float(self.p[k - 1]) if k else None


def _session():
    # RTH from T0, one trade a minute: 100 at 09:30 up to 130 at 10:00, then back to 118 at 10:40
    mins = list(range(0, 31)) + list(range(31, 71))
    px = [100.0 + m for m in range(0, 31)] + [130.0 - 0.3 * (m - 30) for m in range(31, 71)]
    trades = [(T0 + m * MIN_NS, p) for m, p in zip(mins, px)]
    tape = _Tape(trades)
    hi_run, lo_run = np.maximum.accumulate(tape.p), np.minimum.accumulate(tape.p)
    dt = SimpleNamespace(open_ns=T0, ts=tape.ts, p=tape.p, hi_run=hi_run, lo_run=lo_run)
    vw = {"vwap0930": SimpleNamespace(at=lambda t: (115.0, 5.0) if t >= T0 else None),
          "vwap18": SimpleNamespace(at=lambda t: (110.0, 0.0))}
    ib = [SimpleNamespace(side="high", price=130.0), SimpleNamespace(side="low", price=100.0)]
    opening = SimpleNamespace(ib_at=lambda t: ib if t >= T0 + 30 * MIN_NS else [])
    starts = np.array([T0 + m * MIN_NS for m in range(0, 70)], dtype=np.int64)
    closes = np.array([100.0 + m if m <= 30 else 130.0 - 0.3 * (m - 30) for m in range(0, 70)])
    bars = SimpleNamespace(start=starts, length_ns=MIN_NS, close=closes)
    daily = SimpleNamespace(at=lambda t: SimpleNamespace(val=105.0, vah=120.0))
    cs = SimpleNamespace(atr=10.0, vwap=vw, opening=opening, tape=tape, daily=daily, bars_1m=bars)
    f = {**load_features(), "rotation_min_pts": 0.5}          # a 5-point zigzag at ATR 10
    return tc.TradeContext(cs, dt, f)


def test_f118_to_f1111_on_a_hand_built_session():
    x = _session()
    t = T0 + 70 * MIN_NS                    # last trade 118.3 at 10:40; bars closed through 10:40
    price = 130.0 - 0.3 * 40
    o = x.features_at(t, LONG, price)
    assert o["vwap0930_dist_trade_atr"] == approx((price - 115.0) / 10.0)
    assert o["vwap0930_z_trade"] == approx((price - 115.0) / 5.0)
    assert o["vwap18_dist_trade_atr"] == approx((price - 110.0) / 10.0) and o["vwap18_z_trade"] is None   # σ = 0
    assert o["ib_side_vs_trade"] == 0                                  # inside the 100-130 IB
    assert o["move_60_trade_atr"] == approx((price - 110.0) / 10.0)    # 09:40 was 110
    assert o["day_range_pos_trade"] == approx((price - 100.0) / 30.0)
    assert o["dev_va_pos_trade"] == approx((price - 105.0) / 15.0)
    # the last closed bar (10:39-10:40) closed at 118.3, inside the 105-120 value area
    assert o["value_accept_trade_min"] == 0
    # the zigzag: up from 100 to 130, then down 11.7 > 5: a down swing from 130; the long's last up leg 100 -> 130
    assert o["pullback_frac"] == approx((130.0 - price) / 30.0)
    assert o["min_since_swing_extreme"] == approx(40.0)
    s = x.features_at(t, SHORT, price)
    assert s["vwap0930_dist_trade_atr"] == approx(-(price - 115.0) / 10.0)
    assert s["day_range_pos_trade"] == approx(1 - (price - 100.0) / 30.0)
    assert s["pullback_depth_atr"] == approx(0.0)                      # a short at the down swing's running low


def test_f119_value_acceptance_counts_minutes_held_outside_by_side():
    x = _session()
    t = T0 + 31 * MIN_NS                    # bars 09:51..10:00 closed above VAH 120 (121..130): 10 bars
    assert x.features_at(t, LONG, 130.0)["value_accept_trade_min"] == 10     # long above value: accepted with it
    assert x.features_at(t, SHORT, 130.0)["value_accept_trade_min"] == -10


def test_f119_move_60_is_null_until_its_look_back_is_inside_rth():
    x = _session()
    assert x.features_at(T0 + 59 * MIN_NS, LONG, 120.0)["move_60_trade_atr"] is None
    assert x.features_at(T0 + 60 * MIN_NS, LONG, 120.0)["move_60_trade_atr"] is not None


def test_f1111_before_the_open_rth_columns_are_null():
    x = _session()
    o = x.features_at(T0 - MIN_NS, LONG, 99.0)
    assert o["day_range_pos_trade"] is None and o["pullback_depth_atr"] is None and o["vwap0930_z_trade"] is None
    assert o["ib_side_vs_trade"] is None


# --- F11.12 map readings (SkylitSession.trade_maps on a hand-built engine) ---------------------------------------
def _sky(rolling, last_roll_ns, king, price, r=1.0, blocked=False):
    sides = {k: SimpleNamespace(at=lambda t, k=k: {"rolling": rolling[k], "last_roll_ns": last_roll_ns[k]})
             for k in ("ceiling", "floor")}
    ms = SimpleNamespace(index_at=lambda t: 0, board={"confirmed_king": np.array([king])},
                         mb=SimpleNamespace(r=np.array([r])))
    f = {"node_band": {"QQQ": 0.375, "NDXP": 15, "SPY": 0.5, "SPX": 5}}
    return SimpleNamespace(ms={"QQQ": ms}, nodes={"QQQ": SimpleNamespace(**sides)}, f=f,
                           price=lambda m, t: price, blocked=lambda m, t: blocked)


def test_f1112_rolls_signed_to_the_trade_and_recent_only():
    t, w = 100 * 60 * NS, 15 * 60 * NS
    sky = _sky({"ceiling": True, "floor": False}, {"ceiling": t - 5 * 60 * NS, "floor": None}, 600.0, 610.0)
    o = sks.SkylitSession.trade_maps(sky, t, SHORT, w)
    assert (o["rolls_with_trade"], o["rolls_against_trade"]) == (1, 0)      # a ceiling roll-down helps a short
    o = sks.SkylitSession.trade_maps(sky, t, LONG, w)
    assert (o["rolls_with_trade"], o["rolls_against_trade"]) == (0, 1)
    old = _sky({"ceiling": True, "floor": False}, {"ceiling": t - 20 * 60 * NS, "floor": None}, 600.0, 610.0)
    assert sks.SkylitSession.trade_maps(old, t, SHORT, w)["rolls_with_trade"] == 0   # 20 min ago: not recent


def test_f1112_pinned_at_the_king_band():
    t, w = 0, 15 * 60 * NS
    inside = _sky({"ceiling": False, "floor": False}, {"ceiling": None, "floor": None}, 600.0, 600.3)
    assert sks.SkylitSession.trade_maps(inside, t, LONG, w)["maps_pinned_at_king"] == 1   # within ±0.375
    outside = _sky({"ceiling": False, "floor": False}, {"ceiling": None, "floor": None}, 600.0, 600.5)
    assert sks.SkylitSession.trade_maps(outside, t, LONG, w)["maps_pinned_at_king"] == 0
    blocked = _sky({"ceiling": False, "floor": False}, {"ceiling": None, "floor": None}, 600.0, 600.3, blocked=True)
    assert sks.SkylitSession.trade_maps(blocked, t, LONG, w)["maps_pinned_at_king"] is None   # no map counts

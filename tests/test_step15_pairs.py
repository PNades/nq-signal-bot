"""Step 15 part 2 (owner 2026-12-06, SPEC §12 step 15, §13 Q-dryrun15 (20)): the pair scorer's rows, weights, selection,
choices, calibration, the logistic baseline and the job, on hand-built cases and synthetic build folders only."""

from __future__ import annotations

import json
from datetime import timedelta

import numpy as np
import polars as pl
import pytest

from nqbot.checks import feature_build as fb
from nqbot.checks import step15 as s15
from nqbot.checks import step15_pairs as s15p
from nqbot.models import calibrate as cal
from nqbot.models import inputs as im
from nqbot.models import model_settings
from nqbot.models import pair_baseline as pb
from nqbot.models import pair_data as pdm
from nqbot.models import pair_lgbm as plg
from nqbot.models import pair_select as sel
from nqbot.models import structure as st
from nqbot.tuning import policy
from tests.test_step15 import KEY, LKEY, SEALED_DAY, env, make_build, month_days  # noqa: F401  (env: a fixture)

NS = 10**9


# --- 1. the pair columns -----------------------------------------------------------------------------------------------

def test_obstacles_between_entry_and_target():
    z = dict(z_id=["A", "B", "C", "D", "T"], z_kind=["level", "level", "golden", "level", "level"],
             z_lo=[110.0, 140.0, 120.0, 90.0, 130.0], z_hi=[115.0, 152.0, 125.0, 95.0, 135.0])
    # long from 100 to 150: A counts (wholly between); B reaches past the target; C is golden; D is behind; T is the
    # target zone itself
    assert pdm.obstacles(1, 100.0, 150.0, "T", **z) == (1, 10.0)
    assert pdm.obstacles(1, 100.0, 160.0, None, **z) == (3, 10.0)        # B and T now wholly between
    # short from 160 to 100: B's low 140 > 100 and high 152 < 160 -> counts, as do T and A; first = 160 - 152
    assert pdm.obstacles(-1, 160.0, 100.0, None, **z) == (3, 8.0)
    assert pdm.obstacles(1, 100.0, 105.0, None, **z) == (0, None)
    assert pdm.near_src(1, "B", ["A", "B"], ["chart", "QQQ"], ["NDXP", "chart"]) == "QQQ"
    assert pdm.near_src(-1, "B", ["A", "B"], ["chart", "QQQ"], ["NDXP", "chart"]) == "chart"
    assert pdm.near_src(1, None, ["A"], ["chart"], ["chart"]) is None


def test_the_vectorised_obstacles_equal_the_scalar_rule():
    rng = np.random.default_rng(4)
    zl = {k: [] for k in ("z_id", "z_kind", "z_lo", "z_hi", "z_lo_src", "z_hi_src")}
    direction = []
    for i in range(30):
        n = int(rng.integers(0, 6))
        lo = rng.uniform(50, 150, n)
        zl["z_id"].append([f"z{i}_{j}" for j in range(n)])
        zl["z_kind"].append([("level", "golden")[int(x)] for x in rng.integers(0, 2, n)])
        zl["z_lo"].append(lo.tolist())
        zl["z_hi"].append((lo + rng.uniform(0, 10, n)).tolist())
        zl["z_lo_src"].append(["chart"] * n)
        zl["z_hi_src"].append(["QQQ"] * n)
        direction.append(1 if i % 2 else -1)
    pdec = rng.integers(0, 30, 200)
    ref = np.full(200, 100.0)
    tgt = np.where(np.array(direction)[pdec] > 0, rng.uniform(100, 170, 200), rng.uniform(30, 100, 200))
    tz = [(zl["z_id"][i][0] if zl["z_id"][i] and j % 3 == 0 else None) for j, i in enumerate(pdec)]
    n_obs, first, src = pdm.obstacle_columns(pdec, np.array(direction), ref, tgt, tz, zl)
    for j, i in enumerate(pdec):
        n, f = pdm.obstacles(direction[i], ref[j], tgt[j], tz[j], zl["z_id"][i], zl["z_kind"][i], zl["z_lo"][i],
                             zl["z_hi"][i])
        assert n_obs[j] == n and (np.isnan(first[j]) if f is None else first[j] == pytest.approx(f))
        assert src[j] == pdm.near_src(direction[i], tz[j], zl["z_id"][i], zl["z_lo_src"][i], zl["z_hi_src"][i])


def test_stop_flags():
    assert pdm.stop_flags("1,3") == [1.0, 0.0, 1.0, 0.0] and pdm.stop_flags(None) == [0.0] * 4


# --- 2. weights ----------------------------------------------------------------------------------------------------

def test_pair_weights_count_each_touch_group_once():
    event = np.array(["e1"] * 4 + ["e2"] * 2 + ["e3"] + ["e4"], dtype=object)
    group = np.array(["g1"] * 6 + ["g2"] + ["g3"], dtype=object)
    mask = np.array([True] * 7 + [False])
    w = pdm.pair_weights(event, group, mask)
    assert w[:4].tolist() == [0.125] * 4 and w[4:6].tolist() == [0.25] * 2 and w[6] == 1.0 and w[7] == 0.0
    assert w[:6].sum() == pytest.approx(1.0)         # touch group g1 weighs one
    assert pdm.candidate_weights(event, group, None, mask).tolist() == w.tolist()


def test_recency_weights():
    m = np.array([6, 3, 1])
    assert pdm.recency(m, 6, 3).tolist() == pytest.approx([1.0, 0.5, 0.5 ** (5 / 3)])
    assert pdm.recency(m, 6, None).tolist() == [1.0, 1.0, 1.0]


# --- 3. selection, the simulator, the money score -------------------------------------------------------------------

def test_ev_and_r_be(settings):
    P3 = np.array([[0.5, 0.3, 0.2]])
    assert sel.ev(P3, np.array([2.0]), np.array([0.1])).tolist() == pytest.approx([0.5 * 2 - 0.3 + 0.02])
    rbe = sel.r_be(np.array([50.0]), {**settings, "default_commission_per_micro_rt": 1.90, "be_offset_ticks": 4,
                                      "exit_slippage_ticks": 4})
    assert rbe.tolist() == pytest.approx([((8 - 4) * 0.5 - 1.90) / 50.0])    # ceil(1.90 / 0.50) + 4 = 8 ticks
    P4 = np.array([[0.4, 0.2, 0.1, 0.3]])
    assert sel.ev(P4, np.array([2.0]), np.array([0.0]), rbe).tolist() == pytest.approx([0.8 - 0.2 + 0.3 * rbe[0]])


def test_the_decision_point_candidate():
    pdec = np.array([0, 0, 0, 1, 1])
    rr = np.array([1.5, 2.0, 0.9, 1.2, 3.0])
    base = np.array([False, True, False, False, False])
    style = np.array(["d", "d", "d", "c", "c"], dtype=object)
    elig = sel.eligible_pairs(rr, base, style, ["c", "d"])
    assert elig.tolist() == [True, False, False, True, True]      # the 1:2.5 baseline and RR < 1 are never candidates
    evs = np.array([0.1, 0.9, 0.8, 0.3, 0.3])
    assert sel.candidates(pdec, evs, elig).tolist() == [0, 3]     # ties: the lower index
    assert sel.candidates(pdec, evs, sel.eligible_pairs(rr, base, style, ["c"])).tolist() == [3]


def _cand(day, t, style, ev, tg, fill="filled", r=1.0, out="target", exit_=None, did=None):
    return {"day": day, "decision_ts": t, "style": style, "firing_n": 1, "decision_id": did or f"{day}-{t}-{style}",
            "event_id": f"e-{tg}-{style}", "touch_group_id": tg, "fill_status": fill, "removal_t": t + 5,
            "t_exit": exit_ if exit_ is not None else t + 10, "r": r, "out": out, "ev": ev, "tradeable": True,
            "t_exit_none": exit_ if exit_ is not None else t + 10, "r_none": r}


def test_the_same_moment_rule():
    # within style_tie_ev_r the owner's ranking decides (c before d); beyond it the higher EV trades
    near = [_cand("2025-11-03", 100, "d", 0.32, "g1"), _cand("2025-11-03", 100, "c", 0.30, "g2")]
    assert [t["style"] for t in sel.simulate(near, 0.05)] == ["c"]
    far = [_cand("2025-11-03", 100, "d", 0.40, "g1"), _cand("2025-11-03", 100, "c", 0.30, "g2")]
    assert [t["style"] for t in sel.simulate(far, 0.05)] == ["d"]


def test_the_simulator_matches_step_13c_without_ties():
    cands = [_cand("2025-11-03", 100, "d", 0.3, "g1", exit_=150),
             _cand("2025-11-03", 120, "c", 0.3, "g2"),                       # busy: skipped
             _cand("2025-11-03", 160, "d", 0.3, "g1"),                       # its group already traded: skipped
             _cand("2025-11-03", 170, "d", 0.3, "g3", fill="unfilled"),      # sent, removed at 175
             _cand("2025-11-03", 172, "c", 0.3, "g4"),                       # still pending: skipped
             _cand("2025-11-03", 180, "c", 0.3, "g3", r=-1.0, out="stop"),   # group free again after no fill
             _cand("2025-11-04", 10, "d", 0.3, "g5", fill="no_book")]
    ours = sel.simulate(cands, 0.05)
    theirs = policy.simulate(cands, "none")
    assert [(t["decision_id"], t["filled"], t["r"]) for t in ours] == [
        (t["decision_id"], t["filled"], t["r"]) for t in theirs]
    assert [t["decision_id"] for t in ours if t["filled"]] == ["2025-11-03-100-d", "2025-11-03-180-c"]


def test_money_score_and_the_loss_run_limit():
    days = ["d1", "d2", "d3", "d4"]
    trades = [{"day": "d1", "filled": True, "r": 2.0, "out": "target"},
              {"day": "d2", "filled": True, "r": -1.0, "out": "stop"},
              {"day": "d2", "filled": True, "r": -1.0, "out": "stop"},
              {"day": "d2", "filled": True, "r": -1.0, "out": "stop"},
              {"day": "d3", "filled": True, "r": 1.0, "out": "target"},
              {"day": "d4", "filled": False, "r": 0.0, "out": None}]
    ms = sel.money_score(trades, days, 2.0, 300)
    assert ms["point"] == pytest.approx((2 - 3 + 1) / 2.0) and ms["se"] > 0 and ms["money"] == pytest.approx(
        ms["point"] - ms["se"])
    lr = sel.loss_run_rate(trades, days, 3, 200)
    assert lr["actual"] == pytest.approx(1 / 3)        # windows (2,-1,-1), (-1,-1,-1), (-1,-1,1): one all-loss
    assert sel.run_share(np.array([True, True, True, False]), 3) == (1, 2)
    # a breakeven exit or a stop above -0.9 R is not a full loss
    assert sel.loss_run_rate([{"day": "d1", "filled": True, "r": -0.5, "out": "stop"}] * 3, ["d1"], 3, 50)["actual"] == 0


def test_the_choice_rule():
    t = [{"money": 1.0, "meets_limit": True}, {"money": 2.0, "meets_limit": False}, {"money": 1.0, "meets_limit": True}]
    assert sel.choose(t) == (0, False)                           # the limit first, then the money score, ties early
    assert sel.choose([{"money": 1.0, "meets_limit": False}] * 2) == (0, True)
    assert plg.choose_point([{"num_leaves": 7, "min_data_in_leaf": 5, "loss": 0.5, "rounds": [3, 4, 5]},
                             {"num_leaves": 3, "min_data_in_leaf": 5, "loss": 0.5, "rounds": [9, 9, 9]}]) == (
        {"num_leaves": 7, "min_data_in_leaf": 5}, 4)
    assert plg.choose_halflife([{"halflife": 3, "loss": 0.4}, {"halflife": 6, "loss": 0.4},
                                {"halflife": None, "loss": 0.5}], 6) == 6      # ties to the start value


# --- 4. calibration, the baseline's design -------------------------------------------------------------------------

def test_calibration_method_and_renormalisation():
    rng = np.random.default_rng(2)
    P = rng.dirichlet([2, 2, 2], 400)
    y = np.array([rng.choice(3, p=p) for p in P])
    w = np.full(400, 2.5)                                         # weight sum 1,000: isotonic
    c = cal.fit(P, y, w, 1000)
    assert c.method == cal.ISOTONIC
    assert cal.fit(P, y, np.full(400, 2.49), 1000).method == cal.PLATT
    out = c.apply(P)
    assert np.allclose(out.sum(axis=1), 1.0) and (out >= 0).all()
    assert cal.Calibrator.of(json.loads(json.dumps(c.to_doc()))).apply(P) == pytest.approx(out)
    platt = cal.fit(P, y, np.ones(400), 1000)
    assert np.allclose(platt.apply(P).sum(axis=1), 1.0)
    bins, ece = cal.reliability(P[:, 0], (y == 0).astype(float), np.ones(400), 5)
    assert len(bins) == 5 and 0 <= ece < 1


def test_the_baseline_takes_the_training_median_and_a_missing_flag():
    X = np.array([[1.0, 0.0], [np.nan, 1.0], [3.0, np.nan], [5.0, 2.0]], dtype=np.float32)
    spec = pb.make_spec(X, np.ones(4), {1: 3})                     # column 1: a categorical with 3 codes
    assert spec.med.tolist() == [3.0] and spec.flag_idx == [0]     # the median of 1, 3, 5; a flag: it has a gap
    R = spec.raw(X)
    assert R[:, 0].tolist() == [1.0, 3.0, 3.0, 5.0] and R[:, 1].tolist() == [0, 1, 0, 0]
    assert R[:, 2:].tolist() == [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 0, 1], [0, 0, 1, 0]]   # one-hot + its null column
    assert np.allclose(spec.transform(X).mean(axis=0), 0.0)


def test_the_fold_schedule():
    assert s15p.scorers_of((7,)) == [5, 6] and s15p.scorers_of(s15p.FOLDS) == [5, 6, 7, 8]
    assert [pdm.fit_of_month(m) for m in range(1, 10)] == ["cf1", "cf2", "cf3", "cf4", "x5", "x6", "x7", "x8", "x9"]
    for m in range(1, 10):
        assert m not in st.FITS[pdm.fit_of_month(m)][0]          # never a model that saw the row's month


def test_the_pair_code_is_outside_the_part1_digest_and_both_keys(env):
    assert not any("pair" in f or "calibrate" in f or "step15_pairs" in f for f in st.CODE_FILES)
    ms = model_settings.load()
    without = {k: v for k, v in ms.items() if not k.startswith("pair_")}
    assert st.settings_digest(env.settings, env.features, ms) == st.settings_digest(env.settings, env.features,
                                                                                     without)
    assert not any("models/" in str(f).replace("\\", "/") for f in fb.code_files())


# --- 5. the synthetic build and the job ------------------------------------------------------------------------------

RULES = ("none", "fs", "r1", "r0.5")
SYNTH_GENERIC = ["direction", "atr", "em_pts", "f_noise", "p_trend", "approach_move_15"]


@pytest.fixture
def generic(monkeypatch):
    """The synthetic rows carry a few of the 113 generic columns only: the arm's list for these tests (model-only
    settings: part 1's digest doesn't read it)."""
    real = model_settings.load()

    def load(config_dir=None):
        return {**real, "pair_generic": {"columns": list(SYNTH_GENERIC)}}

    monkeypatch.setattr(model_settings, "load", load)


def make_pair_build(env, seed=1):
    """make_build plus decisions, decision rows and full pairs / fills for every labelled session: style (d) at every
    touch, style (c) one minute later on every third; two stops x three targets; outcomes driven by `f_signal`."""
    root = make_build(env)
    rng = np.random.default_rng(seed)
    for n in range(1, 10):
        for d in month_days(n):
            iso = d.isoformat()
            tch = pl.read_parquet(root / "touches" / f"{iso}.parquet")
            tch = tch.with_columns(pl.lit(100.0).alias("atr"), pl.lit(150.0).alias("em_pts"),
                                   pl.Series("direction", [1 if i % 2 else -1 for i in range(tch.height)]),
                                   pl.lit(0.5).alias("approach_move_15"))
            fb.write_rows(root / "touches" / f"{iso}.parquet", tch.to_dicts(), {"key": KEY})
            decs, drows, pairs, fills = [], [], [], []
            for i, r in enumerate(tch.iter_rows(named=True)):
                eid, tg, sig, ts, dr = r["event_id"], r["touch_group_id"], r["f_signal"], r["ts"], r["direction"]
                price = 21000.0 + i
                ahead = [price + dr * x for x in (20, 40, 80)]
                lo = [min(a, a + dr * 5) for a in ahead] + [price - dr * 60]
                zl = {"z_id": ["za", "zb", "zc", "zd"], "z_kind": ["level", "level", "golden", "level"],
                      "z_lo": lo, "z_hi": [x + 5 for x in lo], "z_lo_src": ["chart", "QQQ", "chart", "NDXP"],
                      "z_hi_src": ["chart", "QQQ", "chart", "NDXP"]}
                styles = [("d", ts, 0)] + ([("c", ts + 60 * NS, 1)] if i % 3 == 0 else [])
                for style, dts, fn in styles:
                    did = f"{eid}-{style}{fn}"
                    decs.append({"decision_id": did, "event_id": eid, "touch_group_id": tg, "style": style,
                                 "firing_n": fn, "decision_ts": dts, "touch_ts": ts, "direction": dr, **zl,
                                 "trigger_kind": "audit" if style == "c" else None,
                                 "audit_depth": float(rng.random()) if style == "c" else None,
                                 "audit_depth_frac": float(rng.random()) if style == "c" else None,
                                 "audit_seconds_inside": float(rng.integers(5, 90)) if style == "c" else None,
                                 "swept": bool(rng.random() < 0.5) if style == "c" else None,
                                 "fib_level_reached": None, "tradeable": True})
                    if style == "c":
                        drows.append({**r, "decision_id": did, "decision_ts": dts, "style": "c", "firing_n": fn})
                    for sk, (stop_pts, stypes) in enumerate([(10.0, "2"), (20.0, "1,3")]):
                        rpm = (stop_pts + 1.0) * 2 + 1.9 + 2.0
                        for tj, (tkind, tz, tpts) in enumerate([("zone_near", "za", 20.0), ("zone_center", "zb", 42.5),
                                                               ("baseline", None, 2.5 * stop_pts)]):
                            pid = f"{did}-s{sk}-t{tj}"
                            rr = ((tpts - 1.0) * 2 - 1.9) / rpm
                            pt = 1 / (1 + np.exp(-(1.5 * sig - 0.04 * tpts + 0.04 * stop_pts + 0.3)))
                            u = rng.random()
                            out = "target" if u < pt * 0.85 else ("stop" if u < 0.85 else "timeout")
                            fs = "unfilled" if rng.random() < 0.1 else ("no_book" if (n == 1 and i == 0) else "filled")
                            r_ = {"target": rr, "stop": -1.02, "timeout": float(rng.normal(0.1, 0.3))}[out]
                            row = {"pair_id": pid, "fill_id": f"f-{pid}", "decision_id": did, "event_id": eid,
                                   "touch_group_id": tg, "style": style, "firing_n": fn,
                                   "order_type": "stop_limit" if style == "c" else "marketable_limit",
                                   "decision_ts": dts, "tradeable": True, "stop": price - dr * stop_pts,
                                   "stop_types": stypes, "stop_pts": stop_pts, "ref": price, "target_kind": tkind,
                                   "target_zone": tz, "target_zone_kind": "level" if tz else None,
                                   "target": price + dr * tpts, "net_rr": rr, "rr_ext": False, "target_pts": tpts,
                                   "risk_per_micro": rpm, "filled": fs == "filled", "fill_status": fs}
                            for rule in RULES:
                                o, rv = out, r_
                                if rule != "none" and out == "stop" and rng.random() < 0.3:
                                    o, rv = "be", 0.002
                                row[f"out_{rule}"] = None if fs == "no_book" else o
                                row[f"r_{rule}"] = None if fs == "no_book" else rv
                                row[f"t_exit_{rule}"] = None if fs == "no_book" else dts + (30 + 5 * tj) * 60 * NS
                            pairs.append(row)
                            fills.append({"fill_id": f"f-{pid}", "order_type": row["order_type"],
                                          "removal_t": dts + 120 * NS if fs == "unfilled" else None,
                                          "t_fill": dts + NS if fs == "filled" else None})
                            # rows the scorer never reads: a non-frozen order type, the low-RR extension,
                            # an untradeable row
                            if tj == 0 and sk == 0:
                                for extra in ({"order_type": "limit"}, {"rr_ext": True}, {"tradeable": False}):
                                    x = {**row, **extra, "pair_id": f"{pid}-x{len(pairs)}",
                                         "fill_id": f"f-{pid}-x{len(pairs)}"}
                                    pairs.append(x)
                                    fills.append({"fill_id": x["fill_id"], "order_type": x["order_type"],
                                                  "removal_t": None, "t_fill": dts + NS})
            fb.write_rows(root / "decisions" / f"{iso}.parquet", decs, {"key": KEY})
            fb.write_rows(root / "decision_rows" / f"{iso}.parquet", drows, {"key": KEY})
            fb.write_rows(root / "pairs" / LKEY / f"{iso}.parquet", pairs, {"key": LKEY})
            fb.write_rows(root / "fills" / LKEY / f"{iso}.parquet", fills, {"key": LKEY})
    return root


def _run(job, env, log, clock):
    from nqbot.jobs.runner import run_job

    return run_job(job, env.settings, env.paths, until=clock.now() + timedelta(hours=12), log=log, now=clock.now,
                   sleep=clock.sleep)


def _part1(env, log, clock):
    s15.lower_plan(env, key=KEY, lkey=LKEY)
    r = _run(s15.LowerJob(), env, log, clock)
    assert r.status == "complete", r.message


@pytest.mark.slow
def test_the_pair_rows_and_their_part1_inputs(env, log, clock, generic):
    make_pair_build(env)
    with pytest.raises(s15p.PairsRefused, match="run step15_lower first"):
        s15p.pairs_plan(env, 7, KEY, LKEY)                          # part 1 must have run under its current digest
    _part1(env, log, clock)
    p1, variant, docs = s15p.part1_state(env, KEY, LKEY)
    inp = im.open_inputs(env.paths.data_dir, env.settings, KEY, LKEY)
    from nqbot.models import daytype_model as dtm

    dt = dtm.load(inp, im.STEP15_MONTHS, env.features)
    bank = dtm.Bank(dt, model_settings.load())
    data = pdm.load(inp, im.STEP15_MONTHS, variant, docs, bank, dt, env.settings)     # the sealed days' garbage unread
    with pytest.raises(im.SealedMonthRefused):
        inp.path("decisions", SEALED_DAY)
    # the frozen order types, tradeable, not the low-RR extension: no "-x" row
    assert not any("-x" in p for p in data.pair_ids.tolist())
    assert set(data.fill_status.tolist()) == {"filled", "unfilled", "no_book"}
    assert (data.out["none"][~data.filled] == -1).all()                  # unfilled rows are never labelled (§6.6)
    if variant == "noretest":
        retests = {e for e in data.dec_event.tolist() if int(e.rsplit("e", 1)[1]) % 3 == 0}
        assert not retests
    # P(held): the fit whose test month is the decision's month; P(trend): that fit's training months, gated
    for i in range(0, len(data.dec.event_ids), 7):
        m = int(data.dec.month[i])
        doc = docs[pdm.fit_of_month(m)]
        assert doc["test_month"] == m
        assert data.p_held[i] == pytest.approx(doc["pred"][str(data.dec_event[i])])
    train = st.FITS[pdm.fit_of_month(5)][0]
    m5 = np.flatnonzero(data.dec.month == 5)
    snap = dtm.snapshot_index(dt, np.array([dt.sessions.index(x) for x in data.dec.day[m5]]), data.dec.t[m5])
    ok = snap >= 0
    assert ok.any() and data.p_trend[m5][ok] == pytest.approx(
        bank.gated(frozenset(train), snap[ok], bank.gate(train)))
    # the obstacle and target columns
    j = int(np.flatnonzero(data.pcat["target_kind"] == "zone_center")[0])
    assert data.pX[j, pdm.PAIR_NUM.index("n_obstacles")] == 1          # za lies between the entry and zb
    assert data.pcat["target_near_src"][j] == "QQQ"
    assert data.pX[j, pdm.PAIR_NUM.index("target_atr")] == pytest.approx(42.5 / 100.0)
    # a design: the approach features left out, P(held) / P(trend) in; the generic arm: its own list
    mask = data.filled & (data.month < 5)
    des = pdm.design_for(data, mask, variant=variant, p_trend=True, rare={})
    assert "approach_move_15" not in des.names and "p_held" in des.names and "n_obstacles" in des.names
    gen = pdm.design_for(data, mask, variant=variant, p_trend=True, rare={},
                         dec_only=["approach_move_15", "p_trend", "entry_style", "atr"], pair_only=s15p.GENERIC_PAIR)
    assert gen.names == ["approach_move_15", "entry_style", "atr", "p_trend", *s15p.GENERIC_PAIR]
    with pytest.raises(pdm.PairDataRefused):
        pdm.design_for(data, mask, variant=variant, p_trend=True, rare={}, dec_only=["no_such_column"])
    X = pdm.matrix(data, des, mask)
    assert X.shape == (int(mask.sum()), len(des.names)) and X.dtype == np.float32


@pytest.mark.slow
def test_the_pairs_job_end_to_end(env, log, clock, monkeypatch, generic):
    make_pair_build(env)
    _part1(env, log, clock)
    plan = s15p.pairs_plan(env, 7, KEY, LKEY)
    dg = plan["digest"]
    assert plan["scorers"] == [5, 6] and plan["folds"] == [7]
    bases = [c.split("@")[0] for c in plan["chunks"]]
    assert bases[0] == "prep" and bases[-1] == "report" and "select:f7" in bases and "calib:f7" in bases
    assert "be:fs:k5/f7" in bases and not any("k7" in b for b in bases)
    r = _run(s15p.PairsJob(), env, log, clock)
    assert r.status == "complete", r.message
    jd = s15p.job_dir(env)
    ch = json.loads((jd / "choices" / "f7.json").read_text(encoding="utf-8"))
    assert ch["styles"] in (["c", "d"], ["c"], ["d"]) and ch["rule"] in RULES and ch["tuning_months"] == [5, 6]
    assert [x["rule"] for x in ch["be_table"]] == list(RULES)
    calib = json.loads((jd / "calib" / "f7.json").read_text(encoding="utf-8"))
    assert {"base_none", "gen_none"} <= set(calib["models"])
    for k in (5, 6):
        for name in (f"lgbm_none_k{k}", f"base_none_k{k}", f"gen_none_k{k}"):
            assert (jd / "preds" / f"{name}.parquet").exists()
        assert json.loads((jd / "fits" / f"lgbm_none_k{k}.json").read_text(encoding="utf-8"))["halflife"] in (
            3, 6, 12, None)
    k6 = pl.read_parquet(jd / "preds" / "lgbm_none_k6.parquet")
    assert set(k6["month"].to_list()) == {6, 7}                           # month 6 out of fold, month 7 its test month
    assert np.allclose(k6.select(["p0", "p1", "p2"]).sum_horizontal().to_numpy(), 1.0)
    gen = json.loads((jd / "fits" / "gen_none_k5.json").read_text(encoding="utf-8"))
    assert "p_held" not in pdm.Design.of(gen["design"]).names and "n_obstacles" not in pdm.Design.of(
        gen["design"]).names
    cal7 = pl.read_parquet(jd / "calib" / f"f7_lgbm_{ch['rule']}.parquet")
    n = 3 if ch["rule"] == "none" else 4
    assert set(cal7["month"].to_list()) == {5, 6, 7}
    assert np.allclose(cal7.select([f"c{j}" for j in range(n)]).sum_horizontal().to_numpy(), 1.0)
    text = (s15p.report_dir(env) / "pairs.md").read_text(encoding="utf-8")
    assert "## Out-of-fold log loss, months 5, 6" in text and "logistic baseline" in text and "fold 7" in text
    rows = text.split("## Rows")[1].split("\n## ")[0]
    assert "| 6 |" in rows and not any(f"| {m} |" in rows for m in (7, 8, 9))   # no months 7-9 rows
    # the same plan again: nothing to redo; a stop between fits: the chunk is not done and runs again
    s15p.pairs_plan(env, 7, KEY, LKEY)
    assert _run(s15p.PairsJob(), env, log, clock).ran == []
    from types import SimpleNamespace

    from nqbot.jobs.runner import StopChunk

    (jd / "grid" / "k5_p0.json").unlink()
    job = s15p.PairsJob()
    ctx = SimpleNamespace(settings=env.settings, paths=env.paths, log=log, max_workers=2,
                          should_stop=lambda: "stop requested (nqbot stop)")
    with pytest.raises(StopChunk) as e:
        job.run_chunk(f"grid:k5:p0@{dg}", ctx)
    assert e.value.status is None and not (jd / "grid" / "k5_p0.json").exists()
    with pytest.raises(StopChunk) as e:                                    # a chunk of another digest: refused
        job.run_chunk("grid:k5:p0@0000000000", ctx)
    assert e.value.status == "failures"
    # a pair-code change gives a new digest (re-plan); the part-1 digest stays
    p1 = s15p.part1_digest(env)
    monkeypatch.setattr(s15p, "PAIR_MODEL_VERSION", 99)
    with pytest.raises(s15p.PairsRefused, match="re-plan"):
        s15p.load_plan(env)
    assert s15p.part1_digest(env) == p1


@pytest.mark.slow
def test_the_full_plan_hides_months_7_to_9(env, log, clock, generic):
    make_pair_build(env, seed=3)
    _part1(env, log, clock)
    plan = s15p.pairs_plan(env, None, KEY, LKEY)
    assert plan["scorers"] == [5, 6, 7, 8] and plan["folds"] == [7, 8, 9]
    r = _run(s15p.PairsJob(), env, log, clock)
    assert r.status == "complete", r.message
    jd = s15p.job_dir(env)
    for m in (7, 8, 9):
        ch = json.loads((jd / "choices" / f"f{m}.json").read_text(encoding="utf-8"))
        assert ch["tuning_months"] == list(range(5, m))
        for k in range(5, m):                  # the fold's 4-outcome scorers exist for every k it needs
            if ch["rule"] != "none":
                assert (jd / "fits" / f"lgbm_{ch['rule']}_k{k}.json").exists()
        test = pl.read_parquet(jd / "calib" / f"f{m}_lgbm_{ch['rule']}.parquet")
        assert m in set(test["month"].to_list())                 # the test month's calibrated predictions are stored
    text = (s15p.report_dir(env) / "pairs.md").read_text(encoding="utf-8")
    k8 = next(x for x in text.splitlines() if x.startswith("| k8 |"))
    assert "not shown" in k8
    k7 = next(x for x in text.splitlines() if x.startswith("| k7 |"))
    assert "not shown" not in k7                                 # k7's grid and half-life use months 1-6 only
    for m in (8, 9):
        line = next(x for x in text.splitlines() if x.startswith(f"- fold {m} "))
        assert "money" not in line
    assert "| breakeven" in text                                  # fold 7's table (months 5-6) is shown
    assert text.count("| breakeven none |") == 1                  # only fold 7's
    for m in (8, 9):
        cl = next(x for x in text.splitlines() if x.startswith(f"- fold {m}:"))
        assert "candidates" not in cl

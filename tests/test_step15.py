"""Step 15 part 1 (owner 2026-12-05, SPEC §12 step 15, §13 Q-dryrun15): the loader by plan files, the sealed guard, the
frozen order types, the day-type model, the structure fits and the flip test, on synthetic build folders only."""

from __future__ import annotations

import copy
import json
from datetime import date, datetime, time, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import numpy as np
import polars as pl
import pytest

from nqbot import calendar as cal_mod
from nqbot.checks import feature_build as fb
from nqbot.checks import step15 as s15
from nqbot.checks.step8b import Env
from nqbot.config import load_features
from nqbot.models import daytype_model as dtm
from nqbot.models import fliptest as ft
from nqbot.models import inputs as im
from nqbot.models import lgbm
from nqbot.models import model_settings
from nqbot.models import structure as st
from nqbot.storage import atomic_write_json

ET = ZoneInfo("America/New_York")
LEDGER = {k: (f"2025-{k + 9:02d}" if k <= 3 else f"2026-{k - 3:02d}") for k in range(1, 13)}
KEY, LKEY = "aaa111bbb222", "ccc333ddd444"
MS = model_settings.load()
SEALED_DAY = date(2026, 7, 6)      # ledger month 10
TOPUP_DAY = date(2026, 10, 5)      # after the window: a top-up month
PER_MONTH = 4
EVENTS_PER_DAY = 24


def month_days(n: int) -> list[date]:
    y, m = (int(x) for x in LEDGER[n].split("-"))
    d, out = date(y, m, 1), []
    while len(out) < PER_MONTH:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def ns(d: date, hh: int, mm: int) -> int:
    return int(datetime.combine(d, time(hh, mm), tzinfo=ET).timestamp() * 1e9)


@pytest.fixture
def env(paths, settings, log):
    s = copy.deepcopy(settings)
    s["months"] = dict(LEDGER)
    s["lgbm_grid"] = {"cv_folds": 3, "search": {"num_leaves": [3, 7], "min_data_in_leaf": [5, 20]},
                      "fixed": {**s["lgbm_grid"]["fixed"], "num_boost_round_max": 40, "early_stopping_rounds": 5}}
    s["tune_13"] = {**s["tune_13"], "bootstrap_replicates": 200}
    return Env(settings=s, features=load_features(), paths=paths, log=log, cal=cal_mod.load(), echo=lambda *_: None)


def _labels_params(settings: dict) -> dict:
    return {"entry_order_types": {"c": ["limit", "marketable_limit", "stop_limit"],
                                  "d": ["limit", "marketable_limit", "stop_limit", "limit_center"]},
            "entry_ttl_sec": dict(settings["entry_ttl_sec"]), "stop_buffer": 5}


def make_build(env, months=tuple(range(1, 10)), extra_days=(SEALED_DAY, TOPUP_DAY), seed=0):
    """A synthetic build folder: `months`' sessions labelled, plus sessions of month 10 and a top-up month that the
    build plan lists (as 721ee9eaa8b2 does) but no labels plan does; their files are garbage, never to be opened."""
    rng = np.random.default_rng(seed)
    root = env.paths.data_dir / "processed" / "features" / f"v41_{KEY}"
    dev = [d for n in months for d in month_days(n)]
    feats = env.features
    for d in dev:
        iso = d.isoformat()
        trend = dev.index(d) % 3 == 0      # every month has trend and range sessions
        rows, evs, pairs, fills, paths_ = [], [], [], [], []
        dconst = float(rng.normal())
        for i in range(EVENTS_PER_DAY):
            eid = f"{iso}-e{i}"
            sig = float(rng.normal())
            held = rng.random() < 1 / (1 + np.exp(-2.5 * sig))
            retest = i % 3 == 0
            post = retest or i % 3 == 1
            ts = ns(d, 9, 45) + i * 12 * 60 * 10**9
            rows.append({"event_id": eid, "zone_id": f"z{i}", "touch_group_id": f"{iso}-g{i // 2}", "day": iso,
                         "ts": ts, "touch_idx": i, "tradeable": True, "f_signal": sig, "f_noise": float(rng.normal()),
                         "day_const": dconst, "qqq_svx6m": 20 + dconst, "cat_col": "a" if i % 2 else "b",
                         "touch_price": 21000.0 + i, "open_outside_prev_va_em": 0.1 * abs(dconst),
                         "ib_side_vs_trade": (int(rng.integers(-1, 2)) if ts >= ns(d, 10, 0) else None),
                         "value_accept_trade_min": int(rng.integers(-20, 21)),
                         "vwap0930_z_trade": float(rng.normal()),
                         "dt_vwap_crosses": 3,
                         "primary_minutes_since_cross": float(rng.integers(1, 60)) if post else None,
                         "primary_xb_depth": float(rng.random() * 10) if post else None,
                         "primary_xb_vol_rel": float(rng.random()) if post else None,
                         "primary_xb_sec_beyond": float(rng.integers(0, 300)) if post else None,
                         "primary_xb_settled_5m": (0 if retest else 1) if post else None})
            evs.append({"event_id": eid, "touch_group_id": f"{iso}-g{i // 2}", "day": iso, "ts": ts, "tradeable": True,
                        "label": "held" if held else ("broke" if i % 4 else "timeout"), "damage_drop": False,
                        "post_cross_retest": retest, "event_type": "level"})
            for style, ot in (("c", "stop_limit"), ("c", "limit"), ("d", "marketable_limit"), ("d", "limit")):
                pid = f"{eid}-{style}-{ot}"
                pairs.append({"pair_id": pid, "fill_id": f"f-{pid}", "event_id": eid, "style": style, "order_type": ot})
                fills.append({"fill_id": f"f-{pid}", "order_type": ot})
                paths_.append({"pair_id": pid, "mae": 1.0})
        fb.write_rows(root / "touches" / f"{iso}.parquet", rows, {"key": KEY})
        fb.write_rows(root / "events" / f"{iso}.parquet", evs, {"key": KEY})
        for k, tab in (("pairs", pairs), ("fills", fills), ("paths", paths_)):
            fb.write_rows(root / k / LKEY / f"{iso}.parquet", tab, {"key": LKEY})
        snaps = []
        for j in range(24):
            m = 30 + 15 * j
            snaps.append({"day": iso, "t": ns(d, 9, 30) + m * 60 * 10**9, "minutes_since_open": float(m),
                          **{c: float(rng.normal() + (1.5 if trend and c == "new_extreme_skew" else 0))
                             for c in feats["daytype_inputs"] if c != "minutes_since_open"
                             and not (d == dev[0] and c == "regime_net_ndxp")}})   # no Skylit boards that day
        fb.write_rows(root / "daytype" / f"{iso}.parquet", snaps, {"key": KEY})
        atomic_write_json(root / "days" / f"{iso}.json", {"pass1": {}, "pass2": {"day_type": "trend" if trend
                                                                                  else "range"}})
        atomic_write_json(root / "labels" / LKEY / "days" / f"{iso}.json", {"pairs": len(pairs)})
    for d in extra_days:   # never opened: garbage
        for k in ("touches", "events", "daytype"):
            (root / k / f"{d.isoformat()}.parquet").write_bytes(b"not a parquet file")
        (root / "days" / f"{d.isoformat()}.json").write_text("{not json", encoding="utf-8")
    atomic_write_json(root / "build_plan.json", {"key": KEY, "months": list(range(1, 13)), "overrides": {},
                                                 "sessions": sorted(x.isoformat() for x in [*dev, *extra_days])})
    lp = {"build_key": KEY, "label_key": LKEY, "overrides": {}, "params": _labels_params(env.settings)}
    atomic_write_json(root / "labels" / LKEY / "label_plan.json",
                      {**lp, "sessions": [x.isoformat() for x in dev if im.guard(x, env.settings) <= 6]})
    later = [x.isoformat() for x in dev if im.guard(x, env.settings) >= 7]
    if later:
        atomic_write_json(root / "labels" / LKEY / "label_plan_months_7-9.json",
                          {**lp, "sessions": later, "walk_forward": True})
    return root


# --- 1. the loader ------------------------------------------------------------------------------------------------------

def test_the_loader_checks_the_folder_own_plan_files(env):
    root = make_build(env)
    inp = im.open_inputs(env.paths.data_dir, env.settings, KEY, LKEY)
    assert inp.folder == root and inp.describe()["sessions_by_month"] == {n: PER_MONTH for n in range(1, 10)}
    assert inp.order_types == {"c": "stop_limit", "d": "marketable_limit"}
    with pytest.raises(im.InputRefused, match="no folder"):
        im.open_inputs(env.paths.data_dir, env.settings, "other", LKEY)
    plan = json.loads((root / "build_plan.json").read_text(encoding="utf-8"))
    atomic_write_json(root / "build_plan.json", {**plan, "key": "zzz"})
    with pytest.raises(im.InputRefused, match="names build zzz"):
        im.open_inputs(env.paths.data_dir, env.settings, KEY, LKEY)
    atomic_write_json(root / "build_plan.json", plan)
    lpath = root / "labels" / LKEY / "label_plan.json"
    lp = json.loads(lpath.read_text(encoding="utf-8"))
    atomic_write_json(lpath, {**lp, "params": {**lp["params"], "entry_ttl_sec": {**lp["params"]["entry_ttl_sec"],
                                                                                   "c": 60}}})
    with pytest.raises(im.InputRefused, match="entry_ttl_sec 60"):
        im.open_inputs(env.paths.data_dir, env.settings, KEY, LKEY)
    atomic_write_json(lpath, {**lp, "overrides": {"stop_buffer": 2.5}})
    with pytest.raises(im.InputRefused, match="overrides"):
        im.open_inputs(env.paths.data_dir, env.settings, KEY, LKEY)
    atomic_write_json(lpath, lp)
    (root / "labels" / LKEY / "days" / f"{month_days(2)[1].isoformat()}.json").unlink()
    with pytest.raises(im.InputRefused, match="not labelled"):
        im.open_inputs(env.paths.data_dir, env.settings, KEY, LKEY)


def test_the_loader_reads_only_the_frozen_order_types(env):
    make_build(env, months=(1,), extra_days=())
    inp = im.open_inputs(env.paths.data_dir, env.settings, KEY, LKEY, months=(1,))
    d = inp.sessions[0]
    p = inp.pairs(d)
    assert set(zip(p["style"], p["order_type"])) == {("c", "stop_limit"), ("d", "marketable_limit")}
    assert p.height == 2 * EVENTS_PER_DAY
    assert inp.pairs(d, ["pair_id"]).columns == ["pair_id"]
    assert set(inp.fills(d)["order_type"]) == {"stop_limit", "marketable_limit"}
    assert set(inp.paths(d)["pair_id"]) == set(p["pair_id"])


# --- 2. the sealed guard ------------------------------------------------------------------------------------------------

def test_every_reader_refuses_the_sealed_and_top_up_months(env, monkeypatch):
    make_build(env)
    opened: list[str] = []
    real_read, real_json = pl.read_parquet, im._read_json
    monkeypatch.setattr(pl, "read_parquet", lambda p, *a, **k: (opened.append(str(p)), real_read(p, *a, **k))[1])
    monkeypatch.setattr(im, "_read_json", lambda p: (opened.append(str(p)), real_json(p))[1])
    inp = im.open_inputs(env.paths.data_dir, env.settings, KEY, LKEY)
    assert SEALED_DAY not in inp.sessions and TOPUP_DAY not in inp.sessions
    for day in (SEALED_DAY, TOPUP_DAY, date(2026, 8, 3), date(2026, 9, 1)):
        for reader in (inp.touches, inp.events, inp.outcomes, inp.daytype_rows, inp.decisions, inp.day_type,
                       inp.pairs, inp.fills, inp.paths, inp.month):
            with pytest.raises(im.SealedMonthRefused):
                reader(day)
        with pytest.raises(im.SealedMonthRefused):
            im.guard(day, env.settings)
    for months in ((10,), (1, 11), (12,)):
        with pytest.raises(im.SealedMonthRefused):
            im.open_inputs(env.paths.data_dir, env.settings, KEY, LKEY, months=months)
        with pytest.raises(im.SealedMonthRefused):
            inp.days(months)
    for d in inp.sessions:      # every months 1-9 file read: no sealed or top-up file was ever opened
        inp.touches(d), inp.day_type(d), inp.pairs(d)
    assert not any(x in p for p in opened for x in (SEALED_DAY.isoformat(), TOPUP_DAY.isoformat()))


def test_a_labels_plan_listing_a_sealed_session_is_refused(env):
    root = make_build(env)
    lpath = root / "labels" / LKEY / "label_plan_months_7-9.json"
    lp = json.loads(lpath.read_text(encoding="utf-8"))
    atomic_write_json(lpath, {**lp, "sessions": lp["sessions"] + [SEALED_DAY.isoformat()]})
    with pytest.raises(im.SealedMonthRefused, match="2026-07-06"):
        im.open_inputs(env.paths.data_dir, env.settings, KEY, LKEY)


# --- 3. the day-type model ----------------------------------------------------------------------------------------------

def test_the_day_type_out_of_fold_rule():
    assert dtm.train_set_for(2, (2, 3, 4)) == {3, 4}              # cf1's training row of month 2: never 1 or 2
    assert dtm.train_set_for(3, (1, 2, 3, 4, 5)) == {1, 2, 4}     # cross-fitted inside an expanding fit
    assert dtm.train_set_for(6, range(1, 9)) == {1, 2, 3, 4, 5}    # expanding
    assert dtm.train_set_for(1, (1, 2, 3)) == {2, 3}               # the flip fold 1-3 / 4: month 4 never used


def _dt_data(informative: bool, seed=3) -> dtm.DayTypeData:
    """`informative`: the input tracks the label the same way every month; else its sign flips between months 1-2
    and 3-5, so a model trained on other months is wrong out of fold (worse than the base rate)."""
    rng = np.random.default_rng(seed)
    n_s, per = 60, 10
    y = (rng.random(n_s) < 0.35).astype(float)
    month = np.repeat(np.arange(1, 7), n_s // 6)
    X = rng.normal(size=(n_s * per, 2))
    sign = np.ones(n_s) if informative else np.where(month <= 2, 1.0, -1.0)
    X[:, 0] += 2.0 * np.repeat(sign * y, per)
    rs = np.repeat(np.arange(n_s), per)
    t = np.tile(np.arange(per), n_s).astype(np.int64)
    return dtm.DayTypeData([date(2025, 10, 1) + timedelta(days=i) for i in range(n_s)], month, y, ["a", "b"], X, rs,
                           t, 30.0 + 15 * np.tile(np.arange(per), n_s))


def test_p_trend_is_kept_only_if_it_beats_the_base_rate_on_the_training_months():
    good = dtm.Bank(_dt_data(True), MS)
    assert good.keep((1, 2, 3, 4, 5))["keep"]
    noise = dtm.Bank(_dt_data(False), MS)
    k = noise.keep((1, 2, 3, 4, 5))
    assert not k["keep"] and k["logloss"] >= k["base_logloss"]
    rep = dtm.report(good)
    assert rep["logloss"] < rep["base_logloss"] and len(rep["by_time"]) == 10
    assert all(sum(b["n"] for b in r["bins"]) == r["sessions"] for r in rep["by_time"])
    assert good.base(frozenset({1})) == pytest.approx(good.data.y[good.data.month == 1].mean())


def test_the_day_type_c_is_searched_inside_each_training_set():
    d = _dt_data(True)
    bank = dtm.Bank(d, MS)
    sr = bank.c_of({1, 2, 3, 4, 5})
    assert not sr["fallback"] and len(sr["cv"]) == len(MS["daytype_model"]["l2_c_grid"])
    assert sr["c"] == MS["daytype_model"]["l2_c_grid"][int(np.argmin(sr["cv"]))]
    # the search reads only the set's own sessions: the other months' rows never change it
    other = copy.deepcopy(d)
    other.X[other.rows_of_months({6})] = 0.0
    assert dtm.Bank(other, MS).c_of({1, 2, 3, 4, 5}) == sr
    # too few sessions for 3 blocks of 2: the fallback
    few = dtm.search_c(d, d.row_sess < 5, [0.1, 10.0], 1.0, 3)
    assert few == {"c": 1.0, "cv": None, "fallback": True}
    # a strong signal with little data prefers weaker regularisation than heavy noise does
    noisy = _dt_data(False)
    assert dtm.Bank(noisy, MS).c_of({1, 2, 3, 4, 5})["c"] <= sr["c"]


def test_each_session_counts_once_and_missing_inputs_take_the_training_median():
    d = _dt_data(True)
    assert np.bincount(d.row_sess, weights=d.w) == pytest.approx(np.ones(len(d.sessions)))
    X = d.X.copy()
    X[::7, 0] = np.nan
    m = dtm.fit_logit(X, d.y[d.row_sess], d.w, 1.0)
    assert m.med[0] == pytest.approx(np.nanmedian(X[:, 0]))
    assert np.isfinite(m.predict(X)).all()


def test_the_latest_snapshot_at_or_before_the_touch():
    d = _dt_data(True)
    sess = np.array([0, 0, 0, 1, -1])
    t = np.array([-1, 0, 5, 9, 3], dtype=np.int64)
    idx = dtm.snapshot_index(d, sess, t)
    assert idx[0] == -1 and d.row_t[idx[1]] == 0 and d.row_t[idx[2]] == 5 and d.row_sess[idx[3]] == 1
    assert idx[4] == -1


# --- 4. the structure model -------------------------------------------------------------------------------------------

def test_day_blocks_purge_and_touch_group_weights():
    b = lgbm.blocks(np.array([5, 1, 2, 2, 3, 4, 6, 7, 8]), 3)
    assert [x.tolist() for x in b] == [[1, 2, 3], [4, 5, 6], [7, 8]]
    assert lgbm.purge_mask(np.arange(10), 4, 5).tolist() == [1, 1, 1, 0, 0, 0, 0, 1, 1, 1]


def test_the_structure_fits_follow_the_fold_schedule(env):
    make_build(env, extra_days=())
    inp = im.open_inputs(env.paths.data_dir, env.settings, KEY, LKEY)
    rows = st.load_rows(inp, im.STEP15_MONTHS)
    assert "touch_price" not in rows.names and "dt_vwap_crosses" not in rows.names     # no prices, no dt_* inputs
    assert "cat_col" in rows.cat_vals and "cat_col" not in rows.num_names
    w = rows.weights(rows.ok)
    groups = {g: w[rows.group == g].sum() for g in set(rows.group)}
    assert all(v == pytest.approx(1.0) for v in groups.values())
    dt = dtm.load(inp, im.STEP15_MONTHS, env.features)
    j = dt.names.index("regime_net_ndxp")
    assert np.isnan(dt.X[dt.row_sess == 0, j]).all() and not np.isnan(dt.X[dt.row_sess == 1, j]).any()
    bank = dtm.Bank(dt, MS)
    snap = st.snapshot_rows(rows, dt)
    assert (snap[rows.t < ns(rows.day[0], 10, 0)] == -1).all()
    fits = env.paths.data_dir / "fits"
    doc = st.run_fit(rows, snap, bank, "x5", "full", env.settings, 2, fits, "dg", KEY, LKEY, log=lambda *_: None)
    assert doc["train_months"] == [1, 2, 3, 4] and doc["test_month"] == 5
    assert set(doc["pred"]) == {str(e) for e in rows.event_ids[rows.month == 5]}
    assert doc["point"] in lgbm.grid_points(env.settings) and doc["rounds"] >= 1
    assert (st.P_TREND in doc["names"]) == doc["daytype"]["keep"]
    # the purge: the last session of month 4 is not trained on
    last4 = rows.session_pos[rows.month == 4].max()
    trained = rows.ok & np.isin(rows.month, [1, 2, 3, 4]) & (rows.session_pos != last4)
    assert doc["train_rows"] == int(trained.sum())
    assert st.cached(fits, "x5", "full", "dg", KEY, LKEY)["pred"] == doc["pred"]
    assert st.cached(fits, "x5", "full", "other digest", KEY, LKEY) is None
    nr = st.run_fit(rows, snap, bank, "cf2", "noretest", env.settings, 2, fits, "dg", KEY, LKEY, log=lambda *_: None)
    assert not any(st.is_cross_feature(n) for n in nr["names"])
    assert set(nr["pred"]) == {str(e) for e in rows.event_ids[(rows.month == 2) & ~rows.retest]}
    assert "day_const" in st.day_constant(rows, np.isin(rows.month, [1, 2, 3, 4, 5, 6]))
    assert "f_signal" not in st.day_constant(rows, np.isin(rows.month, [1, 2, 3, 4, 5, 6]))


def test_p_trend_drops_out_when_the_day_type_model_loses_to_the_base_rate(env, monkeypatch):
    make_build(env, extra_days=())
    inp = im.open_inputs(env.paths.data_dir, env.settings, KEY, LKEY)
    rows = st.load_rows(inp, im.STEP15_MONTHS)
    dt = dtm.load(inp, im.STEP15_MONTHS, env.features)
    bank = dtm.Bank(dt, MS)
    monkeypatch.setattr(bank, "keep", lambda T: {"keep": False, "logloss": 0.7, "base_logloss": 0.6, "sessions": 1})
    doc = st.run_fit(rows, st.snapshot_rows(rows, dt), bank, "cf1", "full", env.settings, 2,
                     env.paths.data_dir / "fits", "dg", KEY, LKEY, log=lambda *_: None)
    assert st.P_TREND not in doc["names"]


# --- 5. the flip test ---------------------------------------------------------------------------------------------------

def test_the_five_minute_rule_is_fitted_on_the_training_rows_only():
    n = 8
    rows = SimpleNamespace(
        y=np.array([1, 0, 1, 1, 0, 0, 1, 0], float), retest=np.array([1, 1, 0, 0, 1, 1, 0, 0], bool),
        group=np.arange(n).astype(str), ok=np.ones(n, bool),
        weights=lambda m: st.Rows.weights(SimpleNamespace(y=np.zeros(n), group=np.arange(n).astype(str)), m))
    pop = np.ones(n, bool)
    train = np.array([1, 1, 1, 1, 0, 0, 0, 0], bool)
    p = ft.rule_pred(rows, pop, train, ~train)
    assert p[4] == p[5] == pytest.approx(0.5)      # retests: 1 of 2 held in training
    assert p[6] == p[7] == pytest.approx(1.0)      # after a flip: 2 of 2


def test_the_lower_job_end_to_end(env, monkeypatch):
    make_build(env)
    plan = s15.lower_plan(env, key=KEY, lkey=LKEY)
    dg = plan["digest"]
    assert plan["chunks"] == [f"{c}@{dg}" for c in s15.ALL_CHUNKS] and plan["build_key"] == KEY
    with pytest.raises(s15.Step15Refused, match="unknown chunks"):
        s15.lower_plan(env, ["fit:x10"], KEY, LKEY)
    assert s15.lower_plan(env, ["fit:x7"], KEY, LKEY)["chunks"] == [f"fit:x7@{dg}"]
    plan = s15.lower_plan(env, key=KEY, lkey=LKEY)
    d = s15.Data(env, plan, 2)
    dt_text = s15.chunk_dt(d).read_text(encoding="utf-8")
    assert sum(1 for x in dt_text.splitlines() if x.startswith(("| x8 |", "| x9 |")) and "(§7 rule 2b)" in x) == 2
    assert set(json.loads((s15.report_dir(env) / "daytype.json").read_text(encoding="utf-8"))["keep"]) == {
        "cf1", "cf2", "cf3", "cf4", "x5", "x6", "x7"}
    with pytest.raises(s15.Step15Refused, match="needs fit cf4"):
        s15.chunk_flip(d)
    for n in s15.FLIP_FITS:
        d.fit(n, "full")
    path = s15.chunk_flip(d)
    res = json.loads(s15.flip_file(env).read_text(encoding="utf-8"))
    assert path.exists() and res["ci"][0] <= res["diff"] <= res["ci"][1]
    assert res["passed"] == (res["ci"][1] < 0 and res["after_flip"]["model"] <= res["after_flip"]["rule"])
    assert len(res["measures"]) == 2 + 7
    atomic_write_json(s15.flip_file(env), {**res, "passed": False})       # the failure path: retests filtered out
    assert s15.retests_filtered(env, dg) and s15.variant_now(env, dg) == "noretest"
    with pytest.raises(s15.Step15Refused, match="flip-test result is of digest"):
        s15.variant_now(env, "another")                                   # a result of another model version
    for n in s15.MAIN_FITS:
        d.fit(n, s15.variant_now(env, dg))
    text = s15.chunk_report(d).read_text(encoding="utf-8")
    assert "variant **noretest**" in text and "scored, not shown" in text and "`day_const`" in text
    for line in text.splitlines():
        if line.startswith(("| x8 |", "| x9 |")):
            assert "| not shown | scored, not shown | (§7 rule 2b) |" in line
    oof = json.loads((s15.job_dir(env) / "structure_oof.json").read_text(encoding="utf-8"))
    assert {r["month"] for r in oof} == set(range(1, 10)) and all(r["variant"] == "noretest" for r in oof)


# --- the review fixes (owner 2026-12-05, Q-dryrun15 (15)) ----------------------------------------------------------

def _rows_bank(env):
    make_build(env, extra_days=())
    inp = im.open_inputs(env.paths.data_dir, env.settings, KEY, LKEY)
    rows = st.load_rows(inp, im.STEP15_MONTHS)
    dt = dtm.load(inp, im.STEP15_MONTHS, env.features)
    return rows, dt, dtm.Bank(dt, MS), st.snapshot_rows(rows, dt)


def test_each_row_gets_p_trend_from_the_right_day_type_model(env, monkeypatch):
    rows, dt, bank, snap = _rows_bank(env)
    seen: dict[int, set] = {}

    def fake_predict(months, snap_rows):
        for m in set(dt.month[dt.row_sess[snap_rows]].tolist()):
            seen.setdefault(m, set()).add(frozenset(months))
        return np.full(len(snap_rows), 0.5)

    monkeypatch.setattr(bank, "predict", fake_predict)
    monkeypatch.setattr(bank, "gate", lambda T: {int(m): True for m in dt.row_min})     # every time open
    st.p_trend_for(rows, snap, bank, (1, 3, 4), 2, np.isin(rows.month, [1, 2, 3, 4]))      # cf2
    assert seen == {1: {frozenset({3, 4})}, 3: {frozenset({1, 4})}, 4: {frozenset({1, 3})},
                    2: {frozenset({1, 3, 4})}}
    seen.clear()
    st.p_trend_for(rows, snap, bank, (1, 2, 3, 4, 5, 6), 7, np.isin(rows.month, [2, 6, 7]))   # x7
    assert seen == {2: {frozenset({1, 3, 4})}, 6: {frozenset({1, 2, 3, 4, 5})}, 7: {frozenset(range(1, 7))}}


def test_a_fit_does_not_depend_on_the_other_months_loaded(env):
    rows, dt, bank, snap = _rows_bank(env)
    a = st.run_fit(rows, snap, bank, "x5", "full", env.settings, 2, env.paths.data_dir / "fa", "dg", KEY, LKEY,
                   log=lambda *_: None)
    late = np.where(rows.month >= 7, 1.0, np.nan).astype(np.float32)        # a column only months 7-9 carry
    cats = {**rows.cat_vals, "cat_col": rows.cat_vals["cat_col"].copy()}
    cats["cat_col"][rows.month == 8] = "aaa"                                # a category only month 8 has, sorted first
    other = copy.copy(rows)
    other.X, other.num_names, other.cat_vals = np.column_stack([rows.X, late]), rows.num_names + ["late"], cats
    b = st.run_fit(other, snap, bank, "x5", "full", env.settings, 2, env.paths.data_dir / "fb", "dg", KEY, LKEY,
                   log=lambda *_: None)
    assert "late" not in b["names"] and b["cat_maps"] == a["cat_maps"] == {"cat_col": ["a", "b"]}
    assert b["pred"] == a["pred"]
    m7 = other.month == 7    # a value the fit never saw is null, the same in every later use of the saved map
    assert np.isnan(st.matrix(other, ["cat_col"], {"cat_col": ["b"]}, m7 & (other.cat_vals["cat_col"] == "a"))).all()


def test_the_flip_pass_rule_on_hand_built_cases():
    n_days, per = 30, 10
    y = np.tile(np.array([1, 0] * (per // 2), float), n_days)
    retest = np.tile(np.array([True] * (per // 2) + [False] * (per // 2)), n_days)
    rows = SimpleNamespace(y=y, retest=retest, group=np.arange(len(y)).astype(str),
                           session_pos=np.repeat(np.arange(n_days), per))
    rows.weights = lambda m: st.Rows.weights(rows, m)
    allm = np.ones(len(y), bool)
    good = np.where(y == 1, 0.9, 0.1)
    rule = np.full(len(y), 0.5)
    assert ft.evaluate(rows, good, rule, allm, 200)["passed"]                  # better everywhere: pass
    same = ft.evaluate(rows, rule.copy(), rule, allm, 200)
    assert not same["passed"] and same["diff"] == 0                            # no better: fail
    mixed = np.where(retest, np.where(y == 1, 0.99, 0.01), np.where(y == 1, 0.3, 0.7))
    r = ft.evaluate(rows, mixed, rule, allm, 200)
    assert r["diff"] < 0 and r["after_flip"]["model"] > r["after_flip"]["rule"] and not r["passed"]   # worse after


def test_the_job_redoes_every_chunk_after_a_change_and_stops_cleanly(env, log, clock, monkeypatch):
    from datetime import timedelta

    from nqbot.jobs.runner import run_job

    make_build(env)

    def run():
        return run_job(s15.LowerJob(), env.settings, env.paths, until=clock.now() + timedelta(hours=5), log=log,
                       now=clock.now, sleep=clock.sleep)

    s15.lower_plan(env, ["dt", "fit:x5"], KEY, LKEY)
    r = run()
    assert (r.status, r.done, r.total) == ("complete", 2, 2)
    j = json.loads((s15.fits_dir(env) / "x5_full.json").read_text(encoding="utf-8"))
    s15.lower_plan(env, ["dt", "fit:x5"], KEY, LKEY)          # the same plan again: nothing to redo
    assert run().ran == []
    monkeypatch.setattr(st, "MODEL_VERSION", 99)              # a model change: new digest, new chunk ids
    with pytest.raises(s15.Step15Refused, match="re-plan"):
        s15.load_plan(env)
    plan = s15.lower_plan(env, ["dt", "fit:x5"], KEY, LKEY)
    r = run()
    assert r.status == "complete" and len(r.ran) == 2
    j2 = json.loads((s15.fits_dir(env) / "x5_full.json").read_text(encoding="utf-8"))
    assert j2["digest"] == plan["digest"] != j["digest"]       # refitted, not reused
    s15.lower_plan(env, ["flip"], KEY, LKEY)                   # the flip test before its fits: a clean failure
    assert run().status == "failures"
    # a stop between grid steps: the chunk is not done and runs again
    s15.lower_plan(env, ["fit:cf1"], KEY, LKEY)
    job = s15.LowerJob()
    ctx = SimpleNamespace(settings=env.settings, paths=env.paths, log=log, max_workers=2,
                          should_stop=lambda: "stop requested (nqbot stop)")
    from nqbot.jobs.runner import StopChunk

    with pytest.raises(StopChunk) as e:
        job.run_chunk(job.chunks(ctx)[0], ctx)
    assert e.value.status is None and not (s15.fits_dir(env) / "cf1_full.json").exists()


def test_the_loader_refuses_a_tuning_build_or_a_plan_without_ttl(env):
    root = make_build(env, months=(1,), extra_days=())
    plan = json.loads((root / "build_plan.json").read_text(encoding="utf-8"))
    atomic_write_json(root / "build_plan.json", {**plan, "overrides": {"zone_proximity": 8}})
    with pytest.raises(im.InputRefused, match="run-time overrides"):
        im.open_inputs(env.paths.data_dir, env.settings, KEY, LKEY, months=(1,))
    atomic_write_json(root / "build_plan.json", plan)
    lpath = root / "labels" / LKEY / "label_plan.json"
    lp = json.loads(lpath.read_text(encoding="utf-8"))
    atomic_write_json(lpath, {**lp, "params": {**lp["params"], "entry_ttl_sec": {}}})
    with pytest.raises(im.InputRefused, match="entry_ttl_sec None"):
        im.open_inputs(env.paths.data_dir, env.settings, KEY, LKEY, months=(1,))


def test_day_type_refusals_are_clean(env):
    rows, dt, bank, snap = _rows_bank(env)
    one = copy.deepcopy(dt)
    one.y[:] = 0.0
    with pytest.raises(dtm.DayTypeRefused, match="one class"):
        dtm.Bank(one, MS).model(frozenset({1, 2}))
    too_many = {**env.features, "daytype_max_features": 3}
    inp = im.open_inputs(env.paths.data_dir, env.settings, KEY, LKEY)
    with pytest.raises(dtm.DayTypeRefused, match="daytype_max_features"):
        dtm.load(inp, (1,), too_many)


def test_a_stop_between_grid_steps_interrupts_the_search():
    rng = np.random.default_rng(1)
    X = rng.normal(size=(200, 2)).astype(np.float32)
    y = (X[:, 0] > 0).astype(float)
    s = {"lgbm_grid": {"cv_folds": 3, "search": {"num_leaves": [3], "min_data_in_leaf": [5]},
                       "fixed": {"learning_rate": 0.1, "num_boost_round_max": 5, "early_stopping_rounds": 2,
                                 "feature_fraction": 1.0, "bagging_fraction": 1.0, "bagging_freq": 0,
                                 "lambda_l2": 0.0, "max_bin": 15, "deterministic": True, "seed": 1}}}
    with pytest.raises(lgbm.Interrupted, match="until"):
        lgbm.search_and_fit(X, y, np.ones(200), np.repeat(np.arange(20), 10), np.ones(200, bool), s, 1, ["a", "b"],
                            [], stop=lambda: "until reached")


# --- 15a decisions (owner 2026-12-05, Q-dryrun15 (16)) --------------------------------------------------------------

def _late_signal(seed=5) -> dtm.DayTypeData:
    """The input tells trend days only from the 13th snapshot on; before that it is noise."""
    rng = np.random.default_rng(seed)
    n_s, per = 90, 24
    y = (np.arange(n_s) % 3 == 0).astype(float)
    month = np.repeat(np.arange(1, 7), n_s // 6)
    X = rng.normal(size=(n_s * per, 2))
    slot = np.tile(np.arange(per), n_s)
    X[:, 0] += np.where(slot >= 12, 3.0 * np.repeat(y, per), 0.0)
    return dtm.DayTypeData([date(2025, 10, 1) + timedelta(days=i) for i in range(n_s)], month, y, ["a", "b"], X,
                           np.repeat(np.arange(n_s), per), np.tile(np.arange(per), n_s).astype(np.int64),
                           30.0 + 15 * slot)


def test_p_trend_is_gated_per_snapshot_time():
    bank = dtm.Bank(_late_signal(), MS)
    T = (1, 2, 3, 4, 5)
    gate = bank.gate(T)
    late = [m for m in gate if m >= 30 + 15 * 12]
    assert all(gate[m] for m in late)                       # the informative times are open
    assert sum(gate[m] for m in gate if m < 30 + 15 * 12) < 6     # most noise times closed
    k = bank.keep(T)
    assert k["keep"] and k["gated_logloss"] < k["base_logloss"] and len(k["open_times"]) >= len(late)
    rows = np.flatnonzero(bank.data.rows_of_months({6}))
    s = frozenset(T)
    p = bank.gated(s, rows, gate)
    closed = np.array([not gate[int(m)] for m in bank.data.row_min[rows]])
    assert np.allclose(p[closed], bank.base(s)) and not np.allclose(p[~closed], bank.base(s))
    shut = {m: False for m in gate}                          # no open time: the training share everywhere
    assert np.allclose(bank.gated(s, rows, shut), bank.base(s))


def test_no_open_time_drops_p_trend():
    noise = dtm.Bank(_dt_data(False), MS)
    k = noise.keep((1, 2, 3, 4, 5))
    assert k["keep"] == bool(k["open_times"])
    assert MS["daytype_model"]["l2_c_grid"] == [0.1, 0.3, 1, 3, 10]   # reverted (owner 2026-12-06, Q-dryrun15 (19))


def test_the_tempest_vol_group_pattern():
    from nqbot.checks import step15_dayid as s15d

    hits = ["qqq_svx6m", "ndxp_svx6m", "vix_svx3m", "spx_rr25_30", "spy_tilt_21", "vix_ref_chg", "rv_nq", "rv_iv_ratio",
            "tempest_draft"]
    misses = ["em_pts", "atr", "qqq_regime_net", "ndxp_king_dominance", "svx6m", "qqq_svx6m_x", "mx_net_sign_sp"]
    assert all(s15d.TEMPEST_VOL.match(c) for c in hits) and not any(s15d.TEMPEST_VOL.match(c) for c in misses)


def test_the_day_identifier_check(env):
    from nqbot.checks import step15_dayid as s15d

    make_build(env, extra_days=())
    plan = s15.lower_plan(env, key=KEY, lkey=LKEY)
    with pytest.raises(s15.Step15Refused, match="flip test has not run"):
        s15d.dayid_plan(env)
    d = s15.Data(env, plan, 2)
    atomic_write_json(s15.flip_file(env), {"passed": True, "digest": plan["digest"]})
    with pytest.raises(s15.Step15Refused, match="main fits"):
        s15d.dayid_plan(env)
    for n in s15d.FITS:
        d.fit(n, "full")
    dp = s15d.dayid_plan(env)
    assert len(dp["chunks"]) == 2 * 6 + 1 and all(c.endswith("@" + plan["digest"]) for c in dp["chunks"])
    assert s15d.excluded(d.rows, "no_tempest_vol", "full") == {"qqq_svx6m"}
    dc = s15d.excluded(d.rows, "no_day_constant", "full")
    assert {"day_const", "qqq_svx6m"} <= dc and "f_signal" not in dc
    for a in s15d.ARMS:
        for n in s15d.FITS:
            doc = s15d.fit_arm(d, dp, a, n)
            assert not set(doc["names"]) & set(doc["excluded"]) and doc["excluded"] == sorted(
                s15d.excluded(d.rows, a, "full"))
    text = s15d.report(d, dp).read_text(encoding="utf-8")
    assert "| 6 | x6 |" in text and "| 7 |" not in text and "95% day-block interval" in text
    assert s15d.fit_arm(d, dp, "no_tempest_vol", "cf1")["excluded"] == ["qqq_svx6m"]    # cached, not refitted


# --- es_member_types rare values (owner 2026-12-05, Q-dryrun15 (17)) ------------------------------------------------

def test_rare_and_unseen_categories_read_as_other(env):
    rows, dt, bank, snap = _rows_bank(env)
    v = np.array(["common"] * len(rows.y), dtype=object)
    train_months = np.isin(rows.month, [1, 2, 3, 4])
    v[np.flatnonzero(train_months)[:3]] = "rare"              # 3 training events: under the minimum
    v[np.flatnonzero(rows.month == 5)[:5]] = "unseen"          # never in x5's training rows
    v[np.flatnonzero(rows.month == 5)[5]] = None               # a null stays null
    v[np.flatnonzero(rows.month == 8)] = "late"                # 96 events of a later month: not counted for x5
    rows.cat_vals["es_member_types"] = v
    rule = st.rare_rule(MS)
    assert rule == {"es_member_types": 100}
    cols, maps = st.fit_columns(rows, train_months & rows.ok, "full", rare=rule)
    assert maps["es_member_types"] == ["common", st.OTHER] and maps["cat_col"] == ["a", "b"]   # other columns untouched
    m5 = rows.month == 5
    x = st.matrix(rows, ["es_member_types"], maps, m5)[:, 0]
    vals = v[m5]
    assert (x[vals == "unseen"] == 1.0).all() and (x[vals == "common"] == 0.0).all() and np.isnan(x[[
        i for i, a in enumerate(vals) if a is None]]).all()
    doc = st.run_fit(rows, snap, bank, "x5", "full", env.settings, 2, env.paths.data_dir / "fr", "dg", KEY, LKEY,
                     log=lambda *_: None, rare=rule)
    assert doc["cat_maps"]["es_member_types"] == ["common", st.OTHER]
    X = st.design(rows, snap, bank, doc, m5)                    # predicting reads the saved map
    j = doc["names"].index("es_member_types")
    assert (X[vals == "unseen", j] == doc["cat_maps"]["es_member_types"].index(st.OTHER)).all()
    # without the rule the unseen value is null, as before
    _, plain = st.fit_columns(rows, train_months & rows.ok, "full")
    assert plain["es_member_types"] == ["common", "rare"]
    assert np.isnan(st.matrix(rows, ["es_member_types"], plain, m5)[vals == "unseen", 0]).all()



# --- morning inputs for the day-type model (owner 2026-12-05, Q-dryrun15 (18)) --------------------------------------

def test_a_snapshot_reads_the_latest_touch_at_or_before_it():
    from nqbot.checks import step15_dtmorning as s15m

    touch_t = np.array([50, 10, 30, 40], dtype=np.int64) * 60 * 10**9
    vals = np.array([-3.0, 1.0, np.nan, -2.0])          # the 30-minute touch has no value
    snap = np.array([5, 10, 35, 45, 60], dtype=np.int64) * 60 * 10**9
    v, age = s15m.latest_values(snap, touch_t, vals, absolute=True)
    assert np.isnan(v[0]) and v[1] == 1.0 and v[2] == 1.0 and v[3] == 2.0 and v[4] == 3.0     # absolute: |-2|, |-3|
    assert np.isnan(age[0]) and age[1] == 0 and age[2] == 25 and age[3] == 5 and age[4] == 10
    signed, _ = s15m.latest_values(snap, touch_t, vals, absolute=False)
    assert signed[4] == -3.0


def test_the_morning_inputs_comparison(env):
    from nqbot.checks import step15_dtmorning as s15m

    make_build(env)
    inp = im.open_inputs(env.paths.data_dir, env.settings, KEY, LKEY, months=s15.DEV)
    dt = dtm.load(inp, s15.DEV, env.features)
    X, A = s15m.morning_columns(inp, dt)
    j = list(s15m.EXTRA).index("ib_outside")
    early = dt.row_min.astype(int) == 30                   # 10:00: touches from 10:00 on carry the IB side
    assert np.isin(X[~np.isnan(X[:, j]), j], [0.0, 1.0]).all() and (X[:, list(s15m.EXTRA).index(
        "value_accept_abs_min")][~np.isnan(X[:, 2])] >= 0).all()
    assert (A[~np.isnan(A)] >= 0).all() and early.any()
    ext = s15m.extended(dt, X)
    assert ext.names == dt.names + list(s15m.EXTRA) and ext.X.shape[1] == 12
    path = s15m.report(env, KEY, LKEY)
    text = path.read_text(encoding="utf-8")
    assert "| 10:00 |" in text and "8 + morning 4" in text and "| x7 |" in text and "| x8 |" not in text
    plan = s15m.morning_plan(env, KEY, LKEY)
    assert s15m.load_plan(env)["chunks"] == [f"report@{plan['digest']}"]

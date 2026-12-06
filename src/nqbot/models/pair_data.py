"""The pair scorer's rows (SPEC §7.1 pair scorer and dataset, §6.2, §6.3, §6.6, §5.4 Overlapping events; step 15 part 2,
owner 2026-12-06, SPEC §13 Q-dryrun15 (20)).

Everything is read through the step-15 loader (`models/inputs.py`): the sealed guard runs before a file is named, and
only the frozen order type of each style is read (Q-dryrun15 (1), (3), (4)).

- **Decision points** (one row each, `Rows` of `models/structure.py` at the decision level): the inputs as of
  `decision_ts`: style (c) from `decision_rows/` (the zone and context re-read at the reclaim), style (d) from
  `touches/` (its decision is the touch). Columns = the structure model's (`tuning/structure_inputs.py`) **minus the
  F5.18 approach features** (they reach the scorer only through P(held), feature_spec F5.18), plus the pair columns
  `decisions/` holds as of `decision_ts` (firing number, seconds since the touch, the audit and sweep measures, the
  fib level reached, the trigger kind) and the entry style. P(held) and P(trend) come from part 1 (below).
- **P(held):** the part-1 structure fit whose test month is the decision's month (`cf1`-`cf4`, `x5`-`x9`): a model
  that never saw that month (§7 rule 2; "Stacking without cheating"). It is the touch's P(held) (the structure model
  scores touches).
- **P(trend):** the latest day-type snapshot at or before `decision_ts`, from the day-type model on that same fit's
  training months, gated per snapshot time by that fit's own gate (the test-row rule of `structure.p_trend_for`);
  null before 10:00.
- **Pairs:** the frozen order types, `tradeable` (setup windows, blackouts), not the low-RR extension (`rr_ext`: only
  the Lucid Flex farming challenger trains on it, feature_spec F11.2), events not damaged (`damage_drop`); with the
  flip test failed (`noretest`) the post-cross retest events are dropped too. Filled, unfilled and `no_book` pairs are
  all kept (selection and the simulator need them); only filled pairs train or calibrate (§6.6).
- **Pair inputs (Q-dryrun15 (2), option b: computable from the stored build):** stop distance in points, ATR and
  expected moves and the stop candidate types (1, 2, 3, 6, merged stops carry several); target distance the same way,
  net RR, the target kind (zone near edge / centre, fib, baseline), the target zone's kind and its near edge's source
  (a chart line or a QQQ / NDXP node); the obstacles: level zones wholly between the reference price and the target as
  of `decision_ts`, the target zone excluded (as F11.3's first structure), their count and the first one's distance.
  Confluence at the target, the target node's velocity, the S&P path and pockets to the target come with step 19.
- **Labels per breakeven rule** (`be_trigger`, labeler names `none`, `fs`, `r1`, `r0.5`): target / stop / timeout /
  breakeven exit, the realized R and exit time; the time to target (log seconds from the fill, rule `none`).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date
from typing import Any

import numpy as np

from nqbot.models import daytype_model as dtm
from nqbot.models import structure as st
from nqbot.tuning import structure_inputs as si

OUTCOMES = ("target", "stop", "timeout", "be")         # class codes 0-3 (§6.6); 3-outcome scorers use 0-2
APPROACH_COLS = frozenset({"approach_move_1", "approach_move_15", "approach_range_1", "approach_range_15",
                           "approach_straightness_15"})   # F5.18: structure-model inputs only
DECISION_ROW_EXTRA = frozenset({"decision_id", "decision_ts", "style", "firing_n"})   # decision_rows' own ids
DECISION_NUM = ("firing_n", "sec_since_touch", "audit_depth", "audit_depth_frac", "audit_seconds_inside", "swept",
                "fib_level_reached")              # §7.1 dataset: pair columns as of decision_ts (null for style d)
DECISION_CAT = ("entry_style", "trigger_kind")
P_HELD, P_TREND = "p_held", st.P_TREND
PAIR_NUM = ("stop_pts", "stop_atr", "stop_em", "stop_c1", "stop_c2", "stop_c3", "stop_c6", "target_pts",
            "target_atr", "target_em", "net_rr", "n_obstacles", "first_obstacle_pts", "first_obstacle_atr")
PAIR_CAT = ("target_kind", "target_zone_kind", "target_near_src")
STOP_TYPES = ("1", "2", "3", "6")      # §6.2 candidates built at step 13 (4 dropped, 5 at step 19)
EPS = 1e-9
NS = 1_000_000_000

PAIR_COLS = ["pair_id", "fill_id", "decision_id", "event_id", "style", "firing_n", "decision_ts", "tradeable", "stop_pts",
             "stop_types", "ref", "target_kind", "target_zone", "target_zone_kind", "target", "net_rr", "rr_ext",
             "target_pts", "risk_per_micro", "fill_status"]
DEC_COLS = ["decision_id", "event_id", "touch_group_id", "style", "firing_n", "decision_ts", "touch_ts", "direction",
            "z_id", "z_kind", "z_lo", "z_hi", "z_lo_src", "z_hi_src", "trigger_kind", "audit_depth", "audit_depth_frac",
            "audit_seconds_inside", "swept", "fib_level_reached"]


class PairDataRefused(Exception):
    pass


def rule_names(settings: dict[str, Any]) -> list[str]:
    """The labeler's names of `be_trigger` (none, fs, r1, r0.5), in its order."""
    from nqbot.labeler.params import be_name

    return [be_name(r) for r in settings["be_trigger"]]


def fit_of_month(month: int) -> str:
    """The part-1 fit whose test month is `month` (§7 rule 2: cross-fitted 1-4, expanding 5-9)."""
    for name, (_train, test) in st.FITS.items():
        if test == month:
            return name
    raise PairDataRefused(f"no part-1 fit predicts month {month}")


@dataclass
class PairData:
    dec: st.Rows                      # decision level: ids in `event_ids` are decision ids
    dec_event: np.ndarray             # event id per decision
    dec_style: np.ndarray
    dec_firing: np.ndarray
    dec_direction: np.ndarray
    p_held: np.ndarray                # per decision (float, nan if missing)
    p_trend: np.ndarray               # per decision (gated, nan before 10:00)
    pair_ids: np.ndarray
    pdec: np.ndarray                  # decision index of each pair
    pX: np.ndarray                    # float32, PAIR_NUM
    pcat: dict[str, np.ndarray]       # PAIR_CAT raw values (None = null)
    fill_status: np.ndarray           # filled / unfilled / no_book
    net_rr: np.ndarray
    risk_per_micro: np.ndarray
    is_baseline: np.ndarray
    out: dict[str, np.ndarray]        # rule -> class code (-1: no label: unfilled or no_book)
    r: dict[str, np.ndarray]          # rule -> realized net R (nan without a label)
    t_exit: dict[str, np.ndarray]     # rule -> exit time ns (-1 without)
    removal_t: np.ndarray             # an unfilled entry's removal time (ns, -1 if filled / none)
    log_ttt: np.ndarray               # log seconds fill -> target exit under `none` (nan otherwise)
    rules: list[str]
    sessions: list[date] = field(default_factory=list)

    @property
    def n(self) -> int:
        return len(self.pair_ids)

    @property
    def filled(self) -> np.ndarray:
        return self.fill_status == "filled"

    @property
    def month(self) -> np.ndarray:
        return self.dec.month[self.pdec]

    @property
    def session_pos(self) -> np.ndarray:
        return self.dec.session_pos[self.pdec]

    @property
    def group(self) -> np.ndarray:
        return self.dec.group[self.pdec]

    @property
    def event(self) -> np.ndarray:
        return self.dec_event[self.pdec]

    @property
    def style(self) -> np.ndarray:
        return self.dec_style[self.pdec]


# --- the pair columns -----------------------------------------------------------------------------------------------

def obstacles(direction: int, ref: float, target: float, target_zone: str | None, z_id, z_kind, z_lo, z_hi
              ) -> tuple[int, float | None]:
    """(level zones wholly between `ref` and `target`, the first one's distance from `ref` in points or None): the
    zones as of `decision_ts` (the decision's `z_*` lists), the target zone itself excluded, golden zones not counted
    (as F11.3's first structure, `labeler/candidates.first_structure`)."""
    n, first = 0, None
    for zid, kind, lo, hi in zip(z_id, z_kind, z_lo, z_hi):
        if kind != "level" or (target_zone is not None and zid == target_zone):
            continue
        if direction > 0:
            ok, dist = lo > ref + EPS and hi < target - EPS, lo - ref
        else:
            ok, dist = hi < ref - EPS and lo > target + EPS, ref - hi
        if ok:
            n += 1
            first = dist if first is None else min(first, dist)
    return n, first


def near_src(direction: int, target_zone: str | None, z_id, z_lo_src, z_hi_src) -> str | None:
    """The source of the target zone's near edge (the edge price reaches first): `chart`, `QQQ` or `NDXP`."""
    if target_zone is None:
        return None
    for zid, lo_s, hi_s in zip(z_id, z_lo_src, z_hi_src):
        if zid == target_zone:
            return lo_s if direction > 0 else hi_s
    return None


def obstacle_columns(pdec: np.ndarray, direction: np.ndarray, ref: np.ndarray, tgt: np.ndarray, tzone: list,
                     zl: dict[str, list]) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """`obstacles` and `near_src` for every pair, vectorised per decision point (same rules; tested against them)."""
    n_obs = np.zeros(len(pdec))
    first = np.full(len(pdec), np.nan)
    src = np.empty(len(pdec), dtype=object)
    order = np.argsort(pdec, kind="stable")
    bounds = np.flatnonzero(np.r_[True, pdec[order][1:] != pdec[order][:-1], True])
    tz = np.array(tzone, dtype=object)
    for a, b in zip(bounds[:-1], bounds[1:]):
        js = order[a:b]
        i = int(pdec[js[0]])
        zid = np.array(zl["z_id"][i] or [], dtype=object)
        if not len(zid):
            continue
        d = int(direction[i])
        kind = np.array(zl["z_kind"][i], dtype=object)
        lo = np.array(zl["z_lo"][i], dtype=np.float64)
        hi = np.array(zl["z_hi"][i], dtype=np.float64)
        srcs = dict(zip(zid.tolist(), zl["z_lo_src"][i] if d > 0 else zl["z_hi_src"][i]))
        r = ref[js][:, None]
        t = tgt[js][:, None]
        lvl = (kind == "level")[None, :] & (zid[None, :] != tz[js][:, None])
        if d > 0:
            ok = lvl & (lo[None, :] > r + EPS) & (hi[None, :] < t - EPS)
            dist = lo[None, :] - r
        else:
            ok = lvl & (hi[None, :] < r - EPS) & (lo[None, :] > t + EPS)
            dist = r - hi[None, :]
        n_obs[js] = ok.sum(axis=1)
        dd = np.where(ok, dist, np.inf).min(axis=1)
        first[js] = np.where(np.isfinite(dd), dd, np.nan)
        src[js] = [srcs.get(x) if x is not None else None for x in tz[js].tolist()]
    return n_obs, first, src


def stop_flags(stop_types: str | None) -> list[float]:
    have = set(str(stop_types or "").split(","))
    return [1.0 if t in have else 0.0 for t in STOP_TYPES]


def _objects(series) -> np.ndarray:
    """A text column as an object array whose equal values share one object (None = null): memory for millions of
    pair rows."""
    import polars as pl

    s = series.cast(pl.String)
    vocab = [v for v in s.unique().to_list() if v is not None]
    if not vocab:
        return np.full(len(s), None, dtype=object)
    codes = s.replace_strict({v: i for i, v in enumerate(vocab)}, default=len(vocab), return_dtype=pl.Int32)
    table = np.array(vocab + [None], dtype=object)
    return table[codes.fill_null(len(vocab)).to_numpy()]


def _ratio(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    with np.errstate(divide="ignore", invalid="ignore"):
        out = a / b
    out[~np.isfinite(out)] = np.nan
    return out


# --- P(held), P(trend) -------------------------------------------------------------------------------------------------

def p_held_of(fit_docs: dict[str, dict[str, Any]], events: np.ndarray, months: np.ndarray) -> np.ndarray:
    """Each event's P(held) from the part-1 fit whose test month is its month (nan if that fit has no prediction, e.g.
    a retest under `noretest`)."""
    out = np.full(len(events), np.nan)
    for m in sorted(set(months.tolist())):
        name = fit_of_month(int(m))
        doc = fit_docs.get(name)
        if doc is None:
            raise PairDataRefused(f"part-1 fit {name} (month {m}) is missing")
        if int(doc["test_month"]) != int(m):
            raise PairDataRefused(f"part-1 fit {name} predicts month {doc['test_month']}, not {m}")
        pred = doc["pred"]
        sel = np.flatnonzero(months == m)
        out[sel] = [pred.get(str(e), np.nan) for e in events[sel].tolist()]
    return out


def p_trend_of(bank: dtm.Bank, dt: dtm.DayTypeData, days: np.ndarray, months: np.ndarray, t: np.ndarray
               ) -> np.ndarray:
    """P(trend) at the latest snapshot at or before `t`, from the day-type model on the training months of the
    part-1 fit that predicts the row's month, gated by that fit's gate (the test-row rule); nan before 10:00."""
    sidx = {d: i for i, d in enumerate(dt.sessions)}
    snap = dtm.snapshot_index(dt, np.array([sidx.get(d, -1) for d in days]), t)
    out = np.full(len(t), np.nan)
    for m in sorted(set(months.tolist())):
        train = st.FITS[fit_of_month(int(m))][0]
        sel = np.flatnonzero((months == m) & (snap >= 0))
        if len(sel):
            out[sel] = bank.gated(frozenset(train), snap[sel], bank.gate(train))
    return out


# --- weights (§5.4) ------------------------------------------------------------------------------------------------

def pair_weights(event: np.ndarray, group: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """§5.4 Overlapping events: a pair row weighs 1 / (events in its touch group x the event's rows in `mask`), so each
    touch group counts once and an event with 40 pairs weighs what one with 4 does; 0 outside `mask`."""
    w = np.zeros(len(event))
    sel = np.flatnonzero(mask)
    if not len(sel):
        return w
    _, ev_inv, ev_cnt = np.unique(event[sel], return_inverse=True, return_counts=True)
    # events per touch group: distinct (group, event) pairs among the rows
    _, g_inv = np.unique(group[sel], return_inverse=True)
    first = np.zeros(len(ev_cnt), dtype=np.int64)
    first[ev_inv] = g_inv
    ev_per_group = np.bincount(first, minlength=g_inv.max() + 1)
    w[sel] = 1.0 / (ev_cnt[ev_inv] * ev_per_group[g_inv])
    return w


def recency(month: np.ndarray, newest: int, halflife: float | None) -> np.ndarray:
    """F16.6: 0.5 ^ ((newest training month - the row's ledger month) / half-life); 1 with no half-life."""
    if halflife is None:
        return np.ones(len(month))
    return np.power(0.5, (newest - month.astype(np.float64)) / float(halflife))


def candidate_weights(event: np.ndarray, group: np.ndarray, decision: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """§6.3 (2): a decision-point candidate weighs 1 / (decision points of its event x events in its touch group),
    counted over the rows in `mask` (one row per decision point)."""
    w = np.zeros(len(event))
    sel = np.flatnonzero(mask)
    if not len(sel):
        return w
    _, ev_inv, ev_cnt = np.unique(event[sel], return_inverse=True, return_counts=True)
    _, g_inv = np.unique(group[sel], return_inverse=True)
    first = np.zeros(len(ev_cnt), dtype=np.int64)
    first[ev_inv] = g_inv
    ev_per_group = np.bincount(first, minlength=g_inv.max() + 1)
    w[sel] = 1.0 / (ev_cnt[ev_inv] * ev_per_group[g_inv])
    return w


# --- loading -----------------------------------------------------------------------------------------------------------

def load(inp, months, variant: str, fit_docs: dict[str, dict[str, Any]], bank: dtm.Bank, dt: dtm.DayTypeData,
         settings: dict[str, Any], log=None) -> PairData:
    """The pair rows of `months` (a subset of 1-9, through the guarded loader)."""
    import polars as pl

    if variant not in st.VARIANTS:
        raise PairDataRefused(f"unknown variant {variant}")
    rules = rule_names(settings)
    days = inp.days(months)
    pos = {d: i for i, d in enumerate(inp.days(tuple(sorted(set(inp.month_of.values())))))}
    feat_frames, dec_frames, pair_frames = [], [], []
    pcols = PAIR_COLS + [f"{k}_{r}" for r in rules for k in ("out", "t_exit", "r")]
    for d in days:
        iso = d.isoformat()
        evs = inp.events(d, ["event_id", "damage_drop", "post_cross_retest"])
        bad = evs.filter(pl.col("damage_drop").fill_null(False)
                         | (pl.col("post_cross_retest").fill_null(False) & pl.lit(variant == "noretest")))
        prs = inp.pairs(d, pcols).filter(pl.col("tradeable").fill_null(False) & ~pl.col("rr_ext").fill_null(False)
                                          & ~pl.col("event_id").is_in(bad["event_id"].to_list()))
        if prs.height == 0:
            continue
        fl = pl.read_parquet(inp.path("fills", d), columns=["fill_id", "removal_t", "t_fill"])
        prs = prs.join(fl, on="fill_id", how="left", maintain_order="left")
        dec = inp.decisions(d, DEC_COLS).filter(pl.col("decision_id").is_in(prs["decision_id"].unique().to_list()))
        dec = dec.with_columns(pl.lit(iso).alias("day"))
        dc = dec.filter(pl.col("style") == "c").select(["decision_id"])
        dd = dec.filter(pl.col("style") != "c").select(["decision_id", "event_id"])
        parts = []
        if dc.height:
            dr = pl.read_parquet(inp.path("decision_rows", d))
            dr = dr.drop([c for c in DECISION_ROW_EXTRA - {"decision_id"} if c in dr.columns])
            parts.append(dc.join(dr, on="decision_id", how="left", maintain_order="left"))
        if dd.height:
            tch = inp.touches(d)
            parts.append(dd.join(tch, on="event_id", how="left", maintain_order="left").drop("event_id"))
        feats = pl.concat(parts, how="diagonal_relaxed")
        if feats.height != dec.height:
            raise PairDataRefused(f"{iso}: {dec.height} decisions but {feats.height} feature rows")
        order = {k: i for i, k in enumerate(feats["decision_id"].to_list())}
        dec = dec.with_columns(pl.col("decision_id").replace_strict(order, return_dtype=pl.Int64).alias("_o")).sort("_o")
        if dec["decision_id"].to_list() != feats["decision_id"].to_list():
            raise PairDataRefused(f"{iso}: decision rows don't line up")
        feat_frames.append(feats)
        dec_frames.append(dec.drop("_o"))
        pair_frames.append(prs)
    if not dec_frames:
        raise PairDataRefused(f"no pair rows in months {list(months)}")
    feats = pl.concat(feat_frames, how="diagonal_relaxed")
    decs = pl.concat(dec_frames, how="diagonal_relaxed")
    prs = pl.concat(pair_frames, how="diagonal_relaxed")
    n_dec = decs.height
    # --- the decision-level inputs -------------------------------------------------------------------------------
    sec_since = (decs["decision_ts"].cast(pl.Float64) - decs["touch_ts"].cast(pl.Float64)) / NS
    extra = pl.DataFrame({
        "firing_n": decs["firing_n"].cast(pl.Float64), "sec_since_touch": sec_since,
        "audit_depth": decs["audit_depth"].cast(pl.Float64), "audit_depth_frac": decs["audit_depth_frac"].cast(pl.Float64),
        "audit_seconds_inside": decs["audit_seconds_inside"].cast(pl.Float64),
        "swept": decs["swept"].cast(pl.Float64), "fib_level_reached": decs["fib_level_reached"].cast(pl.Float64),
        "entry_style": decs["style"], "trigger_kind": decs["trigger_kind"].cast(pl.String)})
    feats = feats.drop([c for c in extra.columns if c in feats.columns])
    feats = feats.hstack(extra)
    num, cat = si.input_columns([(c, st._kind(feats.schema[c])) for c in feats.columns if c != "decision_id"])
    num = [c for c in num if feats[c].null_count() < n_dec]
    cat = [c for c in cat if feats[c].null_count() < n_dec]
    X = (np.column_stack([feats[c].cast(pl.Float64).to_numpy() for c in num]).astype(np.float32) if num
         else np.zeros((n_dec, 0), np.float32))
    cat_vals = {c: np.array(feats[c].to_list(), dtype=object) for c in cat}
    dday = np.array([date.fromisoformat(x) for x in decs["day"].to_list()])
    dmon = np.array([inp.month(x) for x in dday])
    events = np.array(decs["event_id"].to_list(), dtype=object)
    groups = np.array(decs["touch_group_id"].to_list(), dtype=object)
    dts = decs["decision_ts"].to_numpy().astype(np.int64)
    rows = st.Rows(np.array(decs["decision_id"].to_list(), dtype=object), groups, dday, dmon,
                   np.array([pos[x] for x in dday]), dts, np.zeros(n_dec), np.ones(n_dec, bool),
                   np.zeros(n_dec, bool), X, num, cat_vals, list(days))
    p_held = p_held_of(fit_docs, events, dmon)
    p_trend = p_trend_of(bank, dt, dday, dmon, dts)
    # --- the pair level ------------------------------------------------------------------------------------------
    didx = {k: i for i, k in enumerate(rows.event_ids.tolist())}
    pdec = np.array([didx[k] for k in prs["decision_id"].to_list()], dtype=np.int64)
    direction = decs["direction"].to_numpy().astype(np.int64)
    atr = feats["atr"].cast(pl.Float64).to_numpy() if "atr" in feats.columns else np.full(n_dec, np.nan)
    em = feats["em_pts"].cast(pl.Float64).to_numpy() if "em_pts" in feats.columns else np.full(n_dec, np.nan)
    zl = {c: decs[c].to_list() for c in ("z_id", "z_kind", "z_lo", "z_hi", "z_lo_src", "z_hi_src")}
    ref = prs["ref"].to_numpy().astype(np.float64)
    tgt = prs["target"].to_numpy().astype(np.float64)
    tzone = prs["target_zone"].to_list()
    n_obs, first, src = obstacle_columns(pdec, direction, ref, tgt, tzone, zl)
    stop_pts = prs["stop_pts"].to_numpy().astype(np.float64)
    tgt_pts = prs["target_pts"].to_numpy().astype(np.float64)
    parts_ = prs["stop_types"].fill_null("").cast(pl.String).str.split(",")
    flags = np.column_stack([parts_.list.contains(t).to_numpy().astype(np.float64) for t in STOP_TYPES])
    pX = np.column_stack([stop_pts, _ratio(stop_pts, atr[pdec]), _ratio(stop_pts, em[pdec]), flags,
                          tgt_pts, _ratio(tgt_pts, atr[pdec]), _ratio(tgt_pts, em[pdec]),
                          prs["net_rr"].to_numpy().astype(np.float64), n_obs, first,
                          _ratio(first, atr[pdec])]).astype(np.float32)
    pcat = {"target_kind": _objects(prs["target_kind"]), "target_zone_kind": _objects(prs["target_zone_kind"]),
            "target_near_src": src}
    code = {o: i for i, o in enumerate(OUTCOMES)}
    fill_status = _objects(prs["fill_status"])
    filled = fill_status == "filled"
    out, rr, tx = {}, {}, {}
    for r in rules:
        o = (prs[f"out_{r}"].cast(pl.String).replace_strict(code, default=-1, return_dtype=pl.Int8).fill_null(-1)
             .to_numpy().astype(np.int8))
        o[~filled] = -1                    # §6.6: unfilled rows are never labelled with their hypothetical outcome
        out[r] = o
        rv = prs[f"r_{r}"].cast(pl.Float64).fill_null(float("nan")).to_numpy().astype(np.float64)
        rv[~filled] = np.nan
        rr[r] = rv
        tx[r] = prs[f"t_exit_{r}"].fill_null(-1).to_numpy().astype(np.int64)
    t_fill = prs["t_fill"].fill_null(-1).to_numpy().astype(np.int64)
    ttt = np.full(prs.height, np.nan)
    hit = (out[rules[0]] == 0) & (t_fill >= 0) & (tx[rules[0]] >= t_fill)
    ttt[hit] = np.log1p((tx[rules[0]][hit] - t_fill[hit]) / NS)
    removal = prs["removal_t"].fill_null(-1).to_numpy().astype(np.int64)
    data = PairData(rows, events, np.array(decs["style"].to_list(), dtype=object),
                    decs["firing_n"].to_numpy().astype(np.int64), direction, p_held, p_trend,
                    np.array(prs["pair_id"].to_list(), dtype=object), pdec, pX, pcat, fill_status,
                    prs["net_rr"].to_numpy().astype(np.float64),
                    prs["risk_per_micro"].to_numpy().astype(np.float64),
                    (prs["target_kind"] == "baseline").fill_null(False).to_numpy(), out, rr, tx, removal, ttt,
                    rules, list(days))
    if log:
        log(f"pair rows: {data.n} pairs ({int(filled.sum())} filled) over {n_dec} decision points, {len(days)} "
            f"sessions, {len(num) + len(cat)} decision inputs")
    return data


# --- a fit's columns and its matrix -----------------------------------------------------------------------------------

@dataclass
class Design:
    """A fit's input columns: decision-level (`dec_cols`, `dec_maps` for categoricals), P(held) / P(trend) flags and the
    pair columns (`pair_cols`, `pair_maps`). Saved with the fit and reused wherever it predicts."""
    dec_cols: list[str]
    dec_maps: dict[str, list]
    p_held: bool
    p_trend: bool
    pair_cols: list[str]
    pair_maps: dict[str, list]

    @property
    def names(self) -> list[str]:
        return (list(self.dec_cols) + ([P_HELD] if self.p_held else []) + ([P_TREND] if self.p_trend else [])
                + list(self.pair_cols))

    @property
    def cat_names(self) -> list[str]:
        return [c for c in self.names if c in self.dec_maps or c in self.pair_maps]

    def to_doc(self) -> dict[str, Any]:
        return {"dec_cols": self.dec_cols, "dec_maps": self.dec_maps, "p_held": self.p_held, "p_trend": self.p_trend,
                "pair_cols": self.pair_cols, "pair_maps": self.pair_maps}

    @classmethod
    def of(cls, doc: dict[str, Any]) -> "Design":
        return cls(list(doc["dec_cols"]), {k: list(v) for k, v in doc["dec_maps"].items()}, bool(doc["p_held"]),
                   bool(doc["p_trend"]), list(doc["pair_cols"]), {k: list(v) for k, v in doc["pair_maps"].items()})


def _codes(values: np.ndarray, train: np.ndarray, event: np.ndarray, rare_min: int | None) -> list | None:
    """A categorical column's codes from the training rows: sorted values; with `rare_min`, values seen in fewer
    distinct training events than that fold into `OTHER` (Q-dryrun15 (17)). None if the column has no value there."""
    seen: dict[Any, set] = {}
    for v, e in zip(values[train].tolist(), event[train].tolist()):
        if v is not None:
            seen.setdefault(v, set()).add(e)
    if not seen:
        return None
    if rare_min is None:
        return sorted(seen)
    return sorted(v for v, es in seen.items() if len(es) >= rare_min) + [st.OTHER]


def design_for(data: PairData, train: np.ndarray, *, variant: str, p_trend: bool, rare: dict[str, int],
               dec_only: list[str] | None = None, pair_only: list[str] | None = None,
               exclude: frozenset = APPROACH_COLS) -> Design:
    """The fit's columns from its training pair rows `train`: decision columns with a value there (the approach
    features excluded by default; `dec_only`: these columns only, in order, the generic arm), categorical codes from
    the training rows, the pair columns (`pair_only`: these only)."""
    dmask = np.zeros(len(data.dec.event_ids), bool)
    dmask[data.pdec[train]] = True
    dev = data.dec_event
    dec_cols: list[str] = []
    dec_maps: dict[str, list] = {}
    wanted = dec_only if dec_only is not None else data.dec.names
    for c in wanted:
        if c in (P_HELD, P_TREND):
            continue
        if dec_only is None and (c in exclude or (variant != "full" and st.is_cross_feature(c))):
            continue
        if c in data.dec.cat_vals:
            codes = _codes(data.dec.cat_vals[c], dmask, dev, rare.get(c))
            if codes is None:
                continue
            dec_cols.append(c)
            dec_maps[c] = codes
        elif c in data.dec.num_names:
            if not np.isnan(data.dec.num(c)[dmask]).all():
                dec_cols.append(c)
        elif dec_only is not None:
            raise PairDataRefused(f"input column {c} is not in the stored rows")
    use_trend = p_trend and (dec_only is None or P_TREND in dec_only)
    pair_cols: list[str] = []
    pair_maps: dict[str, list] = {}
    ev = data.event
    for c in (pair_only if pair_only is not None else list(PAIR_NUM) + list(PAIR_CAT)):
        if c in data.pcat:
            codes = _codes(data.pcat[c], train, ev, rare.get(c))
            if codes is not None:
                pair_cols.append(c)
                pair_maps[c] = codes
        elif c in PAIR_NUM:
            if not np.isnan(data.pX[train, PAIR_NUM.index(c)]).all():
                pair_cols.append(c)
        else:
            raise PairDataRefused(f"unknown pair column {c}")
    return Design(dec_cols, dec_maps, dec_only is None, use_trend, pair_cols, pair_maps)


def _encode(values: np.ndarray, codes: list) -> np.ndarray:
    m = {v: float(i) for i, v in enumerate(codes)}
    miss = m.get(st.OTHER, np.nan)
    return np.array([np.nan if x is None else m.get(x, miss) for x in values.tolist()], dtype=np.float32)


def blocks(data: PairData, design: Design, mask: np.ndarray
           ) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """(the decisions of the pair rows `mask`, each row's index into them, the decision block over the design's decision
    columns + P(held) / P(trend), the pair block over its pair columns), both float32, categoricals as codes."""
    sel = np.flatnonzero(mask)
    decs, inv = np.unique(data.pdec[sel], return_inverse=True)
    dm = np.zeros(len(data.dec.event_ids), bool)
    dm[decs] = True
    Xd = st.matrix(data.dec, design.dec_cols, design.dec_maps, dm)        # rows in decision order = `decs`
    extra = []
    if design.p_held:
        extra.append(data.p_held[decs].astype(np.float32))
    if design.p_trend:
        extra.append(data.p_trend[decs].astype(np.float32))
    if extra:
        Xd = np.column_stack([Xd, *extra])
    pc = []
    for c in design.pair_cols:
        if c in design.pair_maps:
            pc.append(_encode(data.pcat[c][sel], design.pair_maps[c]))
        else:
            pc.append(data.pX[sel, PAIR_NUM.index(c)])
    Xp = np.column_stack(pc).astype(np.float32) if pc else np.zeros((len(sel), 0), np.float32)
    return decs, inv, Xd.astype(np.float32, copy=False), Xp


def matrix(data: PairData, design: Design, mask: np.ndarray) -> np.ndarray:
    """The pair rows `mask` over the design's columns (float32): decision columns taken per decision once, then
    expanded to the pairs by index."""
    _decs, inv, Xd, Xp = blocks(data, design, mask)
    return np.hstack([Xd[inv], Xp]).astype(np.float32, copy=False)


def class_shares(y: np.ndarray, w: np.ndarray, n_class: int) -> np.ndarray:
    """The weighted class shares (the base rates)."""
    s = np.array([float(w[y == c].sum()) for c in range(n_class)])
    return s / s.sum() if s.sum() > 0 else np.full(n_class, 1.0 / n_class)


def log_seconds_to_minutes(x: float) -> float:
    return (math.expm1(x)) / 60.0

"""The day-type model (SPEC §7.1 day-type row, feature_spec F11.6 label, F3.10 inputs; owner 2026-12-05, SPEC §13
Q-dryrun15 (9)).

- **Rows:** one per session per `daytype_snapshot_min` (15) from 10:00 (the build's `daytype/<D>.parquet`), inputs as
  of that time: the `daytype_inputs` (8, features.yaml). Label: the session's EOD day type (F11.6, unchanged), trend
  = 1. Each session counts once (row weight 1 / its snapshot rows).
- **Model:** a regularised (L2) logistic regression (§7.1), inputs imputed with their training median (no missing
  flags: the model keeps at most `daytype_max_features` inputs) and standardised on the training rows. Its strength
  `C` is searched inside each training set (owner 2026-12-05, Q-dryrun15 (14)): `config/models.yaml`
  `daytype_model.l2_c_grid` {0.1, 0.3, 1, 3, 10} by `cv_folds` (3)-fold day-blocked cross-validated log loss over the
  set's sessions (contiguous blocks, one session's embargo on each side, each session counted once), the lowest
  wins (ties: the earlier grid value); `l2_c_fallback` (1.0) only when the search can't run (fewer sessions than
  2 × folds, or a fold's fitting sessions of one class).
- **Out of fold (§7 rule 2, the training order):** the day-type input of a structure fit trained on months T and
  predicting month h is, for its test rows, the day-type model trained on T; for a training row of month m, the model
  trained on (T ∩ months 1-4) − {m} if m ≤ 4 (cross-fitted, nested: never h or m), else on months 1…m−1 (expanding).
  `train_set_for` is that rule; the months 1-6 report uses it with T = 1-6 (cross-fitted 1-4, expanding 5-6).
- **Per-time gating (owner 2026-12-05, §13 Q-dryrun15 (16); supersedes (9)'s time-interaction step):** for each
  structure fit (training months T) and each snapshot time, the day-type model is used at that time only if, on T's
  training months, its out-of-fold log loss at that time is lower than the base rate's predicted the same way (each
  training set's own trend share); at a closed time P(trend) is the trend share of the training set that would have
  predicted the row. The gates are judged on training months only and applied unchanged to the test month.
- **Kept or dropped per fold (Q-dryrun15 (9), §7.2 item 2):** a structure fit uses P(trend) only if, on its own
  training months, the gated out-of-fold log loss is lower than the base rate's, i.e. at least one snapshot time is
  open (no open time = a constant input, dropped); never judged on a test month.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any

import numpy as np

from nqbot.models.lgbm import EMBARGO_SESSIONS   # §7 rule 2: the same one-session gap as the structure model

RTH_OPEN_MIN = 9 * 60 + 30   # §1.2: the 09:30 ET open, minutes after midnight (snapshot times are minutes after it)
SNAPSHOT_START_MIN = 30   # §7.1: snapshots from 10:00, 30 minutes after the 09:30 open
RELIABILITY_BINS = 5      # equal-count bins per snapshot time (as gate 16's calibration bins, §12 step 16)
CROSS_FIT_MONTHS = frozenset({1, 2, 3, 4})   # §7 rule 2: months 1-4 cross-fitted
EPS = 1e-15
TREND = "trend"


class DayTypeRefused(Exception):
    """The day-type model can't be fitted as specified (too many inputs, a one-class training set)."""


@dataclass
class DayTypeData:
    sessions: list[date]
    month: np.ndarray            # per session
    y: np.ndarray                # per session: 1 trend, 0 range
    names: list[str]
    X: np.ndarray                # per snapshot row
    row_sess: np.ndarray         # session index of each row
    row_t: np.ndarray            # the snapshot's time (ns UTC)
    row_min: np.ndarray          # minutes since the 09:30 open
    w: np.ndarray = field(init=False)

    def __post_init__(self):
        n = np.bincount(self.row_sess, minlength=len(self.sessions)).astype(np.float64)
        self.w = 1.0 / n[self.row_sess]

    def rows_of_months(self, months) -> np.ndarray:
        return np.isin(self.month[self.row_sess], list(months))


def load(inp, months, features: dict[str, Any]) -> DayTypeData:
    names = list(features["daytype_inputs"])
    if len(names) > int(features["daytype_max_features"]):
        raise DayTypeRefused(f"daytype_inputs has {len(names)} inputs, more than daytype_max_features "
                             f"{features['daytype_max_features']} (§7.1)")
    step = int(features["daytype_snapshot_min"])
    sessions, mon, ys, xs, rs, ts, mins = [], [], [], [], [], [], []
    for d in inp.days(months):
        label = inp.day_type(d)
        if label is None:
            continue
        rows = inp.daytype_rows(d)   # an input a session lacks (no Skylit boards before the reach) is null
        m = rows["minutes_since_open"].to_numpy().astype(np.float64)
        keep = (m >= SNAPSHOT_START_MIN) & (np.mod(m - SNAPSHOT_START_MIN, step) == 0)
        if not keep.any():
            continue
        i = len(sessions)
        sessions.append(d)
        mon.append(inp.month(d))
        ys.append(1.0 if label == TREND else 0.0)
        xs.append(np.column_stack([rows[c].cast(float).to_numpy() if c in rows.columns else np.full(rows.height, np.nan)
                                   for c in names])[keep])
        rs.append(np.full(int(keep.sum()), i))
        ts.append(rows["t"].to_numpy()[keep].astype(np.int64))
        mins.append(m[keep])
    return DayTypeData(sessions, np.array(mon), np.array(ys), names, np.vstack(xs).astype(np.float64),
                       np.concatenate(rs), np.concatenate(ts), np.concatenate(mins))


@dataclass
class Logit:
    med: np.ndarray
    mu: np.ndarray
    sd: np.ndarray
    coef: np.ndarray
    b: float

    def predict(self, X: np.ndarray) -> np.ndarray:
        Z = (np.where(np.isnan(X), self.med, X) - self.mu) / self.sd
        return 1.0 / (1.0 + np.exp(-(Z @ self.coef + self.b)))


def fit_logit(X: np.ndarray, y: np.ndarray, w: np.ndarray, c: float) -> Logit:
    from sklearn.linear_model import LogisticRegression

    with np.errstate(all="ignore"):
        med = np.nanmedian(X, axis=0)
    med = np.where(np.isnan(med), 0.0, med)
    Xi = np.where(np.isnan(X), med, X)
    mu = np.average(Xi, axis=0, weights=w)
    sd = np.sqrt(np.average((Xi - mu) ** 2, axis=0, weights=w))
    sd = np.where(sd > 0, sd, 1.0)
    m = LogisticRegression(C=float(c), max_iter=5000).fit((Xi - mu) / sd, y, sample_weight=w)
    return Logit(med, mu, sd, m.coef_[0].astype(np.float64), float(m.intercept_[0]))


def train_set_for(month: int, train_months) -> frozenset:
    """The months whose day-type model gives a training row of `month` its input (the rule above)."""
    if month in CROSS_FIT_MONTHS:
        return frozenset((set(train_months) & CROSS_FIT_MONTHS) - {month})
    return frozenset(range(1, month))


def search_c(data: DayTypeData, rows: np.ndarray, grid, fallback: float, k: int) -> dict[str, Any]:
    """{'c': the chosen C, 'cv': [log loss per grid value] or None, 'fallback': bool} for the training rows `rows`."""
    sess = np.unique(data.row_sess[rows])
    blocks = [b for b in np.array_split(sess, k) if len(b)] if len(sess) >= 2 * k else []
    plan = []
    for b in blocks:
        val = rows & np.isin(data.row_sess, b)
        fit = rows & ((data.row_sess < b.min() - EMBARGO_SESSIONS) | (data.row_sess > b.max() + EMBARGO_SESSIONS))
        if len(set(data.y[data.row_sess[fit]].tolist())) < 2 or not val.any():
            blocks = []
            break
        plan.append((fit, val))
    if not blocks:
        return {"c": float(fallback), "cv": None, "fallback": True}
    cv = []
    for c in grid:
        num = den = 0.0
        for fit, val in plan:
            m = fit_logit(data.X[fit], data.y[data.row_sess[fit]], data.w[fit], float(c))
            y = data.y[data.row_sess[val]]
            num += weighted_ll(m.predict(data.X[val]), y, data.w[val]) * data.w[val].sum()
            den += data.w[val].sum()
        cv.append(num / den)
    best = min(range(len(cv)), key=lambda i: (cv[i], i))
    return {"c": float(grid[best]), "cv": cv, "fallback": False}


class Bank:
    """Day-type models per training set, each with its own C searched inside the set, cached."""

    def __init__(self, data: DayTypeData, model_settings: dict[str, Any]):
        cfg = model_settings["daytype_model"]
        self.data = data
        self.grid = [float(c) for c in cfg["l2_c_grid"]]
        self.fallback = float(cfg["l2_c_fallback"])
        self.k = int(cfg["cv_folds"])
        self._fits: dict[frozenset, Logit] = {}
        self._gates: dict[frozenset, dict[int, bool]] = {}
        self.search: dict[frozenset, dict[str, Any]] = {}

    def _rows(self, months) -> np.ndarray:
        return self.data.rows_of_months(months)

    def model(self, months: frozenset) -> Logit:
        if months not in self._fits:
            r = self._rows(months)
            y = self.data.y[self.data.row_sess[r]]
            if not r.any() or len(set(y.tolist())) < 2:
                raise DayTypeRefused(f"day-type model: months {sorted(months)} have {int(r.sum())} rows and one "
                                     "class")
            self.search[months] = search_c(self.data, r, self.grid, self.fallback, self.k)
            self._fits[months] = fit_logit(self.data.X[r], y, self.data.w[r], self.search[months]["c"])
        return self._fits[months]

    def c_of(self, months) -> dict[str, Any]:
        months = frozenset(months)
        self.model(months)
        return self.search[months]

    def base(self, months: frozenset) -> float:
        s = np.isin(self.data.month, list(months))
        return float(self.data.y[s].mean())

    def predict(self, months: frozenset, rows: np.ndarray) -> np.ndarray:
        return self.model(months).predict(self.data.X[rows])

    def oof(self, train_months) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """(rows, model p, base-rate p) for every snapshot row of `train_months`, each month by `train_set_for`."""
        idx, pm, pb = [], [], []
        for m in sorted(set(train_months)):
            r = np.flatnonzero(self._rows({m}))
            if not len(r):
                continue
            s = train_set_for(m, train_months)
            idx.append(r)
            pm.append(self.predict(s, r))
            pb.append(np.full(len(r), self.base(s)))
        if not idx:
            return np.zeros(0, int), np.zeros(0), np.zeros(0)
        return np.concatenate(idx), np.concatenate(pm), np.concatenate(pb)

    def gate(self, train_months) -> dict[int, bool]:
        """{snapshot minute: the model beats the base rate there out of fold on these training months} (Q-dryrun15
        (16)); a time with no training row is closed. Each session has one row per time, so a plain mean."""
        key = frozenset(train_months)
        if key not in self._gates:
            r, pm, pb = self.oof(train_months)
            y = self.data.y[self.data.row_sess[r]]
            mins = self.data.row_min[r].astype(int)
            g = {}
            for t in sorted(set(self.data.row_min.astype(int).tolist())):
                k = mins == t
                g[t] = bool(k.any() and weighted_ll(pm[k], y[k], np.ones(k.sum())) <
                            weighted_ll(pb[k], y[k], np.ones(k.sum())))
            self._gates[key] = g
        return self._gates[key]

    def gated(self, months: frozenset, rows: np.ndarray, gate: dict[int, bool]) -> np.ndarray:
        """P(trend) of snapshot rows `rows` from the model on `months`, the set's trend share at closed times."""
        p = self.predict(months, rows)
        closed = np.array([not gate.get(int(m), False) for m in self.data.row_min[rows]], dtype=bool)
        if closed.any():
            p[closed] = self.base(months)
        return p

    def keep(self, train_months) -> dict[str, Any]:
        """Q-dryrun15 (9), (16): does the gated P(trend) beat the base rate out of fold on these training months?"""
        r, pm, pb = self.oof(train_months)
        gate = self.gate(train_months)
        y = self.data.y[self.data.row_sess[r]]
        w = self.data.w[r]
        open_ = np.array([gate[int(m)] for m in self.data.row_min[r]], dtype=bool)
        pg = np.where(open_, pm, pb)
        lm, lg, lb = weighted_ll(pm, y, w), weighted_ll(pg, y, w), weighted_ll(pb, y, w)
        return {"keep": bool(lg < lb), "logloss": lm, "gated_logloss": lg, "base_logloss": lb,
                "open_times": [t for t, o in gate.items() if o], "times": len(gate),
                "sessions": int(len(set(self.data.row_sess[r].tolist())))}


def weighted_ll(p: np.ndarray, y: np.ndarray, w: np.ndarray) -> float:
    if not len(p):
        return float("nan")
    q = np.clip(p, EPS, 1 - EPS)
    return float(np.sum(w * -(y * np.log(q) + (1 - y) * np.log(1 - q))) / np.sum(w))


def snapshot_index(data: DayTypeData, day_of_row: np.ndarray, t_of_row: np.ndarray) -> np.ndarray:
    """For each (day index into data.sessions or -1, time ns) the latest snapshot row of that day at or before the
    time, else -1 (before 10:00, or a session without day-type rows)."""
    out = np.full(len(t_of_row), -1, dtype=np.int64)
    order = np.lexsort((data.row_t, data.row_sess))
    rs, rt = data.row_sess[order], data.row_t[order]
    for s in np.unique(day_of_row[day_of_row >= 0]):
        lo, hi = np.searchsorted(rs, s, "left"), np.searchsorted(rs, s, "right")
        sel = np.flatnonzero(day_of_row == s)
        k = np.searchsorted(rt[lo:hi], t_of_row[sel], "right") - 1
        ok = k >= 0
        out[sel[ok]] = order[lo:hi][k[ok]]
    return out


def report(bank: Bank, months=(1, 2, 3, 4, 5, 6)) -> dict[str, Any]:
    """Out-of-fold log loss vs the base rate, overall and by snapshot time, with reliability bins (months 1-6 only,
    §7 rule 2b)."""
    d = bank.data
    r, pm, pb = bank.oof(months)
    y = d.y[d.row_sess[r]]
    w = d.w[r]
    mins = d.row_min[r]
    by_time = []
    for t in sorted(set(mins.tolist())):
        k = mins == t
        yy, pp = y[k], pm[k]
        order = np.argsort(pp, kind="stable")
        bins = []
        for part in np.array_split(order, min(RELIABILITY_BINS, len(order))):
            if len(part):
                bins.append({"n": int(len(part)), "mean_p": float(pp[part].mean()), "rate": float(yy[part].mean())})
        by_time.append({"minutes": float(t), "sessions": int(k.sum()), "logloss": weighted_ll(pp, yy, np.ones(k.sum())),
                        "base_logloss": weighted_ll(pb[k], yy, np.ones(k.sum())), "bins": bins,
                        "ece": float(sum(b["n"] * abs(b["mean_p"] - b["rate"]) for b in bins) / max(1, k.sum()))})
    return {"months": list(months), "sessions": int(len(set(d.row_sess[r].tolist()))), "trend_sessions":
            int(sum(d.y[s] for s in set(d.row_sess[r].tolist()))), "logloss": weighted_ll(pm, y, w),
            "base_logloss": weighted_ll(pb, y, w), "by_time": by_time}

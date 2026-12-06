"""LightGBM for the pair scorer (SPEC §7.1, §7 rule 2 per-fold step (1), feature_spec F16.6, F16.7; step 15 part 2,
owner 2026-12-06, SPEC §13 Q-dryrun15 (20)).

- **Tasks:** the outcome scorer is a multiclass model (target / stop / timeout, + breakeven exit under a breakeven
  rule, §6.3, §6.6); `E[R | timeout]` and the time to target are regressions (L2).
- **Grid (F16.7):** `lgbm_grid.search` (6 points), each scored by `lgbm_grid.cv_folds` (3)-block day-blocked
  cross-validated weighted loss inside the scorer's training months: contiguous session blocks, one session embargoed
  on each side of the validation block (§7 rule 2 purge), early stopping on the block; the lowest pooled weighted loss
  wins (ties: grid order); the final round count is the mean of the winning point's best rounds (as `models/lgbm.py`).
  The search uses the start half-life (F16.6 "the LightGBM search itself uses the start half-life").
- **Half-life (F16.6):** after the point is chosen, each `recency_halflife_months` value trains on months 1…k−2 (the
  session before month k−1 purged) at the chosen point and round count, and scores month k−1 by weighted log loss
  (each touch group once, no recency weight on the scored month); the lowest wins, ties to the start value, then
  grid order.
- **One binned set per scorer:** the training rows are binned once (`max_bin`), and every CV, half-life and final fit
  is a subset of it, so the raw matrix is freed early (§11 Low memory). Bin edges use the training months' feature
  values only (no label).
- The loss is read from LightGBM's own weighted metric at the best iteration (`multi_logloss`, `l2`), pooled over the
  blocks by their weight.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from nqbot.models import lgbm

MULTICLASS, REGRESSION = "multiclass", "regression"
METRIC = {MULTICLASS: "multi_logloss", REGRESSION: "l2"}


def params(settings: dict[str, Any], point: dict[str, int], threads: int, task: str, n_class: int = 0
           ) -> dict[str, Any]:
    p = lgbm.params(settings, point, threads)
    p["objective"] = task
    p["metric"] = METRIC[task]
    if task == MULTICLASS:
        p["num_class"] = int(n_class)
    return p


def cv_blocks(session_pos: np.ndarray, rows: np.ndarray, k: int) -> list[tuple[np.ndarray, np.ndarray]]:
    """[(fit row positions, validation row positions)] within `rows` (positions into it): contiguous session blocks,
    the fitting rows purged one session around each block."""
    sp = session_pos[rows]
    out = []
    for b in lgbm.blocks(sp, k):
        val = np.flatnonzero(np.isin(sp, b))
        fit = np.flatnonzero(lgbm.purge_mask(sp, int(b.min()), int(b.max())))
        if len(val) and len(fit):
            out.append((fit, val))
    return out


def multi_logloss(p: np.ndarray, y: np.ndarray, w: np.ndarray) -> float:
    q = np.clip(p[np.arange(len(y)), y.astype(int)], lgbm.EPS, 1.0)
    return float(np.sum(w * -np.log(q)) / np.sum(w))


def row_multi_logloss(p: np.ndarray, y: np.ndarray) -> np.ndarray:
    return -np.log(np.clip(p[np.arange(len(y)), y.astype(int)], lgbm.EPS, 1.0))


class Train:
    """One scorer's training rows, binned once. `X` is freed after binning (the caller drops its own reference)."""

    def __init__(self, X: np.ndarray, y: np.ndarray, w: np.ndarray, names: list[str], cat_idx: list[int],
                 settings: dict[str, Any], task: str, n_class: int = 0):
        import lightgbm as lgb

        self.settings = settings
        self.task = task
        self.n_class = n_class
        self.n = len(y)
        self.y = np.asarray(y, dtype=np.float64)
        self.w = np.asarray(w, dtype=np.float64)
        fx = settings["lgbm_grid"]["fixed"]
        self.ds_par = {"max_bin": int(fx["max_bin"]), "feature_pre_filter": False, "verbose": -1}
        self.full = lgb.Dataset(X, label=self.y, weight=self.w, feature_name=list(names),
                                categorical_feature=cat_idx or "auto", params=self.ds_par,
                                free_raw_data=True).construct()

    def subset(self, idx: np.ndarray, w: np.ndarray | None = None):
        d = self.full.subset(np.asarray(idx, dtype=np.int32), params=self.ds_par).construct()
        if w is not None:
            d.set_weight(np.asarray(w, dtype=np.float64))
        return d

    def _train(self, point, threads, d_fit, d_val, rounds_max: int, early: int | None):
        import lightgbm as lgb

        cb = [lgb.early_stopping(early, verbose=False)] if early else []
        return lgb.train(params(self.settings, point, threads, self.task, self.n_class), d_fit,
                         num_boost_round=rounds_max, valid_sets=[d_val] if d_val is not None else None,
                         callbacks=cb)

    def cv(self, point: dict[str, int], blocks, threads: int, stop=None, weights: np.ndarray | None = None
           ) -> dict[str, Any]:
        """{loss: pooled weighted CV loss, rounds: best rounds per block} at `point`."""
        fx = self.settings["lgbm_grid"]["fixed"]
        w = self.w if weights is None else weights
        num = den = 0.0
        rounds = []
        for fit, val in blocks:
            lgbm.check_stop(stop)
            m = self._train(point, threads, self.subset(fit, w[fit]), self.subset(val, w[val]),
                            int(fx["num_boost_round_max"]), int(fx["early_stopping_rounds"]))
            best = max(1, int(m.best_iteration or fx["num_boost_round_max"]))
            score = m.best_score["valid_0"][METRIC[self.task]]
            num += float(score) * float(w[val].sum())
            den += float(w[val].sum())
            rounds.append(best)
        lgbm.check_stop(stop)
        return {"loss": num / den if den else math.inf, "rounds": rounds}

    def fit(self, point: dict[str, int], rounds: int, threads: int, rows: np.ndarray | None = None,
            weights: np.ndarray | None = None, stop=None):
        lgbm.check_stop(stop)
        idx = np.arange(self.n) if rows is None else rows
        w = (self.w if weights is None else weights)[idx]
        return self._train(point, threads, self.subset(idx, w), None, max(1, int(rounds)), None)


def choose_point(grid: list[dict[str, Any]]) -> tuple[dict[str, int], int]:
    """(the point with the lowest CV loss, ties to grid order; its mean best round count)."""
    best = min(range(len(grid)), key=lambda i: (grid[i]["loss"], i))
    g = grid[best]
    return ({"num_leaves": int(g["num_leaves"]), "min_data_in_leaf": int(g["min_data_in_leaf"])},
            max(1, int(round(float(np.mean(g["rounds"]))))))


def choose_halflife(scores: list[dict[str, Any]], start) -> Any:
    """The half-life with the lowest forward-validation loss; ties to the start value, then grid order."""
    best = min(range(len(scores)), key=lambda i: (scores[i]["loss"], scores[i]["halflife"] != start, i))
    return scores[best]["halflife"]


def predict(booster, X: np.ndarray, task: str) -> np.ndarray:
    p = booster.predict(X)
    return np.asarray(p, dtype=np.float64)

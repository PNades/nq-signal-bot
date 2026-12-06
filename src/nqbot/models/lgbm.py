"""LightGBM for the lower models (SPEC §7.1 Algorithm, feature_spec F16.7; step 15).

The small grid (`lgbm_grid.search`: `num_leaves` × `min_data_in_leaf`, 6 points) is searched once per training set,
inside its own training months only, by `lgbm_grid.cv_folds` (3)-fold day-blocked cross-validated log loss: the
training sessions are cut into contiguous blocks; each block is predicted by a model fitted on the other sessions with
a one-session embargo on each side of the block (§7 rule 2 purge), early stopping (`early_stopping_rounds`, ≤
`num_boost_round_max`) on the predicted block. The point with the lowest pooled weighted log loss wins (ties: the
earlier point in grid order); the final model is fitted on all the training rows with the mean best round count of its
folds (F16.7). Rows are weighted (a touch group counts once, §5.4); the log loss is the weighted mean.
"""

from __future__ import annotations

import itertools
import math
from typing import Any

import numpy as np

EMBARGO_SESSIONS = 1   # §7 rule 2: one session's gap at each train/test boundary
EPS = 1e-15


class Interrupted(Exception):
    """A stop asked for between grid steps (`nqbot stop`, --until): the fit is not saved and runs again (review
    finding 6: a fit is one long chunk)."""


def check_stop(stop) -> None:
    reason = stop() if stop is not None else None
    if reason:
        raise Interrupted(reason)


def grid_points(settings: dict[str, Any]) -> list[dict[str, int]]:
    s = settings["lgbm_grid"]["search"]
    return [{"num_leaves": int(a), "min_data_in_leaf": int(b)}
            for a, b in itertools.product(s["num_leaves"], s["min_data_in_leaf"])]


def params(settings: dict[str, Any], point: dict[str, int], threads: int) -> dict[str, Any]:
    fx = settings["lgbm_grid"]["fixed"]
    return {"objective": "binary", "verbose": -1, "num_threads": int(threads), "force_col_wise": True,
            "num_leaves": int(point["num_leaves"]), "min_data_in_leaf": int(point["min_data_in_leaf"]),
            "learning_rate": float(fx["learning_rate"]), "feature_fraction": float(fx["feature_fraction"]),
            "bagging_fraction": float(fx["bagging_fraction"]), "bagging_freq": int(fx["bagging_freq"]),
            "lambda_l2": float(fx["lambda_l2"]), "max_bin": int(fx["max_bin"]),
            "deterministic": bool(fx["deterministic"]), "seed": int(fx["seed"]), "feature_pre_filter": False}


def logloss(p: np.ndarray, y: np.ndarray, w: np.ndarray) -> float:
    q = np.clip(p, EPS, 1 - EPS)
    ll = -(y * np.log(q) + (1 - y) * np.log(1 - q))
    return float(np.sum(w * ll) / np.sum(w))


def row_logloss(p: np.ndarray, y: np.ndarray) -> np.ndarray:
    q = np.clip(p, EPS, 1 - EPS)
    return -(y * np.log(q) + (1 - y) * np.log(1 - q))


def blocks(sessions: np.ndarray, k: int) -> list[np.ndarray]:
    """`k` contiguous blocks of the sorted unique session positions (day-blocked folds)."""
    s = np.unique(sessions)
    return [b for b in np.array_split(s, min(k, len(s))) if len(b)]


def purge_mask(session_pos: np.ndarray, lo: int, hi: int, embargo: int = EMBARGO_SESSIONS) -> np.ndarray:
    """Rows whose session lies outside [lo - embargo, hi + embargo]."""
    return (session_pos < lo - embargo) | (session_pos > hi + embargo)


def search_and_fit(X: np.ndarray, y: np.ndarray, w: np.ndarray, session_pos: np.ndarray, train: np.ndarray,
                   settings: dict[str, Any], threads: int, names: list[str], cat_idx: list[int],
                   log=None, stop=None) -> tuple[Any, dict[str, Any]]:
    """(the final booster, info: the grid's CV log losses and rounds, the chosen point and round count)."""
    import lightgbm as lgb

    fx = settings["lgbm_grid"]["fixed"]
    k = int(settings["lgbm_grid"]["cv_folds"])
    rounds_max, early = int(fx["num_boost_round_max"]), int(fx["early_stopping_rounds"])
    tr_sessions = session_pos[train]
    folds = []
    ds_par = {"max_bin": int(fx["max_bin"]), "feature_pre_filter": False, "verbose": -1}
    for b in blocks(tr_sessions, k):
        val = train & np.isin(session_pos, b)
        fit = train & purge_mask(session_pos, int(b.min()), int(b.max()))
        d_fit = lgb.Dataset(X[fit], label=y[fit], weight=w[fit], feature_name=names,
                            categorical_feature=cat_idx or "auto", params=ds_par, free_raw_data=False)
        d_val = lgb.Dataset(X[val], label=y[val], weight=w[val], reference=d_fit, feature_name=names,
                            categorical_feature=cat_idx or "auto", params=ds_par, free_raw_data=False)
        folds.append((fit, val, d_fit, d_val))
    grid = []
    for point in grid_points(settings):
        num = den = 0.0
        rounds = []
        for fit, val, d_fit, d_val in folds:
            check_stop(stop)
            m = lgb.train(params(settings, point, threads), d_fit, num_boost_round=rounds_max, valid_sets=[d_val],
                          callbacks=[lgb.early_stopping(early, verbose=False)])
            best = max(1, int(m.best_iteration or rounds_max))
            p = m.predict(X[val], num_iteration=best)
            num += float(np.sum(w[val] * row_logloss(p, y[val])))
            den += float(np.sum(w[val]))
            rounds.append(best)
        grid.append({**point, "cv_logloss": num / den if den else math.inf, "rounds": rounds})
        if log is not None:
            log(f"  grid {point}: cv log loss {grid[-1]['cv_logloss']:.5f}, rounds {rounds}")
    check_stop(stop)
    best_i = min(range(len(grid)), key=lambda i: (grid[i]["cv_logloss"], i))
    chosen = grid[best_i]
    n_rounds = max(1, int(round(float(np.mean(chosen["rounds"])))))
    point = {"num_leaves": chosen["num_leaves"], "min_data_in_leaf": chosen["min_data_in_leaf"]}
    d_all = lgb.Dataset(X[train], label=y[train], weight=w[train], feature_name=names,
                        categorical_feature=cat_idx or "auto", params=ds_par)
    booster = lgb.train(params(settings, point, threads), d_all, num_boost_round=n_rounds)
    return booster, {"grid": grid, "point": point, "rounds": n_rounds, "cv_folds": len(folds),
                     "train_rows": int(train.sum())}

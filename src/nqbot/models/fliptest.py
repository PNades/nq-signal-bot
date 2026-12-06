"""The pre-declared flip test (owner 2026-10-23, SPEC §12 step 15, §13 Q-flipretest (5); Q-dryrun15 (8)).

On the post-cross retests of development months 1-6 only, purged walk-forward (train months 1-3, test 4; 1-4, test 5;
1-5, test 6 = the structure fits `cf4`, `x5`, `x6`, variant `full`): the structure model with the F2.6b cross features
against the 5-minute rule alone.

- **Population:** the model events (tradeable, undamaged, labelled) whose primary member is in a post-cross role: the
  post-cross retests before a 5-minute flip (`post_cross_retest`, F2.6 step 5) and the events after a flip in the same
  cross episode (the cross features are present: `primary_minutes_since_cross` not null), as the step-13 flip
  checkpoint counts them (`step13 counts`, Q-flipretest (4)).
- **The 5-minute rule:** two buckets, flipped before the touch (not a `post_cross_retest`) or not; each bucket's held
  rate fitted on the fold's training months only (the same purged rows as the fit), touch groups weighted as one.
- **Pass (declared before any result):** the pooled held-out log loss of the model is lower than the rule's, with the
  by-day bootstrap 95% interval of the difference (model − rule) entirely below 0 (`tune_13.bootstrap_replicates`
  replicates, whole sessions, Q-dryrun15 (10)), **and** on the retests after a flip the model's log loss is no higher
  than the rule's. Log losses are weighted so each touch group counts once.
- **Failure:** the post-cross retest events and the cross features are filtered out at steps 15-16 (no rebuild; the
  structure fits rerun as variant `noretest`); nothing else changes.
- **For the owner's understanding only (nothing is kept or dropped from it):** the SHAP share of the distance, volume
  and time measures on these retests, and held-out log loss, AUC, Brier and n for each measure alone, each pair and all
  three (LightGBM on the population's training rows, the same grid search), against the rule and the full model.
"""

from __future__ import annotations

import itertools
from typing import Any

import numpy as np

from nqbot.models import lgbm
from nqbot.models import structure as st
from nqbot.tuning import stats

FOLDS = (("cf4", 4), ("x5", 5), ("x6", 6))
MEASURES = {   # F2.6b's three measures (Q-flipretest (2)); reclaim, age and node changes are not among them
    "distance": ("primary_xb_depth", "primary_xb_depth_atr", "primary_xb_depth_em"),
    "volume": ("primary_xb_vol_rel", "primary_xb_delta_rel"),
    "time": ("primary_xb_sec_beyond", "primary_xb_settled_1m", "primary_xb_settled_5m", "primary_minutes_since_cross"),
}
MSC = "primary_minutes_since_cross"


def population(rows: st.Rows) -> np.ndarray:
    return rows.ok & (rows.retest | ~np.isnan(rows.num(MSC)))


def _train_mask(rows: st.Rows, train_months, test_month: int) -> np.ndarray:
    m = rows.month == test_month
    lo, hi = int(rows.session_pos[m].min()), int(rows.session_pos[m].max())
    return np.isin(rows.month, train_months) & lgbm.purge_mask(rows.session_pos, lo, hi)


def rule_pred(rows: st.Rows, pop: np.ndarray, train: np.ndarray, test: np.ndarray) -> np.ndarray:
    """The 5-minute rule: each bucket's touch-group-weighted held rate on the training rows."""
    flipped = ~rows.retest
    tr = pop & train
    w = rows.weights(tr)
    pooled = float(np.sum(w[tr] * rows.y[tr]) / np.sum(w[tr]))
    out = np.full(len(rows.y), np.nan)
    for b in (True, False):
        k = tr & (flipped == b)
        rate = float(np.sum(w[k] * rows.y[k]) / np.sum(w[k])) if w[k].sum() > 0 else pooled
        out[test & (flipped == b)] = rate
    return out


def _wauc(p, y, w) -> float:
    from sklearn.metrics import roc_auc_score

    return float(roc_auc_score(y, p, sample_weight=w)) if len(set(y.tolist())) == 2 else float("nan")


def _metrics(p, y, w) -> dict[str, float]:
    return {"logloss": lgbm.logloss(p, y, w), "auc": _wauc(p, y, w),
            "brier": float(np.sum(w * (p - y) ** 2) / np.sum(w)), "n": int(len(y))}


def evaluate(rows: st.Rows, pm: np.ndarray, pr: np.ndarray, test_all: np.ndarray, reps: int) -> dict[str, Any]:
    """The declared pass rule on held-out predictions `pm` (model) and `pr` (rule) of the rows in `test_all`."""
    w = rows.weights(test_all)
    y = rows.y
    ll_m, ll_r = lgbm.row_logloss(pm, y), lgbm.row_logloss(pr, y)
    days = np.unique(rows.session_pos[test_all])
    num_m = np.array([np.sum((w * ll_m)[test_all & (rows.session_pos == d)]) for d in days])
    num_r = np.array([np.sum((w * ll_r)[test_all & (rows.session_pos == d)]) for d in days])
    den = np.array([np.sum(w[test_all & (rows.session_pos == d)]) for d in days])
    diff, lo, hi = stats.ratio_diff_ci(num_m, den, num_r, den, reps)
    after = test_all & ~rows.retest
    wa = rows.weights(after)
    after_m, after_r = lgbm.logloss(pm[after], y[after], wa[after]), lgbm.logloss(pr[after], y[after], wa[after])
    return {"passed": bool(diff < 0 and hi < 0 and after_m <= after_r), "diff": diff, "ci": [lo, hi],
            "replicates": reps, "days": int(len(days)), "after_flip": {"model": after_m, "rule": after_r}}


def run(rows: st.Rows, fit_docs: dict[str, dict], boosters: dict[str, Any], snap, bank, settings: dict[str, Any],
        threads: int, log=print, stop=None) -> dict[str, Any]:
    pop = population(rows)
    pm = np.full(len(rows.y), np.nan)
    pr = np.full(len(rows.y), np.nan)
    test_all = np.zeros(len(rows.y), bool)
    shap_share: dict[str, list[float]] = {k: [] for k in (*MEASURES, "other cross features", "all other inputs")}
    folds_info = []
    for name, h in FOLDS:
        doc = fit_docs[name]
        if doc["variant"] != "full" or doc["test_month"] != h:
            raise ValueError(f"flip test: fit {name} must be the full variant predicting month {h}")
        test = pop & (rows.month == h)
        train = _train_mask(rows, doc["train_months"], h)
        pred = doc["pred"]
        pm[test] = [pred[str(e)] for e in rows.event_ids[test]]
        pr[test] = rule_pred(rows, pop, train, test)[test]
        test_all |= test
        X = st.design(rows, snap, bank, doc, test)
        c = np.abs(st.contributions(boosters[name], X))
        tot = c.sum(axis=1)
        tot = np.where(tot > 0, tot, 1.0)
        used = set()
        for k, cols in MEASURES.items():
            ix = [i for i, n in enumerate(doc["names"]) if n in cols]
            used |= set(ix)
            shap_share[k].append(float((c[:, ix].sum(axis=1) / tot).mean()) if ix else 0.0)
        ix = [i for i, n in enumerate(doc["names"]) if st.is_cross_feature(n) and i not in used]
        used |= set(ix)
        shap_share["other cross features"].append(float((c[:, ix].sum(axis=1) / tot).mean()) if ix else 0.0)
        rest = [i for i in range(len(doc["names"])) if i not in used]
        shap_share["all other inputs"].append(float((c[:, rest].sum(axis=1) / tot).mean()))
        folds_info.append({"fit": name, "test_month": h, "train_months": doc["train_months"],
                           "retests": int((test & rows.retest).sum()), "after_flip": int((test & ~rows.retest).sum())})
    w = rows.weights(test_all)
    y = rows.y
    ev = evaluate(rows, pm, pr, test_all, int(settings["tune_13"]["bootstrap_replicates"]))
    after = test_all & ~rows.retest
    sub = {"all": test_all, "before a flip (retests)": test_all & rows.retest, "after a flip": after}
    table = {}
    for k, m in sub.items():
        wk = rows.weights(m)
        table[k] = {"model": _metrics(pm[m], y[m], wk[m]), "rule": _metrics(pr[m], y[m], wk[m])}
    measures = _measure_table(rows, pop, fit_docs, settings, threads, pm, pr, test_all, w, log, stop)
    return {**ev, "model_logloss": table["all"]["model"]["logloss"], "rule_logloss": table["all"]["rule"]["logloss"],
            "table": table, "folds": folds_info,
            "shap_share": {k: float(np.mean(v)) for k, v in shap_share.items()}, "measures": measures}


def _measure_table(rows, pop, fit_docs, settings, threads, pm, pr, test_all, w, log, stop) -> list[dict[str, Any]]:
    y = rows.y
    out = [{"inputs": "5-minute rule", **_metrics(pr[test_all], y[test_all], w[test_all])},
           {"inputs": "full model", **_metrics(pm[test_all], y[test_all], w[test_all])}]
    keys = list(MEASURES)
    for r in (1, 2, 3):
        for combo in itertools.combinations(keys, r):
            cols = [c for k in combo for c in MEASURES[k] if c in rows.num_names]
            X = st.matrix(rows, cols, {}, np.ones(len(y), bool))
            p = np.full(len(y), np.nan)
            for name, h in FOLDS:
                doc = fit_docs[name]
                test = pop & (rows.month == h)
                train = pop & _train_mask(rows, doc["train_months"], h)
                booster, _ = lgbm.search_and_fit(X, y, rows.weights(train), rows.session_pos, train, settings, threads,
                                                 cols, [], stop=stop)
                p[test] = booster.predict(X[test])
            out.append({"inputs": " + ".join(combo), **_metrics(p[test_all], y[test_all], w[test_all])})
            log(f"flip test: measure {' + '.join(combo)} done")
    return out

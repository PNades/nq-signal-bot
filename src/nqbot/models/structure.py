"""The structure model (SPEC §7.1 structure row, §7 rule 2 fold schedule; step 15; owner 2026-12-05, Q-dryrun15).

- **Rows:** every level-zone touch of the build (`touches/`, one row per event), inputs = the §7.1 structure inputs as
  the step-13 provisional model took them (`tuning/structure_inputs.py`: no ids, absolute prices, `dt_*` or `gp_*`)
  plus `p_trend`, the day-type model's out-of-fold P(trend) at the latest snapshot ≤ the touch (null before 10:00).
  Label held = 1, broke / timeout = 0 (owner 2026-11-14, Q-step13c (a)). Trained on the tradeable, undamaged,
  labelled events, each touch group weighted as one (§5.4).
- **Fits (§7 rule 2):** `cf1`…`cf4` cross-fit months 1-4 (month h by months 1-4 − {h}); `x5`…`x9` expanding (month k
  by months 1…k−1); the fold-7 model (`x7`, months 1-6) explains the model on months 1-6 (§7 rule 2b). The flip test
  uses `cf4`, `x5`, `x6` (train 1-3 / 1-4 / 1-5, test 4 / 5 / 6). Every fit purges one session on each side of its
  predicted month (§7 rule 2), searches the grid inside its training months (`models/lgbm.py`) and drops `p_trend` if
  the day-type model doesn't beat the base rate on its training months (`daytype_model.Bank.keep`).
- **Variants:** `full`, or `noretest` after a failed flip test (Q-dryrun15 (8)): the post-cross retest events and the
  F2.6b cross features removed, nothing else changed.
- **Each fit's own encoding (owner 2026-12-05, review finding 3):** its input columns are those with a value in its
  training rows, and each categorical column's codes are its training rows' sorted values (a value unseen there is
  null); both are saved with the fit and reused wherever it predicts, so a fit never depends on the other months
  loaded beside it.
- **Rare categories (owner 2026-12-05, §13 Q-dryrun15 (17)):** for the columns in `config/models.yaml`
  `structure_model.rare_category_columns` (`es_member_types`), a value with fewer than `rare_category_min_events`
  (100, §7 rule 6's minimum bucket) events in the fit's training rows, or never seen in them, is read as one value
  `OTHER`, counted on the training rows only; the saved map ends in `OTHER`, so predicting reads unseen values the same
  way.
- **Cache (review findings 1, 2):** a fit is reused only under the same settings digest, which covers the model
  settings and the source of the model code (`CODE_FILES`), so any change refits.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np

from nqbot.models import daytype_model as dtm
from nqbot.models import lgbm
from nqbot.tuning import structure_inputs as si

MODEL_VERSION = 4   # 4: rare categories as OTHER (Q-dryrun15 (17)); 3: P(trend) gated per snapshot time (16); 2: own codes
OTHER = "__other__"   # the folded value of a rare-category column (never a real value: real ones are type names)
# the source the fits depend on (review finding 2): any change gives a new digest, so cached fits and chunks are redone
CODE_FILES = ("models/daytype_model.py", "models/fliptest.py", "models/inputs.py", "models/lgbm.py",
              "models/model_settings.py", "models/structure.py", "tuning/structure_inputs.py", "tuning/stats.py")
FITS: dict[str, tuple[tuple[int, ...], int]] = {
    "cf1": ((2, 3, 4), 1), "cf2": ((1, 3, 4), 2), "cf3": ((1, 2, 4), 3), "cf4": ((1, 2, 3), 4),
    "x5": ((1, 2, 3, 4), 5), "x6": ((1, 2, 3, 4, 5), 6), "x7": ((1, 2, 3, 4, 5, 6), 7),
    "x8": ((1, 2, 3, 4, 5, 6, 7), 8), "x9": ((1, 2, 3, 4, 5, 6, 7, 8), 9)}
EXPLAIN_FIT = "x7"          # §7 rule 2b: model explanations use the fold-7 models on months 1-6
VARIANTS = ("full", "noretest")
P_TREND = "p_trend"
EVENT_COLS = ["event_id", "touch_group_id", "day", "ts", "tradeable", "label", "damage_drop", "post_cross_retest",
              "event_type"]
# F2.6b cross features as the zone rows carry them (the primary member's values and `members_post_cross`)
CROSS_PREFIX = "primary_xb_"
CROSS_COLS = frozenset({"primary_minutes_since_cross", "primary_cross_count_today", "n_post_cross"})
SHAP_MAX_ROWS = 50_000      # §11 Low memory: SHAP on <= 50k sampled rows
SHAP_SEED = 15


def is_cross_feature(name: str) -> bool:
    return name.startswith(CROSS_PREFIX) or name in CROSS_COLS


@dataclass
class Rows:
    event_ids: np.ndarray
    group: np.ndarray
    day: np.ndarray              # date per row
    month: np.ndarray
    session_pos: np.ndarray
    t: np.ndarray                # touch time, ns UTC
    y: np.ndarray
    ok: np.ndarray               # model events: tradeable, undamaged, labelled
    retest: np.ndarray           # post-cross retest events (F2.6 step 5)
    X: np.ndarray                # float32, the numeric inputs (`num_names`)
    num_names: list[str]
    cat_vals: dict[str, np.ndarray]   # the categorical inputs' raw values (None = null), encoded per fit
    days: list[date] = field(default_factory=list)

    @property
    def names(self) -> list[str]:
        return list(self.num_names) + list(self.cat_vals)

    def num(self, name: str) -> np.ndarray:
        return self.X[:, self.num_names.index(name)]

    def weights(self, mask: np.ndarray) -> np.ndarray:
        """1 / the touch group's events in `mask` (§5.4), 0 outside it."""
        w = np.zeros(len(self.y))
        g = self.group[mask]
        _, inv, cnt = np.unique(g, return_inverse=True, return_counts=True)
        w[mask] = 1.0 / cnt[inv]
        return w


def _kind(dtype) -> str:
    import polars as pl

    if dtype == pl.Null:
        return "null"
    if dtype in (pl.String, pl.Utf8, pl.Categorical):
        return "string"
    if isinstance(dtype, pl.List):
        return "list"
    return "numeric"


def load_rows(inp, months, log=None) -> Rows:
    import polars as pl

    days = inp.days(months)
    t_frames, e_frames = [], []
    for d in days:
        t_frames.append(inp.touches(d))
        e_frames.append(inp.events(d, EVENT_COLS))
    tch = pl.concat(t_frames, how="diagonal_relaxed").sort(["day", "ts", "event_id"])
    evs = pl.concat(e_frames, how="diagonal_relaxed")
    evs = tch.select(["event_id"]).join(evs, on="event_id", how="left", maintain_order="left")
    if evs["touch_group_id"].null_count():
        raise ValueError(f"{evs['touch_group_id'].null_count()} touch rows have no event")
    num, cat = si.input_columns([(c, _kind(tch.schema[c])) for c in tch.columns])
    num = [c for c in num if tch[c].null_count() < tch.height]
    cat = [c for c in cat if tch[c].null_count() < tch.height]
    X = np.column_stack([tch[c].cast(pl.Float64).to_numpy() for c in num]).astype(np.float32)
    cat_vals = {c: np.array(tch[c].to_list(), dtype=object) for c in cat}   # encoded per fit (finding 3)
    day = np.array([date.fromisoformat(x) for x in tch["day"].to_list()])
    pos = {d: i for i, d in enumerate(days)}
    label = evs["label"].to_list()
    ok = (evs["tradeable"].fill_null(False).to_numpy() & ~evs["damage_drop"].fill_null(False).to_numpy()
          & np.array([x is not None for x in label]))
    if log:
        log(f"structure rows: {tch.height} events over {len(days)} sessions, {len(num) + len(cat)} inputs")
    return Rows(evs["event_id"].to_numpy(), evs["touch_group_id"].to_numpy(), day,
                np.array([inp.month(d) for d in day]), np.array([pos[d] for d in day]),
                tch["ts"].to_numpy().astype(np.int64), np.array([1.0 if x == "held" else 0.0 for x in label]),
                ok, evs["post_cross_retest"].fill_null(False).to_numpy(), X, num, cat_vals, days)


def rare_rule(models: dict[str, Any]) -> dict[str, int]:
    """{column: the minimum training events a value needs to keep its own code} (config/models.yaml)."""
    sm = models["structure_model"]
    return {c: int(sm["rare_category_min_events"]) for c in sm["rare_category_columns"]}


def fit_columns(rows: Rows, train: np.ndarray, variant: str, exclude: frozenset = frozenset(),
                rare: dict[str, int] | None = None) -> tuple[list[str], dict[str, list]]:
    """(the fit's input columns, {categorical column: its codes' values}) from its training rows only; `exclude`:
    columns left out (the step-15 day-identifier check, Q-dryrun15 (16)); `rare`: {column: minimum training events},
    the rarer values folded into `OTHER`, which ends that column's map (Q-dryrun15 (17))."""
    rare = rare or {}
    cols, maps = [], {}
    for j, c in enumerate(rows.num_names):
        if c in exclude:
            continue
        if (variant == "full" or not is_cross_feature(c)) and not np.isnan(rows.X[train, j]).all():
            cols.append(c)
    for c, v in rows.cat_vals.items():
        if c in exclude or (variant != "full" and is_cross_feature(c)):
            continue
        counts = Counter(x for x in v[train].tolist() if x is not None)
        if not counts:
            continue
        cols.append(c)
        if c in rare:
            maps[c] = sorted(x for x, n in counts.items() if n >= rare[c]) + [OTHER]
        else:
            maps[c] = sorted(counts)
    return cols, maps


def matrix(rows: Rows, cols: list[str], cat_maps: dict[str, list], mask: np.ndarray) -> np.ndarray:
    """Rows `mask` over `cols` (float32): numeric values as stored, categorical by the fit's codes (unseen = null, or
    `OTHER` where the map ends in it); a column the rows lack is null."""
    idx = {c: j for j, c in enumerate(rows.num_names)}
    n = int(mask.sum())
    out = np.full((n, len(cols)), np.nan, dtype=np.float32)
    for k, c in enumerate(cols):
        if c in cat_maps:
            if c in rows.cat_vals:
                code = {v: float(i) for i, v in enumerate(cat_maps[c])}
                miss = code.get(OTHER, np.nan)
                out[:, k] = [np.nan if x is None else code.get(x, miss) for x in rows.cat_vals[c][mask].tolist()]
        elif c in idx:
            out[:, k] = rows.X[mask, idx[c]]
    return out


def snapshot_rows(rows: Rows, dt: dtm.DayTypeData) -> np.ndarray:
    """Each event's latest day-type snapshot row at or before its touch, else -1."""
    sidx = {d: i for i, d in enumerate(dt.sessions)}
    day_of = np.array([sidx.get(d, -1) for d in rows.day])
    return dtm.snapshot_index(dt, day_of, rows.t)


def p_trend_for(rows: Rows, snap: np.ndarray, bank: dtm.Bank, train_months, test_month: int,
                mask: np.ndarray) -> np.ndarray:
    """P(trend) for the rows in `mask` by the out-of-fold rule (test rows: the model on the training months), gated per
    snapshot time by the fit's own training months (Q-dryrun15 (16))."""
    out = np.full(len(rows.y), np.nan)
    gate = bank.gate(train_months)
    for m in sorted(set(rows.month[mask].tolist())):
        s = frozenset(train_months) if m == test_month else dtm.train_set_for(m, train_months)
        sel = np.flatnonzero(mask & (rows.month == m) & (snap >= 0))
        if len(sel):
            out[sel] = bank.gated(s, snap[sel], gate)
    return out


def code_digest() -> str:
    """sha256 of `CODE_FILES` (line endings normalised, so both machines agree)."""
    root = Path(__file__).resolve().parent.parent
    h = hashlib.sha256()
    for f in CODE_FILES:
        h.update(f.encode())
        h.update((root / f).read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()


def settings_digest(settings: dict[str, Any], features: dict[str, Any], models: dict[str, Any]) -> str:
    blob = json.dumps({"lgbm": settings["lgbm_grid"], "daytype": models["daytype_model"],
                       "structure": models["structure_model"],
                       "dt_inputs": features["daytype_inputs"], "dt_step": features["daytype_snapshot_min"],
                       "dt_max": features["daytype_max_features"], "embargo": lgbm.EMBARGO_SESSIONS,
                       "v": MODEL_VERSION, "code": code_digest()}, sort_keys=True, default=str)
    return hashlib.sha256(blob.encode()).hexdigest()[:10]


def fit_paths(fits_dir: Path, name: str, variant: str) -> tuple[Path, Path]:
    return fits_dir / f"{name}_{variant}.json", fits_dir / f"{name}_{variant}.txt"


def cached(fits_dir: Path, name: str, variant: str, digest: str, key: str, lkey: str) -> dict | None:
    j, m = fit_paths(fits_dir, name, variant)
    if not (j.exists() and m.exists()):
        return None
    doc = json.loads(j.read_text(encoding="utf-8"))
    if doc.get("digest") != digest or doc.get("build_key") != key or doc.get("labels_key") != lkey:
        return None
    return doc


def run_fit(rows: Rows, snap: np.ndarray, bank: dtm.Bank, name: str, variant: str, settings: dict[str, Any],
            threads: int, fits_dir: Path, digest: str, key: str, lkey: str, log=print, stop=None,
            exclude: frozenset = frozenset(), rare: dict[str, int] | None = None) -> dict[str, Any]:
    """Fit one structure model and write its predictions for every event of its test month."""
    import time

    from nqbot.storage import atomic_write_json, atomic_write_text

    if variant not in VARIANTS:
        raise ValueError(variant)
    t0 = time.monotonic()
    train_months, test_month = FITS[name]
    keep_rows = np.ones(len(rows.y), bool) if variant == "full" else ~rows.retest
    test = keep_rows & (rows.month == test_month)
    lo, hi = int(rows.session_pos[rows.month == test_month].min()), int(rows.session_pos[rows.month == test_month].max())
    train = keep_rows & rows.ok & np.isin(rows.month, train_months) & lgbm.purge_mask(rows.session_pos, lo, hi)
    dt_keep = bank.keep(train_months)
    names, cat_maps = fit_columns(rows, train, variant, exclude, rare)
    X = matrix(rows, names, cat_maps, np.ones(len(rows.y), bool))
    cat_idx = [i for i, c in enumerate(names) if c in cat_maps]
    if dt_keep["keep"]:
        p = p_trend_for(rows, snap, bank, train_months, test_month, train | test)
        X = np.column_stack([X, p.astype(np.float32)])
        names = names + [P_TREND]
    w = rows.weights(train)
    log(f"{name} ({variant}): train months {list(train_months)} ({int(train.sum())} events), test month {test_month} "
        f"({int(test.sum())} events), p_trend {'kept' if dt_keep['keep'] else 'dropped'}")
    booster, info = lgbm.search_and_fit(X, rows.y, w, rows.session_pos, train, settings, threads, names, cat_idx,
                                        log=log, stop=stop)
    p = booster.predict(X[test])
    gain = booster.feature_importance("gain")
    split = booster.feature_importance("split")
    imp = sorted(({"feature": n, "gain": float(g), "split": int(s)} for n, g, s in zip(names, gain, split)),
                 key=lambda r: -r["gain"])
    j, m = fit_paths(fits_dir, name, variant)
    fits_dir.mkdir(parents=True, exist_ok=True)
    atomic_write_text(m, booster.model_to_string())
    doc = {"name": name, "variant": variant, "excluded": sorted(exclude), "build_key": key, "labels_key": lkey, "digest": digest,
           "train_months": list(train_months), "test_month": test_month, "daytype": dt_keep, "names": names,
           "cat_maps": cat_maps, **info, "importance": imp,
           "pred": {str(e): float(x) for e, x in zip(rows.event_ids[test], p)}, "sec": round(time.monotonic() - t0, 1)}
    atomic_write_json(j, doc)
    log(f"{name} ({variant}): done in {doc['sec']} s, point {info['point']}, {info['rounds']} rounds")
    return doc


def design(rows: Rows, snap: np.ndarray, bank: dtm.Bank, doc: dict[str, Any], mask: np.ndarray) -> np.ndarray:
    """The fit's input matrix for the rows in `mask` (its own columns, p_trend by its own rule)."""
    X = matrix(rows, [c for c in doc["names"] if c != P_TREND], doc["cat_maps"], mask)
    if P_TREND in doc["names"]:
        p = p_trend_for(rows, snap, bank, doc["train_months"], doc["test_month"], mask)[mask]
        X = np.column_stack([X, p.astype(np.float32)])
    return X


def contributions(booster, X: np.ndarray) -> np.ndarray:
    """TreeSHAP values (LightGBM's own `pred_contrib`), the bias column dropped; held log-odds."""
    return booster.predict(X, pred_contrib=True)[:, :-1]


def sample_rows(mask: np.ndarray, cap: int = SHAP_MAX_ROWS, seed: int = SHAP_SEED) -> np.ndarray:
    idx = np.flatnonzero(mask)
    if len(idx) <= cap:
        return mask
    pick = np.random.default_rng(seed).choice(idx, size=cap, replace=False)
    out = np.zeros(len(mask), bool)
    out[pick] = True
    return out


def day_constant(rows: Rows, mask: np.ndarray) -> list[str]:
    """Inputs whose non-null value is the same all session in every session of `mask` (and not null everywhere):
    the Q-dryrun15 (7) day-constant list (§12 step 15, owner 2026-10-24)."""
    sel = np.flatnonzero(mask)
    order = np.argsort(rows.session_pos[sel], kind="stable")
    sp = rows.session_pos[sel][order]
    starts = np.flatnonzero(np.r_[True, sp[1:] != sp[:-1]])
    maps = {c: sorted({x for x in v[mask].tolist() if x is not None}) for c, v in rows.cat_vals.items()}
    out = []
    for name in rows.names:
        x = matrix(rows, [name], maps, mask)[:, 0].astype(np.float64)[order]
        if np.isnan(x).all():
            continue
        with np.errstate(invalid="ignore"):
            lo = np.fmin.reduceat(x, starts)
            hi = np.fmax.reduceat(x, starts)
        same = (lo == hi) | (np.isnan(lo) & np.isnan(hi))
        if same.all():
            out.append(name)
    return out

"""Step 15, part 2 (owner 2026-12-06, SPEC §12 step 15, §13 Q-dryrun15 (20)): the pair scorer on build 721ee9eaa8b2 /
labels 8df1c0ade0a6, months 1-9 only (`models/inputs.py` refuses months 10-12 and the top-up months).

Job `step15_pairs` (`nqbot step15 pairs-plan [--fold 7]`, then `nqbot run step15_pairs --until HH:MM`). It reads part
1's results (P(held) from the structure fits, the day-type models for P(trend), the flip-test variant) under the
**current** part-1 digest and refuses until `step15_lower` has run under it. The schedule (§7 rule 2, F16.6, F16.7):

- no-breakeven (3-outcome) scorers k = 5…8, each trained on months 1…k−1 (the session before month k purged) and
  predicting month k and, when k = m−1, the test month m of fold m (7, 8, 9); k = 9 (fold 10, the sealed set) is
  step 20's;
- per scorer: `grid:k<k>:p<i>` (one `lgbm_grid` point's 3-block CV, half-life 6), `half:k<k>:<h>` (one
  `recency_halflife_months` value by forward validation: months 1…k−2 → month k−1), `final:k<k>` (the scorer, its
  `E[R | timeout]` and time-to-target regressions, the predictions), `base:k<k>` (the logistic baseline) and
  `gen:k<k>` (the generic-features-only arm, Q-dryrun15 (14) (f)), both report only;
- per fold m: `select:f<m>` (the entry-style set, then the breakeven rule, by re-simulating on the tuning months 5…m−1
  the trades the no-breakeven scorers select at `tuning_start`), `be:<rule>:k<k>/<folds>` (the 4-outcome scorers of
  the rule a fold chose, at scorer k's point and half-life; done at once when no planned fold needs it),
  `calib:f<m>` (§7 rule 3, on the filled decision-point candidates of the tuning months); then `report`.

Every chunk id ends in `@<digest>` (this job's settings and code, plus the part-1 digest it read), so a change redoes
the work. Outputs: `<data_dir>/jobs/step15_pairs/` (fits, predictions, choices, calibrators); the report
`<reports_dir>/step15/pairs.md` shows months 5-6 numbers only, and for anything trained or tuned on months 7-8 only its
automatic choices (§7 rule 2b).
"""

from __future__ import annotations

import hashlib
import json
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np

from nqbot.calendar import ET
from nqbot.checks.step8b import Env
from nqbot.models import calibrate as cal
from nqbot.models import daytype_model as dtm
from nqbot.models import inputs as inp_mod
from nqbot.models import lgbm
from nqbot.models import model_settings
from nqbot.models import pair_baseline as pb
from nqbot.models import pair_data as pdm
from nqbot.models import pair_lgbm as pl_
from nqbot.models import pair_select as sel
from nqbot.models import structure as st
from nqbot.storage import atomic_write_json, atomic_write_text

JOB = "step15_pairs"
PAIR_MODEL_VERSION = 1
SCORERS = (5, 6, 7, 8)          # §7 rule 2: scorers k = 5…m−1 for folds m = 7, 8, 9 (k = 9 is fold 10's, step 20)
FOLDS = (7, 8, 9)
TUNING_FIRST = 5                # §7 rule 2: tuning months 5…m−1
DEV = (1, 2, 3, 4, 5, 6)
EXPLAIN_SCORER = 6              # §7 rule 2b: explanations use the fold-7 models (pair scorer through month 5)
N3 = 3                          # target / stop / timeout
CODE_FILES = ("models/pair_data.py", "models/pair_lgbm.py", "models/pair_baseline.py", "models/pair_select.py",
              "models/calibrate.py", "checks/step15_pairs.py", "tuning/policy.py", "tuning/stats.py",
              "labeler/costs.py", "labeler/params.py")
TARGET_CLASS = 0
GENERIC_PAIR = ["stop_pts", "stop_atr", "stop_em", "target_pts", "target_atr", "target_em", "net_rr"]
RELIABILITY_BINS = 5            # as gate 16's calibration bins (§12 step 16)


class PairsRefused(Exception):
    pass


# --- paths -------------------------------------------------------------------------------------------------------------

def job_dir(env: Env) -> Path:
    return env.paths.data_dir / "jobs" / JOB


def report_dir(env: Env) -> Path:
    return env.paths.reports_dir / "step15"


def plan_file(env: Env) -> Path:
    return job_dir(env) / "plan.json"


def part1_dir(env: Env) -> Path:
    return env.paths.data_dir / "jobs" / "step15_lower"


def _f(env: Env, *parts: str) -> Path:
    return job_dir(env).joinpath(*parts)


# --- settings, digest -------------------------------------------------------------------------------------------------

def pair_settings(models: dict[str, Any]) -> dict[str, Any]:
    """The pair sections of `config/models.yaml`, checked."""
    need = {"pair_scorer": ("calib_isotonic_min_weight", "rare_category_columns", "rare_category_min_events"),
            "pair_baseline": ("l2_c", "max_iter"), "pair_generic": ("columns",)}
    for sec, keys in need.items():
        miss = [k for k in keys if k not in (models.get(sec) or {})]
        if miss:
            raise PairsRefused(f"config/models.yaml: {sec} lacks {miss}")
    return {k: models[k] for k in need}


def code_digest() -> str:
    root = Path(__file__).resolve().parent.parent
    h = hashlib.sha256()
    for f in CODE_FILES:
        h.update(f.encode())
        h.update((root / f).read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()


def part1_digest(env: Env) -> str:
    return st.settings_digest(env.settings, env.features, model_settings.load())


def digest(env: Env, p1: str, variant: str) -> str:
    s = env.settings
    blob = json.dumps({"p1": p1, "variant": variant, "pairs": pair_settings(model_settings.load()),
                       "structure_model": model_settings.load()["structure_model"],
                       "lgbm": s["lgbm_grid"], "recency": s["recency_halflife_months"], "start": s["tuning_start"],
                       "style_sets": s["style_set_grid"], "styles": s["enabled_entry_styles"],
                       "be": s["be_trigger"], "tie": s["style_tie_ev_r"], "gate": s["gate_account"],
                       "reps": s["tune_13"]["bootstrap_replicates"], "paths": s["bootstrap_paths"],
                       "costs": [s["default_commission_per_micro_rt"], s["exit_slippage_ticks"],
                                 s["be_offset_ticks"]],
                       "v": PAIR_MODEL_VERSION, "code": code_digest()}, sort_keys=True, default=str)
    return hashlib.sha256(blob.encode()).hexdigest()[:10]


def part1_state(env: Env, key: str, lkey: str) -> tuple[str, str, dict[str, dict[str, Any]]]:
    """(the part-1 digest, its flip-test variant, its main fits' docs), refused unless step15_lower ran under the
    current part-1 digest."""
    from nqbot.checks import step15 as s15

    p1 = part1_digest(env)
    try:
        variant = s15.variant_now(env, p1)
    except s15.Step15Refused as e:
        raise PairsRefused(f"part 1 has not run under its current digest {p1} ({e}): run step15_lower first") from None
    docs = {}
    for n in s15.MAIN_FITS:
        doc = st.cached(s15.fits_dir(env), n, variant, p1, key, lkey)
        if doc is None:
            raise PairsRefused(f"part-1 fit {n} ({variant}) under digest {p1} is missing: run step15_lower first")
        docs[n] = doc
    return p1, variant, docs


def scorers_of(folds) -> list[int]:
    return sorted({k for m in folds for k in range(TUNING_FIRST, m)})


def fold_tag(folds) -> str:
    return "f" + "".join(str(m) for m in sorted(folds))


def rule_names(env: Env) -> list[str]:
    return pdm.rule_names(env.settings)


def chunk_bases(env: Env, folds) -> list[str]:
    rules = rule_names(env)
    ks = scorers_of(folds)
    out = ["prep"]
    for k in ks:
        out += [f"grid:k{k}:p{i}" for i in range(len(lgbm.grid_points(env.settings)))]
        out += [f"half:k{k}:{_h(h)}" for h in env.settings["recency_halflife_months"]["grid"]]
        out += [f"final:k{k}", f"base:k{k}", f"gen:k{k}"]
    out += [f"select:f{m}" for m in sorted(folds)]
    out += [f"be:{r}:k{k}/{fold_tag(folds)}" for r in rules[1:] for k in ks]
    out += [f"calib:f{m}" for m in sorted(folds)]
    out.append("report")
    return out


def _h(h) -> str:
    return "none" if h is None else f"{float(h):g}"


def _h_of(text: str):
    return None if text == "none" else float(text)


def pairs_plan(env: Env, fold: int | None = None, key: str = inp_mod.INPUT_BUILD, lkey: str = inp_mod.INPUT_LABELS
               ) -> dict[str, Any]:
    if fold is not None and fold not in FOLDS:
        raise PairsRefused(f"fold {fold}: the walk-forward folds are {list(FOLDS)}")
    inp = inp_mod.open_inputs(env.paths.data_dir, env.settings, key, lkey)
    p1, variant, _docs = part1_state(env, key, lkey)
    ps = pair_settings(model_settings.load())
    first = inp.days((1,))[0]
    import polars as pl

    have = set(pl.read_parquet_schema(inp.path("touches", first))) | {pdm.P_TREND, "entry_style"}
    missing = [c for c in ps["pair_generic"]["columns"] if c not in have]
    if missing:
        raise PairsRefused(f"pair_generic.columns not in the stored rows: {missing}")
    folds = (fold,) if fold else FOLDS
    dg = digest(env, p1, variant)
    plan = {"build_key": inp.key, "labels_key": inp.lkey, "part1_digest": p1, "variant": variant,
            "folds": list(folds), "scorers": scorers_of(folds), "digest": dg,
            "chunks": [f"{b}@{dg}" for b in chunk_bases(env, folds)], "inputs": inp.describe(),
            "written": datetime.now(ET).isoformat()}
    atomic_write_json(plan_file(env), plan)
    return plan


def load_plan(env: Env) -> dict[str, Any]:
    p = plan_file(env)
    if not p.exists():
        raise PairsRefused("no step-15 pairs plan: `nqbot step15 pairs-plan` first")
    plan = json.loads(p.read_text(encoding="utf-8"))
    p1, variant, _ = part1_state(env, plan["build_key"], plan["labels_key"])
    dg = digest(env, p1, variant)
    if plan["digest"] != dg:
        raise PairsRefused(f"the pair settings, code or part-1 results changed since the plan ({plan['digest']} -> {dg}):"
                           " re-plan (`nqbot step15 pairs-plan`)")
    return plan


# --- the data, loaded once per run -------------------------------------------------------------------------------------

class Data:
    def __init__(self, env: Env, plan: dict[str, Any], threads: int):
        self.env = env
        self.plan = plan
        self.digest = plan["digest"]
        self.threads = threads
        self.stop = None
        self.models = model_settings.load()
        self.ps = pair_settings(self.models)
        self.inp = inp_mod.open_inputs(env.paths.data_dir, env.settings, plan["build_key"], plan["labels_key"])
        _p1, self.variant, docs = part1_state(env, plan["build_key"], plan["labels_key"])
        self.dt = dtm.load(self.inp, inp_mod.STEP15_MONTHS, env.features)
        self.bank = dtm.Bank(self.dt, self.models)
        self.data = pdm.load(self.inp, inp_mod.STEP15_MONTHS, self.variant, docs, self.bank, self.dt, env.settings,
                             log=env.echo)
        self.rules = self.data.rules
        self.rare = {c: int(self.ps["pair_scorer"]["rare_category_min_events"])
                     for c in self.ps["pair_scorer"]["rare_category_columns"]}
        all_days = self.inp.days(tuple(sorted(set(self.inp.month_of.values()))))
        self.first_pos = {m: min(i for i, d in enumerate(all_days) if self.inp.month(d) == m)
                          for m in sorted(set(self.inp.month_of.values()))}
        self.month_days = {m: [d.isoformat() for d in self.inp.days((m,))] for m in sorted(set(self.inp.month_of.values()))}
        self._train: dict[tuple, pl_.Train] = {}

    # --- masks ------------------------------------------------------------------------------------------------------
    def labelled(self, rule: str) -> np.ndarray:
        return self.data.out[rule] >= 0

    def train_mask(self, k: int, rule: str = "none") -> np.ndarray:
        """Scorer k's training rows: filled, labelled, months 1…k−1, the session before month k purged (§7 rule 2)."""
        d = self.data
        return (self.labelled(rule) & (d.month < k) & (d.session_pos < self.first_pos[k] - lgbm.EMBARGO_SESSIONS))

    def keep_trend(self, k: int) -> bool:
        return bool(self.bank.keep(st.FITS[f"x{k}"][0])["keep"])

    def weights(self, mask: np.ndarray, newest: int, halflife) -> np.ndarray:
        d = self.data
        return pdm.pair_weights(d.event, d.group, mask) * pdm.recency(d.month, newest, halflife)

    def design(self, k: int, kind: str = "lgbm") -> pdm.Design:
        train = self.train_mask(k)
        if kind == "gen":
            cols = list(self.ps["pair_generic"]["columns"]) + ["entry_style"]
            return pdm.design_for(self.data, train, variant=self.variant, p_trend=self.keep_trend(k), rare=self.rare,
                                  dec_only=cols, pair_only=GENERIC_PAIR)
        return pdm.design_for(self.data, train, variant=self.variant, p_trend=self.keep_trend(k), rare=self.rare)

    def train_set(self, k: int, rule: str = "none", kind: str = "lgbm") -> tuple[pl_.Train, np.ndarray, pdm.Design]:
        """The binned training rows of scorer k (`rule`'s labels), cached for the run (only the latest kept)."""
        key = (k, rule, kind)
        mask = self.train_mask(k, rule)
        des = self.design(k, kind)
        if key not in self._train:
            self._train.clear()
            X = pdm.matrix(self.data, des, mask)
            y = self.data.out[rule][mask].astype(np.float64)
            w = self.weights(mask, k - 1, self.env.settings["recency_halflife_months"]["start"])[mask]
            cat_idx = [i for i, c in enumerate(des.names) if c in des.cat_names]
            n_class = N3 if rule == "none" else len(pdm.OUTCOMES)
            self._train[key] = pl_.Train(X, y, w, des.names, cat_idx, self.env.settings, pl_.MULTICLASS, n_class)
            del X
        return self._train[key], mask, des

    def predict_mask(self, k: int) -> tuple[np.ndarray, list[int]]:
        """The pair rows scorer k predicts: month k (its out-of-fold month) and month k+1 when that is a planned
        test month."""
        months = [k] + ([k + 1] if k + 1 in FOLDS else [])
        return np.isin(self.data.month, months), months


# --- small helpers ------------------------------------------------------------------------------------------------

def _save_doc(path: Path, doc: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_json(path, doc)


def _read(path: Path, digest: str) -> dict[str, Any] | None:
    if not path.exists():
        return None
    doc = json.loads(path.read_text(encoding="utf-8"))
    return doc if doc.get("digest") == digest else None


def _need(path: Path, digest: str, what: str) -> dict[str, Any]:
    doc = _read(path, digest)
    if doc is None:
        raise PairsRefused(f"{what} is not done under this plan's digest")
    return doc


def _write_preds(path: Path, d: Data, mask: np.ndarray, cols: dict[str, np.ndarray]) -> None:
    import polars as pl

    from nqbot.storage import atomic_write_bytes

    idx = np.flatnonzero(mask)
    df = pl.DataFrame({"idx": idx.astype(np.int64), "pair_id": d.data.pair_ids[idx].tolist(),
                       "month": d.data.month[idx].astype(np.int64), **{k: np.asarray(v) for k, v in cols.items()}})
    path.parent.mkdir(parents=True, exist_ok=True)
    import io

    buf = io.BytesIO()
    df.write_parquet(buf)
    atomic_write_bytes(path, buf.getvalue())


def read_preds(path: Path, d: Data):
    import polars as pl

    df = pl.read_parquet(path)
    idx = df["idx"].to_numpy()
    if not np.array_equal(d.data.pair_ids[idx], np.array(df["pair_id"].to_list(), dtype=object)):
        raise PairsRefused(f"{path}: its rows don't match the loaded pairs (re-plan)")
    return df


def _probs(df, n: int) -> np.ndarray:
    return np.column_stack([df[f"p{c}"].to_numpy() for c in range(n)])


# --- chunks: one scorer -----------------------------------------------------------------------------------------------

def chunk_prep(d: Data) -> dict[str, Any]:
    data = d.data
    out = {"digest": d.digest, "pairs": data.n, "decisions": int(len(data.dec.event_ids)),
           "by_month": {int(m): {"pairs": int((data.month == m).sum()),
                                 "filled": int(((data.month == m) & data.filled).sum())}
                        for m in sorted(set(data.month.tolist()))},
           "decision_inputs": len(data.dec.names), "variant": d.variant}
    _save_doc(_f(d.env, "prep.json"), out)
    return out


def chunk_grid(d: Data, k: int, i: int) -> dict[str, Any]:
    path = _f(d.env, "grid", f"k{k}_p{i}.json")
    if _read(path, d.digest):
        return json.loads(path.read_text(encoding="utf-8"))
    t0 = time.monotonic()
    T, mask, des = d.train_set(k)
    point = lgbm.grid_points(d.env.settings)[i]
    blocks = pl_.cv_blocks(d.data.session_pos, mask, int(d.env.settings["lgbm_grid"]["cv_folds"]))
    res = T.cv(point, blocks, d.threads, d.stop)
    doc = {"digest": d.digest, "k": k, "point": point, **res, "rows": int(mask.sum()), "columns": len(des.names),
           "sec": round(time.monotonic() - t0, 1)}
    _save_doc(path, doc)
    d.env.echo(f"grid k{k} {point}: cv loss {res['loss']:.5f}, rounds {res['rounds']} ({doc['sec']} s)")
    return doc


def grid_choice(d: Data, k: int) -> tuple[dict[str, int], int, list[dict[str, Any]]]:
    grid = []
    for i, point in enumerate(lgbm.grid_points(d.env.settings)):
        g = _need(_f(d.env, "grid", f"k{k}_p{i}.json"), d.digest, f"grid point {i} of scorer k{k}")
        grid.append({**point, "loss": g["loss"], "rounds": g["rounds"]})
    point, rounds = pl_.choose_point(grid)
    return point, rounds, grid


def chunk_half(d: Data, k: int, h) -> dict[str, Any]:
    path = _f(d.env, "half", f"k{k}_{_h(h)}.json")
    if _read(path, d.digest):
        return json.loads(path.read_text(encoding="utf-8"))
    t0 = time.monotonic()
    point, rounds, _grid = grid_choice(d, k)
    T, mask, _des = d.train_set(k)
    data = d.data
    rows = np.flatnonzero(mask)
    m_tr = mask & (data.month <= k - 2) & (data.session_pos < d.first_pos[k - 1] - lgbm.EMBARGO_SESSIONS)
    m_va = mask & (data.month == k - 1)
    w_fit = d.weights(m_tr, k - 2, h)[rows]
    w_val = pdm.pair_weights(data.event, data.group, m_va)[rows]
    pos_fit = np.flatnonzero(m_tr[rows])
    pos_val = np.flatnonzero(m_va[rows])
    booster = T.fit(point, rounds, d.threads, rows=pos_fit, weights=w_fit, stop=d.stop)
    X_va = pdm.matrix(data, d.design(k), m_va)
    P = booster.predict(X_va)
    loss = pl_.multi_logloss(P, T.y[pos_val], w_val[pos_val])
    doc = {"digest": d.digest, "k": k, "halflife": h, "loss": loss, "fit_rows": int(len(pos_fit)),
           "val_rows": int(len(pos_val)), "val_month": k - 1, "sec": round(time.monotonic() - t0, 1)}
    _save_doc(path, doc)
    d.env.echo(f"half-life k{k} {_h(h)}: month {k - 1} log loss {loss:.5f} ({doc['sec']} s)")
    return doc


def half_choice(d: Data, k: int) -> tuple[Any, list[dict[str, Any]]]:
    scores = [_need(_f(d.env, "half", f"k{k}_{_h(h)}.json"), d.digest, f"half-life {_h(h)} of scorer k{k}")
              for h in d.env.settings["recency_halflife_months"]["grid"]]
    return pl_.choose_halflife(scores, d.env.settings["recency_halflife_months"]["start"]), scores


def _regression(d: Data, k: int, des: pdm.Design, mask: np.ndarray, y: np.ndarray, point, h) -> tuple[Any, dict]:
    """A regression at the scorer's point and half-life, its rounds by 3-block CV (`E[R | timeout]`, time to target)."""
    if int(mask.sum()) < 2:
        return None, {"rows": int(mask.sum()), "rounds": 0}
    w = d.weights(mask, k - 1, h)
    X = pdm.matrix(d.data, des, mask)
    cat_idx = [i for i, c in enumerate(des.names) if c in des.cat_names]
    T = pl_.Train(X, y[mask], w[mask], des.names, cat_idx, d.env.settings, pl_.REGRESSION)
    del X
    blocks = pl_.cv_blocks(d.data.session_pos, mask, int(d.env.settings["lgbm_grid"]["cv_folds"]))
    res = T.cv(point, blocks, d.threads, d.stop)
    rounds = max(1, int(round(float(np.mean(res["rounds"])))))
    return T.fit(point, rounds, d.threads, stop=d.stop), {"rows": int(mask.sum()), "rounds": rounds, "cv": res["loss"]}


def _fit_outcomes(d: Data, k: int, rule: str, kind: str, name: str) -> dict[str, Any]:
    """One outcome scorer + its regressions + predictions (`kind` lgbm: the scorer's own columns; gen: the generic
    arm), at scorer k's point and half-life; the rounds by the grid (no-breakeven lgbm) or by 3-block CV."""
    t0 = time.monotonic()
    point, rounds, grid = grid_choice(d, k)
    h, halves = half_choice(d, k)
    T, mask, des = d.train_set(k, rule, kind)
    w = d.weights(mask, k - 1, h)[np.flatnonzero(mask)]
    if not (rule == "none" and kind == "lgbm"):
        blocks = pl_.cv_blocks(d.data.session_pos, mask, int(d.env.settings["lgbm_grid"]["cv_folds"]))
        rounds = max(1, int(round(float(np.mean(T.cv(point, blocks, d.threads, d.stop, weights=w)["rounds"])))))
    booster = T.fit(point, rounds, d.threads, weights=w, stop=d.stop)
    data = d.data
    tmask = mask & (data.out[rule] == 2)
    b_to, i_to = _regression(d, k, des, tmask, data.r[rule], point, h)
    b_tt, i_tt = (None, {})
    if rule == "none":
        gmask = mask & (data.out[rule] == 0) & np.isfinite(data.log_ttt)
        b_tt, i_tt = _regression(d, k, des, gmask, data.log_ttt, point, h)
    pmask, months = d.predict_mask(k)
    X = pdm.matrix(data, des, pmask)
    P = booster.predict(X)
    cols = {f"p{c}": P[:, c] for c in range(P.shape[1])}
    cols["e_timeout"] = b_to.predict(X) if b_to is not None else np.zeros(len(X))
    if b_tt is not None:
        cols["log_ttt"] = b_tt.predict(X)
    del X
    _write_preds(_f(d.env, "preds", f"{name}.parquet"), d, pmask, cols)
    fd = _f(d.env, "fits")
    fd.mkdir(parents=True, exist_ok=True)
    atomic_write_text(fd / f"{name}.txt", booster.model_to_string())
    gain = booster.feature_importance("gain")
    doc = {"digest": d.digest, "name": name, "k": k, "rule": rule, "kind": kind, "train_months": list(range(1, k)),
           "point": point, "rounds": rounds, "halflife": h, "grid": grid, "halves": halves,
           "design": des.to_doc(), "rows": int(mask.sum()), "classes": int(P.shape[1]),
           "e_timeout": i_to, "ttt": i_tt, "predicted_months": months,
           "importance": sorted(({"feature": n, "gain": float(g)} for n, g in zip(des.names, gain)),
                                key=lambda r: -r["gain"]),
           "sec": round(time.monotonic() - t0, 1)}
    _save_doc(fd / f"{name}.json", doc)
    d.env.echo(f"{name}: {doc['rows']} rows, point {point}, {rounds} rounds, half-life {_h(h)} ({doc['sec']} s)")
    return doc


def chunk_final(d: Data, k: int) -> dict[str, Any]:
    name = f"lgbm_none_k{k}"
    doc = _read(_f(d.env, "fits", f"{name}.json"), d.digest)
    return doc or _fit_outcomes(d, k, "none", "lgbm", name)


def chunk_gen(d: Data, k: int) -> dict[str, Any]:
    name = f"gen_none_k{k}"
    doc = _read(_f(d.env, "fits", f"{name}.json"), d.digest)
    return doc or _fit_outcomes(d, k, "none", "gen", name)


def chunk_base(d: Data, k: int) -> dict[str, Any]:
    name = f"base_none_k{k}"
    path = _f(d.env, "fits", f"{name}.json")
    doc = _read(path, d.digest)
    if doc:
        return doc
    t0 = time.monotonic()
    h, _ = half_choice(d, k)
    data = d.data
    mask = d.train_mask(k)
    des = d.design(k)
    w = d.weights(mask, k - 1, h)
    c, it = float(d.ps["pair_baseline"]["l2_c"]), int(d.ps["pair_baseline"]["max_iter"])
    lgbm.check_stop(d.stop)
    m = pb.fit(data, des, mask, data.out["none"][mask], w[mask], pb.MULTICLASS, N3, c, it)
    tmask = mask & (data.out["none"] == 2)
    lgbm.check_stop(d.stop)
    mt = pb.fit(data, des, tmask, data.r["none"][tmask], w[tmask], pb.REGRESSION, 1, c, it) if tmask.sum() > 1 else None
    pmask, months = d.predict_mask(k)
    P = m.predict(data, des, pmask)
    cols = {f"p{j}": P[:, j] for j in range(N3)}
    cols["e_timeout"] = mt.predict(data, des, pmask) if mt is not None else np.zeros(int(pmask.sum()))
    _write_preds(_f(d.env, "preds", f"{name}.parquet"), d, pmask, cols)
    doc = {"digest": d.digest, "name": name, "k": k, "halflife": h, "design": des.to_doc(), "rows": int(mask.sum()),
           "model": m.to_doc(), "e_timeout": mt.to_doc() if mt is not None else None, "predicted_months": months,
           "sec": round(time.monotonic() - t0, 1)}
    _save_doc(path, doc)
    d.env.echo(f"{name}: {doc['rows']} rows, {m.info['iterations']} iterations "
               f"({'converged' if m.info['converged'] else 'not converged'}) ({doc['sec']} s)")
    return doc


# --- per-fold choices ---------------------------------------------------------------------------------------------

def tuning_months(m: int) -> list[int]:
    return list(range(TUNING_FIRST, m))


def oof(d: Data, model: str, rule: str, months: list[int]) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(pair indices, probabilities, E[R|timeout]) of `months`, each month j from the scorer k = j (out of fold)."""
    idx, P, E = [], [], []
    for j in months:
        df = read_preds(_f(d.env, "preds", f"{model}_{rule}_k{j}.parquet"), d)
        df = df.filter(df["month"] == j)
        n = sum(1 for c in df.columns if c.startswith("p") and c[1:].isdigit())
        idx.append(df["idx"].to_numpy())
        P.append(_probs(df, n))
        E.append(df["e_timeout"].to_numpy())
    return np.concatenate(idx), np.vstack(P), np.concatenate(E)


def _cands(d: Data, idx: np.ndarray, P: np.ndarray, E: np.ndarray, styles, rule_for_ev: str | None = None
           ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(the chosen pair indices, their EVs, their P(target)) of the decision points of `idx` whose style is in
    `styles` (raw scores, default costs)."""
    data = d.data
    rbe = sel.r_be(data.risk_per_micro[idx], d.env.settings) if P.shape[1] > N3 else None
    evs = sel.ev(P, data.net_rr[idx], E, rbe)
    elig = sel.eligible_pairs(data.net_rr[idx], data.is_baseline[idx], data.style[idx], styles)
    full_ev = np.full(data.n, -np.inf)
    full_ev[idx] = evs
    pt = np.zeros(data.n)
    pt[idx] = P[:, 0]
    el = np.zeros(data.n, bool)
    el[idx] = elig
    c = sel.candidates(data.pdec, full_ev, el)
    return c, full_ev[c], pt[c]


def _sim_rows(d: Data, c: np.ndarray, evs: np.ndarray, rule: str) -> list[dict[str, Any]]:
    data = d.data
    out = []
    for j, e in zip(c.tolist(), evs.tolist()):
        i = data.pdec[j]
        code = int(data.out[rule][j])
        out.append({"day": data.dec.day[i].isoformat(), "decision_ts": int(data.dec.t[i]), "style": data.dec_style[i],
                    "firing_n": int(data.dec_firing[i]), "decision_id": data.dec.event_ids[i],
                    "event_id": data.dec_event[i], "touch_group_id": data.dec.group[i],
                    "fill_status": data.fill_status[j], "removal_t": int(data.removal_t[j]),
                    "t_exit": int(data.t_exit[rule][j]), "r": float(data.r[rule][j]) if code >= 0 else 0.0,
                    "out": pdm.OUTCOMES[code] if code >= 0 else None, "ev": float(e)})
    return out


def chunk_select(d: Data, m: int) -> dict[str, Any]:
    path = _f(d.env, "choices", f"f{m}.json")
    doc = _read(path, d.digest)
    if doc:
        return doc
    s = d.env.settings
    months = tuning_months(m)
    idx, P, E = oof(d, "lgbm", "none", months)
    days = [x for j in months for x in d.month_days[j]]
    start = s["tuning_start"]
    tie = float(s["style_tie_ev_r"])
    built = set(s["enabled_entry_styles"])
    sets = [list(x) for x in s["style_set_grid"] if set(x) <= built]

    def run(styles, rule):
        c, evs, pt = _cands(d, idx, P, E, styles)
        ok = (evs >= float(start["min_ev_r"]) - sel.EPS) & (pt >= float(start["min_target_prob"]) - sel.EPS)
        trades = sel.simulate(_sim_rows(d, c[ok], evs[ok], rule), tie)
        return sel.evaluate(trades, days, len(months), s)

    style_table = [{"styles": x, **run(x, "none")} for x in sets]
    si_, s_flag = sel.choose(style_table)
    styles = sets[si_]
    be_table = [{"rule": r, **run(styles, r)} for r in d.rules]
    bi, b_flag = sel.choose(be_table)
    doc = {"digest": d.digest, "fold": m, "tuning_months": months, "styles": styles, "rule": d.rules[bi],
           "style_flag": s_flag, "rule_flag": b_flag, "style_table": style_table, "be_table": be_table,
           "start": start}
    _save_doc(path, doc)
    d.env.echo(f"fold {m}: styles {styles}{' (flagged)' if s_flag else ''}, breakeven {d.rules[bi]}"
               f"{' (flagged)' if b_flag else ''}")
    return doc


def be_needed(d: Data, rule: str, k: int, folds) -> bool:
    for m in folds:
        ch = _need(_f(d.env, "choices", f"f{m}.json"), d.digest, f"fold {m}'s choices")
        if ch["rule"] == rule and k <= m - 1:
            return True
    return False


def chunk_be(d: Data, rule: str, k: int, folds) -> dict[str, Any] | None:
    if not be_needed(d, rule, k, folds):
        d.env.echo(f"be:{rule}:k{k}: no planned fold chose {rule} with scorer k{k}: nothing to fit")
        return None
    name = f"lgbm_{rule}_k{k}"
    doc = _read(_f(d.env, "fits", f"{name}.json"), d.digest)
    return doc or _fit_outcomes(d, k, rule, "lgbm", name)


def chunk_calib(d: Data, m: int) -> dict[str, Any]:
    path = _f(d.env, "calib", f"f{m}.json")
    doc = _read(path, d.digest)
    if doc:
        return doc
    ch = _need(_f(d.env, "choices", f"f{m}.json"), d.digest, f"fold {m}'s choices")
    rule, styles = ch["rule"], ch["styles"]
    months = tuning_months(m)
    thr = float(d.ps["pair_scorer"]["calib_isotonic_min_weight"])
    data = d.data
    models = [("lgbm", rule)] + ([("lgbm", "none")] if rule != "none" else []) + [("base", "none"), ("gen", "none")]
    out = {"digest": d.digest, "fold": m, "rule": rule, "styles": styles, "models": {}}
    for model, r in models:
        idx, P, E = oof(d, model, r, months)
        c, _evs, _pt = _cands(d, idx, P, E, styles)
        c = c[data.filled[c]]
        pos = {int(j): i for i, j in enumerate(idx.tolist())}
        rows = np.array([pos[int(j)] for j in c.tolist()], dtype=np.int64)
        cm = np.zeros(data.n, bool)
        cm[c] = True
        w = pdm.candidate_weights(data.event, data.group, data.pdec, cm)[c]
        y = data.out[r][c].astype(int)
        calib = cal.fit(P[rows], y, w, thr)
        # test month m: the scorer k = m-1; the tuning months (in sample) for part 3's threshold sweep
        test = read_preds(_f(d.env, "preds", f"{model}_{r}_k{m - 1}.parquet"), d)
        test = test.filter(test["month"] == m)
        n = P.shape[1]
        cal_test = calib.apply(_probs(test, n))
        cal_tune = calib.apply(P)
        cols = {f"c{j}": np.concatenate([cal_tune[:, j], cal_test[:, j]]) for j in range(n)}
        cols["e_timeout"] = np.concatenate([E, test["e_timeout"].to_numpy()])
        allidx = np.concatenate([idx, test["idx"].to_numpy()])
        mask = np.zeros(data.n, bool)
        mask[allidx] = True
        order = np.argsort(allidx)          # _write_preds writes in pair order
        _write_preds(_f(d.env, "calib", f"f{m}_{model}_{r}.parquet"), d, mask,
                     {k_: v[order] for k_, v in cols.items()})
        out["models"][f"{model}_{r}"] = {"calibrator": calib.to_doc(), "candidates": int(len(c)),
                                         "weight_sum": float(np.sum(w))}
    _save_doc(path, out)
    d.env.echo(f"fold {m}: calibrated ({', '.join(f'{k}: {v['calibrator']['method']}' for k, v in out['models'].items())})")
    return out


# --- the report --------------------------------------------------------------------------------------------------------

def _month_ll(d: Data, model: str, months: list[int]) -> dict[str, Any] | None:
    """Per day (num, den) of the weighted multiclass log loss of `model`'s no-breakeven out-of-fold predictions on the
    filled pairs of `months` (§5.4 weights within each month)."""
    data = d.data
    try:
        idx, P, _E = oof(d, model, "none", months)
    except (PairsRefused, FileNotFoundError):
        return None
    ok = data.out["none"][idx] >= 0
    idx, P = idx[ok], P[ok]
    w = np.zeros(data.n)
    for j in months:
        mm = np.zeros(data.n, bool)
        mm[idx[data.month[idx] == j]] = True
        w += pdm.pair_weights(data.event, data.group, mm)
    ww = w[idx]
    ll = pl_.row_multi_logloss(P, data.out["none"][idx])
    days = [x for j in months for x in d.month_days[j]]
    dpos = {x: i for i, x in enumerate(days)}
    di = np.array([dpos[data.dec.day[data.pdec[j]].isoformat()] for j in idx.tolist()])
    num = np.bincount(di, weights=ww * ll, minlength=len(days))
    den = np.bincount(di, weights=ww, minlength=len(days))
    return {"idx": idx, "P": P, "w": ww, "num": num, "den": den}


def _base_rate_ll(d: Data, months: list[int], ref: dict[str, Any]) -> dict[str, Any]:
    """The base rates: each month j's training class shares of scorer k = j (weighted as its training rows)."""
    data = d.data
    idx = ref["idx"]
    P = np.zeros((len(idx), N3))
    for j in months:
        mask = d.train_mask(j)
        h, _ = half_choice(d, j)
        w = d.weights(mask, j - 1, h)
        P[data.month[idx] == j] = pdm.class_shares(data.out["none"][mask], w[mask], N3)
    ll = pl_.row_multi_logloss(P, data.out["none"][idx])
    days = [x for j in months for x in d.month_days[j]]
    dpos = {x: i for i, x in enumerate(days)}
    di = np.array([dpos[data.dec.day[data.pdec[j]].isoformat()] for j in idx.tolist()])
    return {"num": np.bincount(di, weights=ref["w"] * ll, minlength=len(days)),
            "den": np.bincount(di, weights=ref["w"], minlength=len(days))}


def chunk_report(d: Data) -> Path:
    s = d.env.settings
    reps = int(s["tune_13"]["bootstrap_replicates"])
    data = d.data
    plan = d.plan
    folds = plan["folds"]
    ks = plan["scorers"]
    lines = ["# Step 15: the pair scorer", "",
             f"Build {plan['build_key']}, labels {plan['labels_key']}, part-1 digest {plan['part1_digest']} (variant "
             f"**{d.variant}**), this run's digest {d.digest}; folds {folds}. Rows: the frozen order types, tradeable, "
             "not the low-RR extension, undamaged events; only filled pairs train and calibrate (§6.6). Each touch group "
             "weighs one (§5.4). Months 7-9 are predicted and stored, never shown: anything trained or tuned on months "
             "7-8 shows only its automatic choices (§7 rule 2b).", ""]
    prep = _read(_f(d.env, "prep.json"), d.digest) or chunk_prep(d)
    lines += ["## Rows (development months)", "", "| month | pairs | filled |", "|---|---|---|"]
    for m, v in sorted(prep["by_month"].items(), key=lambda x: int(x[0])):
        if int(m) in DEV:
            lines.append(f"| {m} | {v['pairs']} | {v['filled']} |")
    lines += ["", "## Scorers (no breakeven: target / stop / timeout)", "",
              "| scorer | train months | rows | P(trend) | grid point | rounds | CV log loss | half-life (month k−1 log "
              "loss per value) | minutes |", "|---|---|---|---|---|---|---|---|---|"]
    fits = {}
    for k in ks:
        doc = _read(_f(d.env, "fits", f"lgbm_none_k{k}.json"), d.digest)
        if doc is None:
            lines.append(f"| k{k} | 1-{k - 1} | not run yet | | | | | | |")
            continue
        fits[k] = doc
        grid_min = min(g["loss"] for g in doc["grid"])
        shown = k - 1 <= max(DEV)             # the grid CV uses months 1…k−1; the half-life scores month k−1
        cv = f"{grid_min:.5f}" if shown else "not shown"
        half = (", ".join(f"{_h(x['halflife'])}: {x['loss']:.5f}" for x in doc["halves"]) if shown
                else "not shown (§7 rule 2b)")
        lines.append(f"| k{k} | 1-{k - 1} | {doc['rows']} | {'kept' if doc['design']['p_trend'] else 'dropped'} | "
                     f"{doc['point']['num_leaves']} / {doc['point']['min_data_in_leaf']} | {doc['rounds']} | {cv} | "
                     f"**{_h(doc['halflife'])}** ({half}) | {doc['sec'] / 60:.1f} |")
    # out-of-fold log loss on months 5-6
    dev_oof = [j for j in (5, 6) if j in ks]
    if dev_oof:
        lines += ["", f"## Out-of-fold log loss, months {', '.join(map(str, dev_oof))} (filled pairs, each month by its "
                      "own scorer)", ""]
        ref = _month_ll(d, "lgbm", dev_oof)
        if ref is not None:
            arms = {"LightGBM": ref, "logistic baseline": _month_ll(d, "base", dev_oof),
                    "generic features only": _month_ll(d, "gen", dev_oof),
                    "base rates": _base_rate_ll(d, dev_oof, ref)}
            lines += [f"Intervals: {reps} day-block replicates (whole sessions, 95%).", "",
                      "| model | log loss | − LightGBM | 95% interval |", "|---|---|---|---|"]
            base_ll = float(ref["num"].sum() / ref["den"].sum())
            for name, a in arms.items():
                if a is None:
                    lines.append(f"| {name} | not run yet | | |")
                    continue
                ll = float(a["num"].sum() / a["den"].sum())
                if name == "LightGBM":
                    lines.append(f"| {name} | {ll:.5f} | | |")
                    continue
                pt, lo, hi = st_ratio(a, ref, reps)
                lines.append(f"| {name} | {ll:.5f} | {pt:+.5f} | [{lo:+.5f}, {hi:+.5f}] |")
            lines += ["", f"Positive = worse than LightGBM (LightGBM {base_ll:.5f}). The total-R comparison of the "
                          "baseline and the generic arm comes with part 3's threshold sweep, at the LightGBM fold's "
                          "style set and breakeven rule (owner 2026-12-06).", "",
                      "### Reliability, raw LightGBM (equal-weight bins)", "",
                      "| outcome | ECE | bins: mean P → rate (weight) |", "|---|---|---|"]
            y = data.out["none"][ref["idx"]]
            for c, nm in enumerate(pdm.OUTCOMES[:N3]):
                bins, ece = cal.reliability(ref["P"][:, c], (y == c).astype(float), ref["w"], RELIABILITY_BINS)
                lines.append(f"| {nm} | {ece:.4f} | " + "; ".join(f"{b['mean_p']:.3f} → {b['rate']:.3f} "
                                                                f"({b['weight']:.0f})" for b in bins) + " |")
    # per-fold choices
    lines += ["", "## Per-fold choices (style set, then breakeven; start thresholds on raw scores, the gate account)", ""]
    for m in folds:
        ch = _read(_f(d.env, "choices", f"f{m}.json"), d.digest)
        if ch is None:
            lines.append(f"- fold {m}: not run yet")
            continue
        flag = lambda f: " (flagged: no entry met the loss-run limit)" if f else ""   # noqa: E731
        lines.append(f"- fold {m} (tuning months {', '.join(map(str, ch['tuning_months']))}): styles "
                     f"**{{{', '.join(ch['styles'])}}}**{flag(ch['style_flag'])}, breakeven **{ch['rule']}**"
                     f"{flag(ch['rule_flag'])}")
        if max(ch["tuning_months"]) <= max(DEV):
            lines += ["", "  | setting | total R / month | SE | money score | 3-loss runs | meets | trades | R / trade |",
                      "  |---|---|---|---|---|---|---|---|"]
            for r in ch["style_table"]:
                lines.append(f"  | styles {{{', '.join(r['styles'])}}} | {r['point']:+.2f} | {r['se']:.2f} | "
                             f"{r['money']:+.2f} | {r['loss_run']:.3f} | {'yes' if r['meets_limit'] else 'no'} | "
                             f"{r['trades']} | {r['r_per_trade']:+.3f} |")
            for r in ch["be_table"]:
                lines.append(f"  | breakeven {r['rule']} | {r['point']:+.2f} | {r['se']:.2f} | {r['money']:+.2f} | "
                             f"{r['loss_run']:.3f} | {'yes' if r['meets_limit'] else 'no'} | {r['trades']} | "
                             f"{r['r_per_trade']:+.3f} |")
            lines.append("")
    lines += ["", "## Calibration (§7 rule 3: isotonic at a weight sum ≥ "
                  f"{d.ps['pair_scorer']['calib_isotonic_min_weight']}, else Platt; per outcome, renormalised)", ""]
    for m in folds:
        cdoc = _read(_f(d.env, "calib", f"f{m}.json"), d.digest)
        if cdoc is None:
            lines.append(f"- fold {m}: not run yet")
            continue
        dev_fold = max(tuning_months(m)) <= max(DEV)
        parts = []
        for name, v in cdoc["models"].items():
            c = v["calibrator"]
            parts.append(f"{name}: {c['method']}" + (f" ({v['candidates']} candidates, weight {v['weight_sum']:.0f})"
                                                     if dev_fold else ""))
        lines.append(f"- fold {m}: " + "; ".join(parts))
    # explanations: the fold-7 scorer (k = 6) on months 1-6
    if EXPLAIN_SCORER in fits:
        doc = fits[EXPLAIN_SCORER]
        top = int(d.models["structure_report"]["top_features"])
        lines += ["", f"## Importance: the fold-7 scorer (k{EXPLAIN_SCORER}, months 1-{EXPLAIN_SCORER - 1}) on months "
                      "1-6, P(target)", ""]
        import lightgbm as lgb

        booster = lgb.Booster(model_file=str(_f(d.env, "fits", f"lgbm_none_k{EXPLAIN_SCORER}.txt")))
        des = pdm.Design.of(doc["design"])
        dev = data.filled & np.isin(data.month, list(DEV))
        samp = st.sample_rows(dev)
        X = pdm.matrix(data, des, samp)
        contrib = booster.predict(X, pred_contrib=True)
        nf = len(des.names) + 1
        tc = contrib[:, TARGET_CLASS * nf:(TARGET_CLASS + 1) * nf - 1]
        mean_abs = np.abs(tc).mean(axis=0)
        share = mean_abs / mean_abs.sum() if mean_abs.sum() > 0 else mean_abs
        gain = {r["feature"]: r["gain"] for r in doc["importance"]}
        gsum = sum(gain.values()) or 1.0
        lines += [f"TreeSHAP on {int(samp.sum())} sampled filled pairs (≤ {st.SHAP_MAX_ROWS}, §11), the target class's "
                  "log-odds.", "", "| rank | input | mean \\|SHAP\\| share | gain share |", "|---|---|---|---|"]
        for r, i in enumerate(np.argsort(-mean_abs)[:top]):
            nm = des.names[i]
            lines.append(f"| {r + 1} | `{nm}` | {share[i]:.2%} | {gain.get(nm, 0) / gsum:.2%} |")
    out = report_dir(d.env)
    out.mkdir(parents=True, exist_ok=True)
    path = out / "pairs.md"
    atomic_write_text(path, "\n".join(lines) + "\n")
    atomic_write_json(out / "pairs.json", {"digest": d.digest, "folds": folds, "scorers": ks,
                                           "choices": {m: (_read(_f(d.env, "choices", f"f{m}.json"), d.digest) or {})
                                                       .get("rule") for m in folds}})
    return path


def st_ratio(a: dict[str, Any], b: dict[str, Any], reps: int) -> tuple[float, float, float]:
    from nqbot.tuning import stats

    return stats.ratio_diff_ci(a["num"], a["den"], b["num"], b["den"], reps)


# --- the job -----------------------------------------------------------------------------------------------------------

class PairsJob:
    """`nqbot run step15_pairs --until HH:MM` (plan: `nqbot step15 pairs-plan [--fold 7]`)."""

    name = JOB

    def __init__(self) -> None:
        from nqbot.jobs.lock import DATABENTO, SKYLIT

        self.locks = (SKYLIT, DATABENTO)    # no build or pull beside the fits (memory)
        self._data: Data | None = None

    def _env(self, ctx) -> Env:
        from nqbot.checks.step13b import _job_env

        return _job_env(ctx)

    def chunks(self, ctx) -> list[str]:
        return load_plan(self._env(ctx))["chunks"]

    def _d(self, env: Env, plan: dict, ctx) -> Data:
        # LightGBM's threads share this one process's memory: `max_workers` (all cores but 2 by default, §11), not the
        # runner's per-process cap (free RAM ÷ the measured chunk peak), which would leave a 12-GB chunk 2 threads
        if self._data is None or self._data.digest != plan["digest"]:
            self._data = Data(env, plan, threads(env.settings))
        self._data.stop = ctx.should_stop
        return self._data

    def run_chunk(self, chunk_id: str, ctx) -> dict | None:
        from nqbot.jobs.runner import StopChunk

        env = self._env(ctx)
        try:
            plan = load_plan(env)
            base, _, dg = chunk_id.partition("@")
            if dg != plan["digest"]:
                raise PairsRefused(f"chunk {chunk_id} is not of the plan's digest {plan['digest']}: re-plan")
            d = self._d(env, plan, ctx)
            kind, _, rest = base.partition(":")
            if kind == "prep":
                chunk_prep(d)
            elif kind == "grid":
                k, p = rest.split(":")
                chunk_grid(d, int(k[1:]), int(p[1:]))
            elif kind == "half":
                k, h = rest.split(":")
                chunk_half(d, int(k[1:]), _h_of(h))
            elif kind == "final":
                chunk_final(d, int(rest[1:]))
            elif kind == "base":
                chunk_base(d, int(rest[1:]))
            elif kind == "gen":
                chunk_gen(d, int(rest[1:]))
            elif kind == "select":
                chunk_select(d, int(rest[1:]))
            elif kind == "be":
                rule, rest2 = rest.split(":", 1)
                k, _tag = rest2.split("/")
                chunk_be(d, rule, int(k[1:]), plan["folds"])
            elif kind == "calib":
                chunk_calib(d, int(rest[1:]))
            elif kind == "report":
                env.echo(f"{JOB}: {chunk_report(d)}")
            else:
                raise PairsRefused(f"unknown chunk {chunk_id}")
            return None
        except lgbm.Interrupted as e:          # a stop between fits: the chunk is not done, it runs again
            raise StopChunk(f"{chunk_id}: {e}") from None
        except (PairsRefused, pdm.PairDataRefused, inp_mod.InputRefused, dtm.DayTypeRefused) as e:
            ctx.log.error("%s: %s: %s", JOB, chunk_id, e)
            raise StopChunk(f"{chunk_id}: {e}", status="failures") from None


def threads(settings: dict[str, Any]) -> int:
    from nqbot.jobs.runner import effective_max_workers

    return effective_max_workers(settings.get("max_workers"), None)


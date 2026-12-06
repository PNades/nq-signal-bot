"""Step 15, part 1 (owner 2026-12-05, SPEC §12 step 15, §13 Q-dryrun15): the lower models on build 721ee9eaa8b2 /
labels 8df1c0ade0a6, months 1-9 only (`models/inputs.py` refuses months 10-12 and the top-up months).

Job `step15_lower` (`nqbot step15 lower-plan`, then `nqbot run step15_lower --until HH:MM`, or through the queue). Its
chunks, in order:
- `dt`: the day-type model (F11.6) report: out-of-fold log loss and reliability by snapshot time against the base
  rate (months 1-6), and each structure fit's keep / drop of P(trend) on its own training months (Q-dryrun15 (9));
- `fit:cf4`, `fit:x5`, `fit:x6`: the structure fits the flip test needs (variant `full`);
- `flip`: the pre-declared flip test (`models/fliptest.py`); a failure makes every later fit the `noretest` variant;
- `main:<fit>` for `cf1`…`cf4`, `x5`…`x9` (§7 rule 2: cross-fitted months 1-4, expanding 5-9), reusing a cached fit
  of the same variant;
- `report`: the structure report (months 1-6 only: held-out log loss, importance and SHAP of the fold-7 model, the
  day-constant list with importance) and the stored out-of-fold P(held) of months 1-9 for the pair scorer.
`lower-plan --only fit:x7` plans one fit alone (the timing run; the fit is cached and reused by `main:x7`).
Every chunk id ends in `@<digest>`, the settings digest (model settings + the model code, `structure.settings_digest`):
a re-plan after any change gives new ids, so the runner redoes every chunk, and the flip-test result is read only under
its own digest (review findings 1, 2, owner 2026-12-05).
Fits, predictions and the flip result: `<data_dir>/jobs/step15_lower/`; reports: `<reports_dir>/step15/`.
Months 7-9 are predicted and stored, never reported here (§7 rule 2b: only gate metrics, at step 16).
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np

from nqbot.checks.step8b import Env
from nqbot.calendar import ET
from nqbot.models import daytype_model as dtm
from nqbot.models import fliptest as ft
from nqbot.models import inputs as inp_mod
from nqbot.models import lgbm
from nqbot.models import model_settings
from nqbot.models import structure as st
from nqbot.storage import atomic_write_json, atomic_write_text

JOB = "step15_lower"
DEV = (1, 2, 3, 4, 5, 6)
FLIP_FITS = ("cf4", "x5", "x6")
MAIN_FITS = ("cf1", "cf2", "cf3", "cf4", "x5", "x6", "x7", "x8", "x9")
ALL_CHUNKS = ["dt", *(f"fit:{n}" for n in FLIP_FITS), "flip", *(f"main:{n}" for n in MAIN_FITS), "report"]


class Step15Refused(Exception):
    pass


def job_dir(env: Env) -> Path:
    return env.paths.data_dir / "jobs" / JOB


def fits_dir(env: Env) -> Path:
    return job_dir(env) / "fits"


def report_dir(env: Env) -> Path:
    return env.paths.reports_dir / "step15"


def plan_file(env: Env) -> Path:
    return job_dir(env) / "plan.json"


def flip_file(env: Env) -> Path:
    return job_dir(env) / "flip_test.json"


def dev_only(fit: str) -> bool:
    """A fit whose training months are all development months: its numbers may be reported (§7 rule 2b; x8 and x9
    train on months 7-8, so only their automatic choices are shown)."""
    return set(st.FITS[fit][0]) <= set(DEV)


def threads(settings: dict[str, Any]) -> int:
    """LightGBM threads: `max_workers` (settings / config/local.yaml), by default all cores but 2 (§11)."""
    from nqbot.jobs.runner import effective_max_workers

    return effective_max_workers(settings.get("max_workers"), None)


def chunk_id(base: str, digest: str) -> str:
    return f"{base}@{digest}"


def lower_plan(env: Env, only: list[str] | None = None, key: str = inp_mod.INPUT_BUILD,
               lkey: str = inp_mod.INPUT_LABELS) -> dict[str, Any]:
    """Check the inputs and write the plan (every chunk, or `only` these)."""
    inp = inp_mod.open_inputs(env.paths.data_dir, env.settings, key, lkey)
    digest = st.settings_digest(env.settings, env.features, model_settings.load())
    bases = list(ALL_CHUNKS)
    if only:
        allowed = set(ALL_CHUNKS) | {f"fit:{n}" for n in st.FITS}
        bad = [c for c in only if c not in allowed]
        if bad:
            raise Step15Refused(f"unknown chunks {bad}; known: {sorted(allowed)}")
        bases = list(only)
    plan = {"build_key": inp.key, "labels_key": inp.lkey, "chunks": [chunk_id(b, digest) for b in bases],
            "inputs": inp.describe(), "digest": digest, "written": datetime.now(ET).isoformat()}
    atomic_write_json(plan_file(env), plan)
    return plan


def load_plan(env: Env) -> dict[str, Any]:
    p = plan_file(env)
    if not p.exists():
        raise Step15Refused("no step-15 plan: `nqbot step15 lower-plan` first")
    plan = json.loads(p.read_text(encoding="utf-8"))
    digest = st.settings_digest(env.settings, env.features, model_settings.load())
    if plan["digest"] != digest:
        raise Step15Refused(f"the model settings or code changed since the plan ({plan['digest']} -> {digest}): "
                            "re-plan (`nqbot step15 lower-plan`)")
    return plan


class Data:
    """Everything a chunk reads, loaded once per run."""

    def __init__(self, env: Env, plan: dict[str, Any], threads: int):
        self.env = env
        self.threads = threads
        self.stop = None     # the running chunk's stop check (ctx.should_stop)
        self.inp = inp_mod.open_inputs(env.paths.data_dir, env.settings, plan["build_key"], plan["labels_key"])
        self.rows = st.load_rows(self.inp, inp_mod.STEP15_MONTHS, log=env.echo)
        self.dt = dtm.load(self.inp, inp_mod.STEP15_MONTHS, env.features)
        self.models = model_settings.load()
        self.rare = st.rare_rule(self.models)
        self.bank = dtm.Bank(self.dt, self.models)
        self.snap = st.snapshot_rows(self.rows, self.dt)
        self.digest = plan["digest"]

    def fit(self, name: str, variant: str) -> dict[str, Any]:
        doc = st.cached(fits_dir(self.env), name, variant, self.digest, self.inp.key, self.inp.lkey)
        if doc is not None:
            self.env.echo(f"{name} ({variant}): cached")
            return doc
        return st.run_fit(self.rows, self.snap, self.bank, name, variant, self.env.settings, self.threads,
                          fits_dir(self.env), self.digest, self.inp.key, self.inp.lkey, log=self.env.echo,
                          stop=self.stop, rare=self.rare)

    def booster(self, name: str, variant: str):
        import lightgbm as lgb

        return lgb.Booster(model_file=str(st.fit_paths(fits_dir(self.env), name, variant)[1]))


def variant_now(env: Env, digest: str) -> str:
    """The variant the flip test decided, read only from a result made under `digest` (review finding 1)."""
    p = flip_file(env)
    if not p.exists():
        raise Step15Refused("the flip test has not run: its result decides the variant (Q-dryrun15 (8))")
    doc = json.loads(p.read_text(encoding="utf-8"))
    if doc.get("digest") != digest:
        raise Step15Refused(f"the flip-test result is of digest {doc.get('digest')}, the plan's is {digest}: the "
                            "plan's `flip` chunk runs it again")
    return "full" if doc["passed"] else "noretest"


def retests_filtered(env: Env, digest: str) -> bool:
    """Steps 15-16: are the post-cross retests and cross features filtered out (a failed flip test)?"""
    return variant_now(env, digest) == "noretest"


# --- chunks ------------------------------------------------------------------------------------------------------------

def chunk_dt(d: Data) -> Path:
    rep = dtm.report(d.bank, DEV)
    keep = {n: d.bank.keep(train) for n, (train, _h) in st.FITS.items()}
    atomic_write_json(job_dir(d.env) / "daytype_keep.json", keep)     # the job's record (months 7-8 inside)
    out = report_dir(d.env)
    out.mkdir(parents=True, exist_ok=True)
    atomic_write_json(out / "daytype.json", {"report": rep, "keep": {n: k for n, k in keep.items() if dev_only(n)}})
    lines = ["# Step 15: the day-type model (F11.6)", "",
             f"Build {d.inp.key}, labels {d.inp.lkey}. Out-of-fold predictions on development months 1-6 (§7 rule 2: "
             "months 1-4 cross-fitted, 5-6 expanding; §7 rule 2b). A regularised (L2) logistic regression on the "
             f"`daytype_inputs` ({', '.join(d.dt.names)}), each session counted once; C searched inside each training "
             f"set over {d.bank.grid} by {d.bank.k}-fold day-blocked log loss (fallback {d.bank.fallback:g}). The base "
             "rate is each training set's own trend share, predicted the same way.", "",
             f"Sessions {rep['sessions']} (trend {rep['trend_sessions']}). Log loss: model **{rep['logloss']:.4f}**, "
             f"base rate {rep['base_logloss']:.4f}.", "", "## By snapshot time", "",
             "| time | sessions | log loss | base | ECE (5 equal-count bins) | bins: mean P → trend share (n) |",
             "|---|---|---|---|---|---|"]
    for r in rep["by_time"]:
        h, m = divmod(int(dtm.RTH_OPEN_MIN + r["minutes"]), 60)
        bins = "; ".join(f"{b['mean_p']:.2f} → {b['rate']:.2f} ({b['n']})" for b in r["bins"])
        lines.append(f"| {h:02d}:{m:02d} | {r['sessions']} | {r['logloss']:.4f} | {r['base_logloss']:.4f} | "
                     f"{r['ece']:.3f} | {bins} |")
    lines += ["", "## P(trend) as a structure-model input, per fit (Q-dryrun15 (9), (16): judged on each fit's "
              "training months only)", "",
              "Per-time gating: at each snapshot time the model is used only where it beat the base rate at that time "
              "out of fold on the fit's training months; elsewhere P(trend) is the training trend share. Kept = at "
              "least one open time (the gated log loss below the base rate's).", "",
              "| fit | training months | sessions | ungated log loss | gated | base | open times | P(trend) |",
              "|---|---|---|---|---|---|---|---|"]
    for n, k in keep.items():
        if dev_only(n):
            opened = ", ".join(f"{divmod(dtm.RTH_OPEN_MIN + t, 60)[0]:02d}:{divmod(dtm.RTH_OPEN_MIN + t, 60)[1]:02d}"
                               for t in k["open_times"]) or "none"
            nums = (f"{k['logloss']:.4f} | {k['gated_logloss']:.4f} | {k['base_logloss']:.4f} | "
                    f"{len(k['open_times'])} of {k['times']}: {opened}")
        else:
            nums = "not shown | | (§7 rule 2b) |"
        lines.append(f"| {n} | {', '.join(map(str, st.FITS[n][0]))} | {k['sessions']} | {nums} | "
                     f"{'kept' if k['keep'] else 'dropped'} |")
    lines += ["", "## C chosen per day-type training set (development months only)", "",
              "| training months | C | CV log loss per grid value |", "|---|---|---|"]
    for months, sr in sorted(d.bank.search.items(), key=lambda x: (len(x[0]), sorted(x[0]))):
        if set(months) <= set(DEV):
            cv = "fallback (search could not run)" if sr["cv"] is None else ", ".join(f"{x:.4f}" for x in sr["cv"])
            lines.append(f"| {', '.join(map(str, sorted(months)))} | {sr['c']:g} | {cv} |")
    lines += ["", "The by-time table above is the ungated model; the gates per fit are in the table before it "
              "(Q-dryrun15 (16) replaced (9)'s time-interaction step)."]
    path = out / "daytype.md"
    atomic_write_text(path, "\n".join(lines) + "\n")
    return path


def chunk_flip(d: Data) -> Path:
    docs, boosters = {}, {}
    for n in FLIP_FITS:
        doc = st.cached(fits_dir(d.env), n, "full", d.digest, d.inp.key, d.inp.lkey)
        if doc is None:
            raise Step15Refused(f"the flip test needs fit {n} (full) first")
        docs[n], boosters[n] = doc, d.booster(n, "full")
    res = ft.run(d.rows, docs, boosters, d.snap, d.bank, d.env.settings, d.threads, log=d.env.echo, stop=d.stop)
    res.update({"build_key": d.inp.key, "labels_key": d.inp.lkey, "digest": d.digest,
                "written": datetime.now(ET).isoformat()})
    atomic_write_json(flip_file(d.env), res)
    out = report_dir(d.env)
    out.mkdir(parents=True, exist_ok=True)
    lines = ["# Step 15: the flip test (pre-declared, §12 step 15, §13 Q-flipretest)", "",
             f"Build {d.inp.key}, labels {d.inp.lkey}. Post-cross retests of months 1-6 (before a 5-minute flip) and "
             "the events after a flip in the same cross episode; folds train 1-3 / test 4, 1-4 / 5, 1-5 / 6 (fits "
             "cf4, x5, x6). Log losses weighted so each touch group counts once.", "",
             f"**Result: {'PASS' if res['passed'] else 'FAIL'}.** Model − rule pooled log loss {res['diff']:+.5f}, 95% "
             f"by-day interval [{res['ci'][0]:+.5f}, {res['ci'][1]:+.5f}] ({res['replicates']} replicates, "
             f"{res['days']} sessions); after a flip: model {res['after_flip']['model']:.5f} vs rule "
             f"{res['after_flip']['rule']:.5f}.", "",
             "Pass = the interval entirely below 0 and the model no worse after a flip. On a failure the post-cross "
             "retest events and the cross features are filtered out at steps 15-16 (no rebuild) and the structure "
             "fits rerun without them (Q-dryrun15 (8)).", "", "| events | arm | log loss | AUC | Brier | n |",
             "|---|---|---|---|---|---|"]
    for k, v in res["table"].items():
        for arm in ("model", "rule"):
            x = v[arm]
            lines.append(f"| {k} | {arm} | {x['logloss']:.5f} | {x['auc']:.4f} | {x['brier']:.5f} | {x['n']} |")
    lines += ["", "## For the owner's understanding only (nothing is kept or dropped from it)", "",
              "Mean share of |SHAP| on these events (the full model's held log-odds):", ""]
    lines += [f"- {k}: {v:.1%}" for k, v in res["shap_share"].items()]
    lines += ["", "Each measure alone, each pair and all three (LightGBM on the population's training rows, the same "
              "grid search), against the rule and the full model:", "", "| inputs | log loss | AUC | Brier | n |",
              "|---|---|---|---|---|"]
    for r in res["measures"]:
        lines.append(f"| {r['inputs']} | {r['logloss']:.5f} | {r['auc']:.4f} | {r['brier']:.5f} | {r['n']} |")
    path = out / "fliptest.md"
    atomic_write_text(path, "\n".join(lines) + "\n")
    return path


def chunk_report(d: Data) -> Path:
    variant = variant_now(d.env, d.digest)
    top = int(model_settings.load()["structure_report"]["top_features"])
    rows = d.rows
    docs = {}
    for n in MAIN_FITS:
        doc = st.cached(fits_dir(d.env), n, variant, d.digest, d.inp.key, d.inp.lkey)
        if doc is None:
            raise Step15Refused(f"the report needs fit {n} ({variant}) first")
        docs[n] = doc
    oof = []
    for n, doc in docs.items():
        oof += [{"event_id": e, "p_held": p, "fit": n, "variant": variant, "month": doc["test_month"]}
                for e, p in doc["pred"].items()]
    atomic_write_text(job_dir(d.env) / "structure_oof.json", json.dumps(oof))   # months 1-9: for the pair scorer
    p_all = {r["event_id"]: r["p_held"] for r in oof}
    keep_rows = np.ones(len(rows.y), bool) if variant == "full" else ~rows.retest
    lines = ["# Step 15: the structure model", "",
             f"Build {d.inp.key}, labels {d.inp.lkey}, variant **{variant}** (flip test "
             f"{'passed' if variant == 'full' else 'failed: post-cross retests and cross features filtered out'}). "
             "Held = 1, broke / timeout = 0; tradeable, undamaged, labelled events; each touch group weighted as one. "
             "Months 7-9 are predicted and stored for the pair scorer, not reported (§7 rule 2b).", "",
             "| fit | train months | test month | train events | P(trend) | grid point | rounds | CV log loss | "
             "held-out log loss | base | minutes |", "|---|---|---|---|---|---|---|---|---|---|---|"]
    dev_num = dev_den = base_num = 0.0
    for n, doc in docs.items():
        h = doc["test_month"]
        if h in DEV:
            m = keep_rows & rows.ok & (rows.month == h)
            w = rows.weights(m)
            p = np.array([p_all[str(e)] for e in rows.event_ids[m]])
            tr = keep_rows & rows.ok & np.isin(rows.month, doc["train_months"])
            wt = rows.weights(tr)
            base = float(np.sum(wt[tr] * rows.y[tr]) / np.sum(wt[tr]))
            ll = lgbm.logloss(p, rows.y[m], w[m])
            bl = lgbm.logloss(np.full(int(m.sum()), base), rows.y[m], w[m])
            dev_num += ll * w[m].sum()
            base_num += bl * w[m].sum()
            dev_den += w[m].sum()
            shown = f"{ll:.4f} | {bl:.4f}"
        else:
            shown = "scored, not shown | (§7 rule 2b)"
        cv = f"{min(g['cv_logloss'] for g in doc['grid']):.4f}" if dev_only(n) else "not shown"
        lines.append(f"| {n} | {', '.join(map(str, doc['train_months']))} | {h} | {doc['train_rows']} | "
                     f"{'kept' if doc['daytype']['keep'] else 'dropped'} | {doc['point']['num_leaves']} / "
                     f"{doc['point']['min_data_in_leaf']} | {doc['rounds']} | {cv} | {shown} | "
                     f"{doc['sec'] / 60:.1f} |")
    lines += ["", f"Months 1-6 pooled out-of-fold log loss **{dev_num / dev_den:.4f}** vs the training hold rates "
              f"{base_num / dev_den:.4f}.", ""]
    # explanations: the fold-7 model on months 1-6 (§7 rule 2b)
    doc = docs[st.EXPLAIN_FIT]
    dev_rows = keep_rows & rows.ok & np.isin(rows.month, DEV)
    samp = st.sample_rows(dev_rows)
    contrib = st.contributions(d.booster(st.EXPLAIN_FIT, variant), st.design(rows, d.snap, d.bank, doc, samp))
    mean_abs = np.abs(contrib).mean(axis=0)
    shap_share = mean_abs / mean_abs.sum()
    gain = {r["feature"]: r["gain"] for r in doc["importance"]}
    gsum = sum(gain.values()) or 1.0
    order = np.argsort(-mean_abs)
    shap_rank = {doc["names"][i]: k + 1 for k, i in enumerate(order)}
    gain_rank = {r["feature"]: k + 1 for k, r in enumerate(doc["importance"])}
    lines += [f"## Importance: the fold-7 model ({st.EXPLAIN_FIT}, months 1-6) on months 1-6", "",
              f"TreeSHAP on {int(samp.sum())} sampled model events (≤ {st.SHAP_MAX_ROWS}, §11), held log-odds.", "",
              "| rank | input | mean \\|SHAP\\| share | gain share |", "|---|---|---|---|"]
    for k, i in enumerate(order[:top]):
        nm = doc["names"][i]
        lines.append(f"| {k + 1} | `{nm}` | {shap_share[i]:.2%} | {gain.get(nm, 0) / gsum:.2%} |")
    cols_in_fit = set(doc["names"])
    const = [c for c in st.day_constant(rows, keep_rows & np.isin(rows.month, DEV)) if c in cols_in_fit]
    lines += ["", "## Day-constant inputs (owner 2026-10-24, Q-dryrun15 (7); report only)", "",
              f"{len(const)} inputs keep one value all session in every session of months 1-6 (the day-identifier "
              "risk). Importance from the fold-7 model; the held-out gain of each one's ablation group comes at step "
              "19, when the ablation runs (§7 rule 5).", "",
              "| input | SHAP rank | SHAP share | gain rank | gain share | held-out gain |", "|---|---|---|---|---|---|"]
    for c in sorted(const, key=lambda c: shap_rank[c]):
        i = doc["names"].index(c)
        lines.append(f"| `{c}` | {shap_rank[c]} | {shap_share[i]:.2%} | {gain_rank[c]} | {gain.get(c, 0) / gsum:.2%} | "
                     "step 19 |")
    out = report_dir(d.env)
    out.mkdir(parents=True, exist_ok=True)
    atomic_write_json(out / "structure.json", {"variant": variant, "day_constant": const, "shap_share": {
        doc["names"][i]: float(shap_share[i]) for i in range(len(doc["names"]))}})
    path = out / "structure.md"
    atomic_write_text(path, "\n".join(lines) + "\n")
    return path


# --- the job -----------------------------------------------------------------------------------------------------------

class LowerJob:
    """`nqbot run step15_lower --until HH:MM` (plan: `nqbot step15 lower-plan`)."""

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
        if self._data is None or self._data.digest != plan["digest"]:
            self._data = Data(env, plan, ctx.max_workers)
        self._data.stop = ctx.should_stop
        return self._data

    def run_chunk(self, chunk_id: str, ctx) -> dict | None:
        from nqbot.jobs.runner import StopChunk

        env = self._env(ctx)
        try:
            plan = load_plan(env)
            base, _, digest = chunk_id.partition("@")
            if digest != plan["digest"]:
                raise Step15Refused(f"chunk {chunk_id} is not of the plan's digest {plan['digest']}: re-plan")
            d = self._d(env, plan, ctx)
            kind, _, name = base.partition(":")
            if kind == "dt":
                env.echo(f"{JOB}: {chunk_dt(d)}")
            elif kind == "fit":
                d.fit(name, "full")
            elif kind == "flip":
                env.echo(f"{JOB}: {chunk_flip(d)}")
            elif kind == "main":
                d.fit(name, variant_now(env, plan["digest"]))
            elif kind == "report":
                env.echo(f"{JOB}: {chunk_report(d)}")
            else:
                raise Step15Refused(f"unknown chunk {chunk_id}")
            return None
        except lgbm.Interrupted as e:          # a stop between grid steps: the chunk is not done, it runs again
            raise StopChunk(f"{chunk_id}: {e}") from None
        except (Step15Refused, inp_mod.InputRefused, dtm.DayTypeRefused) as e:
            ctx.log.error("%s: %s: %s", JOB, chunk_id, e)
            raise StopChunk(f"{chunk_id}: {e}", status="failures") from None

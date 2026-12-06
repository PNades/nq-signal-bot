"""Step 15: the day-identifier check (owner 2026-12-05, SPEC §13 Q-dryrun15 (16) item 2; read-only report, months 1-6
only; nothing in the main fits changes).

Inputs whose value is the same all session can act as a day identifier on ~125 sessions (15a: `ndxp_svx6m` 9th by
SHAP). The cross-fits `cf1`…`cf4` and `x5`, `x6` are fitted again in two arms, each exactly as the main fit (same
variant, grid search, purge, gated P(trend)) but without:
- `no_day_constant`: the inputs that keep one value all session in every session of months 1-6 (the structure
  report's day-constant list, `structure.day_constant`);
- `no_tempest_vol`: only the F2.21 daily vol context (`TEMPEST_VOL`: the Tempest fields of QQQ, SPY, NDXP, SPX and
  VIX, `vix_ref_chg`, `rv_nq`, `rv_iv_ratio`, `tempest_draft`).
The report gives each development month's out-of-fold log loss (touch groups weighted once) of the current fit and of
each arm, and the pooled difference with its 95% day-block interval (`tune_13.bootstrap_replicates`, Q-dryrun15 (10)).
Job `step15_dayid` (`nqbot step15 dayid-plan`, then `nqbot run step15_dayid`); it needs `step15_lower`'s main fits of
the same digest. Fits under `<data_dir>/jobs/step15_lower/fits/dayid/<arm>/`, report `<reports_dir>/step15/dayid.md`.
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any

import numpy as np

from nqbot.calendar import ET
from nqbot.checks import step15 as s15
from nqbot.checks.step8b import Env
from nqbot.models import daytype_model as dtm
from nqbot.models import inputs as inp_mod
from nqbot.models import lgbm
from nqbot.models import structure as st
from nqbot.storage import atomic_write_json, atomic_write_text
from nqbot.tuning import stats

JOB = "step15_dayid"
FITS = ("cf1", "cf2", "cf3", "cf4", "x5", "x6")      # their test months are 1-6 (§7 rule 2b: development only)
ARMS = ("no_day_constant", "no_tempest_vol")
TEMPEST_VOL = re.compile(r"^(qqq|spy|ndxp|spx|vix)_(svx1d|svx9|svx30|svx3m|svx6m|atm_iv_30|term_slope|rr25_30|"
                         r"bf25_30|skew_s30|tilt_21)$|^(vix_ref_chg|rv_nq|rv_iv_ratio|tempest_draft)$")   # F2.21


def plan_file(env: Env):
    return s15.job_dir(env) / "dayid_plan.json"


def arm_dir(env: Env, arm: str):
    return s15.fits_dir(env) / "dayid" / arm


def excluded(rows: st.Rows, arm: str, variant: str) -> frozenset:
    if arm == "no_tempest_vol":
        return frozenset(c for c in rows.names if TEMPEST_VOL.match(c))
    keep_rows = np.ones(len(rows.y), bool) if variant == "full" else ~rows.retest
    return frozenset(st.day_constant(rows, keep_rows & np.isin(rows.month, s15.DEV)))


def dayid_plan(env: Env) -> dict[str, Any]:
    lower = s15.load_plan(env)
    dg = lower["digest"]
    variant = s15.variant_now(env, dg)
    missing = [n for n in FITS if st.cached(s15.fits_dir(env), n, variant, dg, lower["build_key"],
                                            lower["labels_key"]) is None]
    if missing:
        raise s15.Step15Refused(f"step15_lower's main fits {missing} ({variant}, digest {dg}) are missing: run it first")
    chunks = [s15.chunk_id(f"{a}:{n}", dg) for a in ARMS for n in FITS] + [s15.chunk_id("report", dg)]
    plan = {"build_key": lower["build_key"], "labels_key": lower["labels_key"], "digest": dg, "variant": variant,
            "chunks": chunks, "written": datetime.now(ET).isoformat()}
    atomic_write_json(plan_file(env), plan)
    return plan


def load_plan(env: Env) -> dict[str, Any]:
    p = plan_file(env)
    if not p.exists():
        raise s15.Step15Refused("no day-identifier plan: `nqbot step15 dayid-plan` first")
    plan = json.loads(p.read_text(encoding="utf-8"))
    if plan["digest"] != s15.load_plan(env)["digest"]:
        raise s15.Step15Refused("step15_lower was re-planned since: re-plan the check (`nqbot step15 dayid-plan`)")
    return plan


def fit_arm(d: s15.Data, plan: dict[str, Any], arm: str, name: str) -> dict[str, Any]:
    out = arm_dir(d.env, arm)
    ex = excluded(d.rows, arm, plan["variant"])
    doc = st.cached(out, name, plan["variant"], d.digest, d.inp.key, d.inp.lkey)
    if doc is not None and doc.get("excluded") == sorted(ex):     # the same inputs left out, else fitted again
        return doc
    return st.run_fit(d.rows, d.snap, d.bank, name, plan["variant"], d.env.settings, d.threads, out, d.digest,
                      d.inp.key, d.inp.lkey, log=d.env.echo, stop=d.stop, exclude=ex, rare=d.rare)


def report(d: s15.Data, plan: dict[str, Any]):
    rows, variant = d.rows, plan["variant"]
    keep_rows = np.ones(len(rows.y), bool) if variant == "full" else ~rows.retest
    docs = {"current": {n: st.cached(s15.fits_dir(d.env), n, variant, d.digest, d.inp.key, d.inp.lkey) for n in FITS}}
    for a in ARMS:
        docs[a] = {n: st.cached(arm_dir(d.env, a), n, variant, d.digest, d.inp.key, d.inp.lkey) for n in FITS}
    absent = [f"{a}:{n}" for a, x in docs.items() for n, v in x.items() if v is None]
    if absent:
        raise s15.Step15Refused(f"the report needs fits {absent} first")
    test = keep_rows & rows.ok & np.isin(rows.month, s15.DEV)
    w = rows.weights(test)
    p = {a: np.full(len(rows.y), np.nan) for a in docs}
    for a, x in docs.items():
        for doc in x.values():
            m = test & (rows.month == doc["test_month"])
            p[a][m] = [doc["pred"][str(e)] for e in rows.event_ids[m]]
    ll = {a: lgbm.row_logloss(np.where(test, v, 0.5), rows.y) for a, v in p.items()}
    lines = ["# Step 15: the day-identifier check (Q-dryrun15 (16) item 2; report only, months 1-6)", "",
             f"Build {d.inp.key}, labels {d.inp.lkey}, variant {variant}. Each fit refitted exactly as the main fit "
             "but without the listed inputs; out-of-fold log loss, touch groups weighted once. Lower is better; a "
             "positive difference means the inputs helped held-out months.", ""]
    for a in ARMS:
        ex = docs[a][FITS[0]]["excluded"]
        lines.append(f"- `{a}`: {len(ex)} inputs removed: {', '.join(f'`{c}`' for c in ex)}")
    lines += ["", "| month | fit | events | current | no day-constant | no Tempest vol |", "|---|---|---|---|---|---|"]
    for n in FITS:
        h = docs["current"][n]["test_month"]
        m = test & (rows.month == h)
        cells = [f"{lgbm.logloss(p[a][m], rows.y[m], w[m]):.4f}" for a in ("current", *ARMS)]
        lines.append(f"| {h} | {n} | {int(m.sum())} | {' | '.join(cells)} |")
    days = np.unique(rows.session_pos[test])
    den = np.array([w[test & (rows.session_pos == s)].sum() for s in days])
    num = {a: np.array([np.sum((w * ll[a])[test & (rows.session_pos == s)]) for s in days]) for a in docs}
    reps = int(d.env.settings["tune_13"]["bootstrap_replicates"])
    lines += ["", f"Pooled months 1-6: current **{num['current'].sum() / den.sum():.4f}**.", ""]
    for a in ARMS:
        diff, lo, hi = stats.ratio_diff_ci(num[a], den, num["current"], den, reps)
        lines.append(f"- `{a}` {num[a].sum() / den.sum():.4f}; arm − current {diff:+.4f}, 95% day-block interval "
                     f"[{lo:+.4f}, {hi:+.4f}] ({reps} replicates, {len(days)} sessions)")
    lines += ["", "Nothing changes from this report; the owner decides (Q-dryrun15 (16))."]
    out = s15.report_dir(d.env)
    out.mkdir(parents=True, exist_ok=True)
    path = out / "dayid.md"
    atomic_write_text(path, "\n".join(lines) + "\n")
    return path


class DayIdJob:
    """`nqbot run step15_dayid --until HH:MM` (plan: `nqbot step15 dayid-plan`)."""

    name = JOB

    def __init__(self) -> None:
        from nqbot.jobs.lock import DATABENTO, SKYLIT

        self.locks = (SKYLIT, DATABENTO)
        self._data: s15.Data | None = None

    def _env(self, ctx) -> Env:
        from nqbot.checks.step13b import _job_env

        return _job_env(ctx)

    def chunks(self, ctx) -> list[str]:
        return load_plan(self._env(ctx))["chunks"]

    def run_chunk(self, chunk_id: str, ctx) -> dict | None:
        from nqbot.jobs.runner import StopChunk

        env = self._env(ctx)
        try:
            plan = load_plan(env)
            base, _, digest = chunk_id.partition("@")
            if digest != plan["digest"]:
                raise s15.Step15Refused(f"chunk {chunk_id} is not of the plan's digest {plan['digest']}: re-plan")
            lower = s15.load_plan(env)
            if self._data is None or self._data.digest != plan["digest"]:
                self._data = s15.Data(env, lower, ctx.max_workers)
            d = self._data
            d.stop = ctx.should_stop
            if base == "report":
                env.echo(f"{JOB}: {report(d, plan)}")
            else:
                arm, _, name = base.partition(":")
                if arm not in ARMS or name not in FITS:
                    raise s15.Step15Refused(f"unknown chunk {chunk_id}")
                fit_arm(d, plan, arm, name)
            return None
        except lgbm.Interrupted as e:
            raise StopChunk(f"{chunk_id}: {e}") from None
        except (s15.Step15Refused, inp_mod.InputRefused, dtm.DayTypeRefused) as e:
            ctx.log.error("%s: %s: %s", JOB, chunk_id, e)
            raise StopChunk(f"{chunk_id}: {e}", status="failures") from None

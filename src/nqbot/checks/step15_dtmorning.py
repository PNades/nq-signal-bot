"""Step 15: the morning-inputs comparison for the day-type model (owner 2026-12-05, SPEC §13 Q-dryrun15 (18); a
read-only report, months 1-6 only; the main fits keep the 8 `daytype_inputs`).

Four columns of the stored build that are known by 10:00-10:30, as direction-free inputs (the day-type label has no
direction):
- `open_outside_prev_va_em`: the open's unsigned distance outside the previous value area ÷ EM (0 inside; the
  direction-free form of `open_vs_prev_va`), known at 09:30;
- `ib_outside`: |`ib_side_vs_trade`| (F11.9), 1 = price beyond the IB band on either side, 0 inside; from the 10:00
  lock;
- `value_accept_abs_min`: |`value_accept_trade_min`| (F11.9), minutes of consecutive 1-minute closes outside today's
  developing value area on one side;
- `vwap0930_abs_z`: |`vwap0930_z_trade`| (F11.8), the distance from the 09:30 VWAP in band σ.
They are stored on the touch rows only (one per event), not on the day-type snapshot rows, so each snapshot takes the
value of its session's latest RTH touch (from 09:30) at or before the snapshot time that carries one (known ≤ the
snapshot: no lookahead); the report prints how old that touch is. Exact snapshot values need step 19's rebuild.

The day-type model is fitted with the current 8 inputs and with the 8 + these 4, each under the same C search and
per-time gating (Q-dryrun15 (16)), on months 1-6 only: out-of-fold log loss by snapshot time against the base rate,
each fit's open times and its keep / drop. Using 12 inputs in the main fits would need `daytype_max_features` raised
(8, §7.1): the owner decides after the report. Job `step15_dtmorning` (`nqbot step15 morning-plan`, then
`nqbot run step15_dtmorning`); report `<reports_dir>/step15/daytype_morning.md`.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, time
from pathlib import Path
from typing import Any

import numpy as np

from nqbot.calendar import ET
from nqbot.checks import step15 as s15
from nqbot.checks.step8b import Env
from nqbot.models import daytype_model as dtm
from nqbot.models import inputs as inp_mod
from nqbot.models import model_settings
from nqbot.models import structure as st
from nqbot.storage import atomic_write_json, atomic_write_text

JOB = "step15_dtmorning"
# new input -> (the touch-row column it is read from, take the absolute value)
EXTRA = {"open_outside_prev_va_em": ("open_outside_prev_va_em", False), "ib_outside": ("ib_side_vs_trade", True),
         "value_accept_abs_min": ("value_accept_trade_min", True), "vwap0930_abs_z": ("vwap0930_z_trade", True)}
FITS = tuple(n for n, (t, _h) in st.FITS.items() if set(t) <= set(s15.DEV))   # training months within 1-6
AGE_TIMES = (30, 45, 60, 90, 150, 240, 375)   # snapshot minutes after 09:30 shown in the age table


def plan_file(env: Env) -> Path:
    return s15.job_dir(env) / "dtmorning_plan.json"


def digest(env: Env) -> str:
    """The model settings and code digest plus this module (a change gives a new chunk id)."""
    h = hashlib.sha256(st.settings_digest(env.settings, env.features, model_settings.load()).encode())
    h.update(Path(__file__).read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()[:10]


def latest_values(snap_t: np.ndarray, touch_t: np.ndarray, values: np.ndarray, absolute: bool
                  ) -> tuple[np.ndarray, np.ndarray]:
    """(value, age in minutes) at each snapshot time from the latest touch at or before it with a value (NaN if
    none). `touch_t` and `values` of one session, any order."""
    ok = ~np.isnan(values)
    tt, vv = touch_t[ok], values[ok]
    order = np.argsort(tt, kind="stable")
    tt, vv = tt[order], vv[order]
    k = np.searchsorted(tt, snap_t, "right") - 1
    has = k >= 0
    val = np.full(len(snap_t), np.nan)
    age = np.full(len(snap_t), np.nan)
    val[has] = np.abs(vv[k[has]]) if absolute else vv[k[has]]
    age[has] = (snap_t[has] - tt[k[has]]) / 6e10
    return val, age


def morning_columns(inp, dt: dtm.DayTypeData) -> tuple[np.ndarray, np.ndarray]:
    """(snapshot rows × EXTRA values, the age in minutes of the touch each value came from)."""
    import polars as pl

    X = np.full((len(dt.row_t), len(EXTRA)), np.nan)
    A = np.full((len(dt.row_t), len(EXTRA)), np.nan)
    for i, d in enumerate(dt.sessions):
        t = inp.touches(d)
        open_ns = int(datetime.combine(d, time(9, 30), tzinfo=ET).timestamp() * 1e9)   # §1.2 RTH open
        t = t.filter(pl.col("ts") >= open_ns)
        rows = np.flatnonzero(dt.row_sess == i)
        ts = t["ts"].to_numpy().astype(np.int64)
        for j, (src, absolute) in enumerate(EXTRA.values()):
            if src not in t.columns:
                continue
            v = t[src].cast(pl.Float64).to_numpy()
            X[rows, j], A[rows, j] = latest_values(dt.row_t[rows], ts, v, absolute)
    return X, A


def extended(dt: dtm.DayTypeData, X: np.ndarray) -> dtm.DayTypeData:
    return dtm.DayTypeData(dt.sessions, dt.month, dt.y, dt.names + list(EXTRA), np.hstack([dt.X, X]), dt.row_sess,
                           dt.row_t, dt.row_min)


def morning_plan(env: Env, key: str = inp_mod.INPUT_BUILD, lkey: str = inp_mod.INPUT_LABELS) -> dict[str, Any]:
    inp_mod.open_inputs(env.paths.data_dir, env.settings, key, lkey, months=s15.DEV)
    dg = digest(env)
    plan = {"digest": dg, "chunks": [s15.chunk_id("report", dg)], "written": datetime.now(ET).isoformat()}
    atomic_write_json(plan_file(env), plan)
    return plan


def load_plan(env: Env) -> dict[str, Any]:
    p = plan_file(env)
    if not p.exists():
        raise s15.Step15Refused("no morning-inputs plan: `nqbot step15 morning-plan` first")
    plan = json.loads(p.read_text(encoding="utf-8"))
    if plan["digest"] != digest(env):
        raise s15.Step15Refused("the model settings or code changed since the plan: re-plan (`step15 morning-plan`)")
    return plan


def _hhmm(minutes: float) -> str:
    h, m = divmod(int(dtm.RTH_OPEN_MIN + minutes), 60)
    return f"{h:02d}:{m:02d}"


def report(env: Env, key: str = inp_mod.INPUT_BUILD, lkey: str = inp_mod.INPUT_LABELS) -> Path:
    inp = inp_mod.open_inputs(env.paths.data_dir, env.settings, key, lkey, months=s15.DEV)
    models = model_settings.load()
    dt = dtm.load(inp, s15.DEV, env.features)
    X, A = morning_columns(inp, dt)
    banks = {"current 8": dtm.Bank(dt, models), "8 + morning 4": dtm.Bank(extended(dt, X), models)}
    reps = {a: dtm.report(b, s15.DEV) for a, b in banks.items()}
    keeps = {a: {n: b.keep(st.FITS[n][0]) for n in FITS} for a, b in banks.items()}
    lines = ["# Step 15: morning inputs for the day-type model (Q-dryrun15 (18); report only, months 1-6)", "",
             f"Build {inp.key}, labels {inp.lkey}. The day-type model with the current 8 `daytype_inputs` and with "
             "4 more known by 10:00-10:30 (direction-free): " + ", ".join(f"`{n}` (from `{s}`{', absolute' if a else ''})"
                                                                         for n, (s, a) in EXTRA.items()) + ". "
             "Each snapshot reads them from its session's latest RTH touch at or before it (the build stores them on "
             "touch rows only). Both arms: the same C search and per-time gating (Q-dryrun15 (16)); out of fold as "
             "§7 rule 2 (months 1-4 cross-fitted, 5-6 expanding); sessions counted once. The main fits keep the 8 "
             "inputs; 12 would need `daytype_max_features` raised (§7.1).", "",
             "## Out-of-fold log loss (ungated), months 1-6", ""]
    for a, r in reps.items():
        lines.append(f"- {a}: **{r['logloss']:.4f}** (base rate {r['base_logloss']:.4f}, {r['sessions']} sessions)")
    lines += ["", "## By snapshot time (ungated; open = the gate on months 1-6, x7's training months)", "",
              "| time | sessions | base | current 8 | open | 8 + morning 4 | open |", "|---|---|---|---|---|---|---|"]
    g = {a: b.gate(s15.DEV) for a, b in banks.items()}
    by = {a: {int(x["minutes"]): x for x in r["by_time"]} for a, r in reps.items()}
    for t in sorted(by["current 8"]):
        c, m = by["current 8"][t], by["8 + morning 4"][t]
        lines.append(f"| {_hhmm(t)} | {c['sessions']} | {c['base_logloss']:.4f} | {c['logloss']:.4f} | "
                     f"{'yes' if g['current 8'].get(t) else 'no'} | {m['logloss']:.4f} | "
                     f"{'yes' if g['8 + morning 4'].get(t) else 'no'} |")
    lines += ["", "## Per structure fit (each fit's training months only)", "",
              "| fit | training months | arm | ungated | gated | base | open times | P(trend) | C |",
              "|---|---|---|---|---|---|---|---|---|"]
    for n in FITS:
        for a, b in banks.items():
            k = keeps[a][n]
            opened = ", ".join(_hhmm(t) for t in k["open_times"]) or "none"
            lines.append(f"| {n} | {', '.join(map(str, st.FITS[n][0]))} | {a} | {k['logloss']:.4f} | "
                         f"{k['gated_logloss']:.4f} | {k['base_logloss']:.4f} | {len(k['open_times'])} of "
                         f"{k['times']}: {opened} | {'kept' if k['keep'] else 'dropped'} | "
                         f"{b.c_of(st.FITS[n][0])['c']:g} |")
    lines += ["", "## Age of the touch each morning input came from (minutes)", "",
              "| time | " + " | ".join(f"`{n}` median / p90 / missing" for n in EXTRA) + " |",
              "|---|" + "---|" * len(EXTRA)]
    for t in AGE_TIMES:
        r = dt.row_min.astype(int) == t
        if not r.any():
            continue
        cells = []
        for j in range(len(EXTRA)):
            a = A[r, j]
            ok = ~np.isnan(a)
            cells.append(f"{np.median(a[ok]):.1f} / {np.percentile(a[ok], 90):.1f} / {int((~ok).sum())}" if ok.any()
                         else f"- / - / {int((~ok).sum())}")
        lines.append(f"| {_hhmm(t)} | " + " | ".join(cells) + " |")
    lines += ["", "Nothing changes from this report; the owner decides (Q-dryrun15 (18))."]
    out = s15.report_dir(env)
    out.mkdir(parents=True, exist_ok=True)
    path = out / "daytype_morning.md"
    atomic_write_text(path, "\n".join(lines) + "\n")
    return path


class MorningJob:
    """`nqbot run step15_dtmorning --until HH:MM` (plan: `nqbot step15 morning-plan`)."""

    name = JOB

    def __init__(self) -> None:
        from nqbot.jobs.lock import DATABENTO, SKYLIT

        self.locks = (SKYLIT, DATABENTO)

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
            if chunk_id != s15.chunk_id("report", plan["digest"]):
                raise s15.Step15Refused(f"chunk {chunk_id} is not the plan's: re-plan")
            env.echo(f"{JOB}: {report(env)}")
            return None
        except (s15.Step15Refused, inp_mod.InputRefused, dtm.DayTypeRefused) as e:
            ctx.log.error("%s: %s: %s", JOB, chunk_id, e)
            raise StopChunk(f"{chunk_id}: {e}", status="failures") from None

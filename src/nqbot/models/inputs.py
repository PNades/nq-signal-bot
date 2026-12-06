"""The step-15 loader (owner 2026-12-05, SPEC §13 Q-dryrun15 (1), (3), (4); §12 step 15): read-only access to build
721ee9eaa8b2 and its labels 8df1c0ade0a6, named by key.

- **By the folder's own plan files, as `step13 compare-builds` does** (not the current code): the build folder is
  found by its key (`v<n>_<key>`), its `build_plan.json` must name that key, and every labels plan in
  `labels/<labels key>/` (`label_plan.json` for months 1-6, `label_plan_months_7-9.json`) must name both keys. A code
  or configuration change after the labels does not stop step 15 reading them (the build key covers `config.py` and
  `checks/feature_build.py`, so the current code no longer gives 721ee9eaa8b2 once either changes).
- **Sealed guard (§7 rule 2b):** every reader refuses a date of ledger months 10-12, a top-up month or any date outside
  the window (`SealedMonthRefused`), before any file of that date is opened. The sessions come from the plan files'
  date lists, chosen by date alone. Build 721ee9eaa8b2 holds months 10-12 outcomes (event labels and each day's
  `day_type`), so the guard is the only thing between them and step 15.
- **Frozen order types only:** the pair, fill and path readers return only the frozen order type of each enabled
  entry style (`settings.yaml` `entry_order_type`: (c) `stop_limit`, (d) `marketable_limit`), and the labels plans must
  have been made with the frozen `entry_ttl_sec` ((c) 120, (d) 60). The other order types exist under this labels key
  but are never read (§6.6). The out-of-window / blackout pairs (months 7-9) are rows of the frozen order types with
  `tradeable` false: the pair readers return them, and the pair scorer filters on `tradeable` (review 2026-12-05).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from nqbot import months as months_mod

INPUT_BUILD = "721ee9eaa8b2"     # Q-dryrun15 (1): the step-15 build (13d's months 1-12 build after step 14c)
INPUT_LABELS = "8df1c0ade0a6"    # Q-dryrun15 (1): its labels, months 1-9 (one label set)
STEP15_MONTHS = tuple(months_mod.DEVELOPMENT) + tuple(months_mod.WALK_FORWARD)   # 1-9 (§7 rule 2b)
LABEL_PLAN_NAMES = ("label_plan.json", "label_plan_months_7-9.json")             # checks/step13b.py writes them


class InputRefused(Exception):
    pass


class SealedMonthRefused(InputRefused):
    """A date of the sealed months 10-12, a top-up month or outside the window (§7 rule 2b)."""


def guard(day: date, settings: dict[str, Any]) -> int:
    """The ledger month of `day` if step 15 may read it (months 1-9), else SealedMonthRefused."""
    n = months_mod.month_index(day, settings)
    if n is None or n not in STEP15_MONTHS:
        what = "outside the ledger window (a top-up month or earlier)" if n is None else f"ledger month {n} (sealed)"
        raise SealedMonthRefused(f"{day} is {what}: step 15 reads months 1-9 only (§7 rule 2b)")
    return n


def frozen_order_types(settings: dict[str, Any]) -> dict[str, str]:
    """{style: its frozen order type} for the enabled entry styles (settings.yaml `entry_order_type`)."""
    return {s: str(settings["entry_order_type"][s]) for s in settings["enabled_entry_styles"]}


def _read_json(path: Path) -> dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise InputRefused(f"{path}: unreadable ({e})") from None


def build_folder(data_dir: Path, key: str) -> Path:
    """The build's folder by its key, whatever its features_version (as `build_compare.build_folder`)."""
    root = data_dir / "processed" / "features"
    found = sorted(p for p in root.glob(f"v*_{key}") if p.is_dir()) if root.is_dir() else []
    if len(found) != 1:
        raise InputRefused(f"build {key}: {'no folder' if not found else f'{len(found)} folders'} under {root}")
    return found[0]


@dataclass(frozen=True)
class Inputs:
    key: str
    lkey: str
    folder: Path
    settings: dict[str, Any] = field(repr=False)
    sessions: tuple[date, ...]
    month_of: dict[date, int] = field(repr=False)
    order_types: dict[str, str]
    label_plans: dict[str, dict[str, Any]] = field(repr=False)

    # --- paths: every reader goes through here, so the guard runs before a file is named -------------------------
    def _day(self, day: date) -> date:
        guard(day, self.settings)
        if day not in self.month_of:
            raise InputRefused(f"{day} is not a labelled session of build {self.key} / labels {self.lkey}")
        return day

    def path(self, kind: str, day: date) -> Path:
        iso = self._day(day).isoformat()
        if kind in ("pairs", "fills", "paths"):
            return self.folder / kind / self.lkey / f"{iso}.parquet"
        return self.folder / kind / f"{iso}.parquet"

    def month(self, day: date) -> int:
        return self.month_of[self._day(day)]

    def days(self, months: tuple[int, ...] | range | list[int]) -> list[date]:
        want = set(months)
        bad = want - set(STEP15_MONTHS)
        if bad:
            raise SealedMonthRefused(f"months {sorted(bad)}: step 15 reads months 1-9 only (§7 rule 2b)")
        return [d for d in self.sessions if self.month_of[d] in want]

    # --- build files ----------------------------------------------------------------------------------------------
    def _read(self, kind: str, day: date, columns: list[str] | None):
        import polars as pl

        return pl.read_parquet(self.path(kind, day), columns=columns)

    def touches(self, day: date, columns: list[str] | None = None):
        return self._read("touches", day, columns)

    def events(self, day: date, columns: list[str] | None = None):
        return self._read("events", day, columns)

    def outcomes(self, day: date, columns: list[str] | None = None):
        return self._read("outcomes", day, columns)

    def daytype_rows(self, day: date, columns: list[str] | None = None):
        return self._read("daytype", day, columns)

    def decisions(self, day: date, columns: list[str] | None = None):
        return self._read("decisions", day, columns)

    def day_type(self, day: date) -> str | None:
        """The session's EOD day-type label (F11.6) from its day summary."""
        iso = self._day(day).isoformat()
        return (_read_json(self.folder / "days" / f"{iso}.json").get("pass2") or {}).get("day_type")

    # --- labels: the frozen order type of each style only (Q-dryrun15 (1)) ----------------------------------------
    def pairs(self, day: date, columns: list[str] | None = None):
        import polars as pl

        need = None if columns is None else sorted(set(columns) | {"style", "order_type"})
        p = self._read("pairs", day, need)
        keep = pl.lit(False)
        for style, ot in self.order_types.items():
            keep = keep | ((pl.col("style") == style) & (pl.col("order_type") == ot))
        p = p.filter(keep)
        return p if columns is None else p.select(columns)

    def fills(self, day: date, columns: list[str] | None = None):
        import polars as pl

        ids = self.pairs(day, ["fill_id"])["fill_id"].unique()
        need = None if columns is None else sorted(set(columns) | {"fill_id"})
        f = self._read("fills", day, need).filter(pl.col("fill_id").is_in(ids.to_list()))
        return f if columns is None else f.select(columns)

    def paths(self, day: date, columns: list[str] | None = None):
        import polars as pl

        ids = self.pairs(day, ["pair_id"])["pair_id"]
        need = None if columns is None else sorted(set(columns) | {"pair_id"})
        x = self._read("paths", day, need).filter(pl.col("pair_id").is_in(ids.to_list()))
        return x if columns is None else x.select(columns)

    def describe(self) -> dict[str, Any]:
        by: dict[int, int] = {}
        for d in self.sessions:
            by[self.month_of[d]] = by.get(self.month_of[d], 0) + 1
        return {"build_key": self.key, "labels_key": self.lkey, "folder": str(self.folder),
                "sessions": len(self.sessions), "sessions_by_month": by, "order_types": self.order_types,
                "label_plans": sorted(self.label_plans)}


def open_inputs(data_dir: Path, settings: dict[str, Any], key: str = INPUT_BUILD, lkey: str = INPUT_LABELS,
                months: tuple[int, ...] | range = STEP15_MONTHS) -> Inputs:
    """The checked inputs of months `months` (a subset of 1-9). Opens the plan files, and for each session of those
    months only, its day summary and labels summary (existence and the pass-2 / identity marks)."""
    months = tuple(months)
    if not months or set(months) - set(STEP15_MONTHS):
        raise SealedMonthRefused(f"months {list(months)}: step 15 reads months 1-9 only (§7 rule 2b)")
    folder = build_folder(data_dir, key)
    plan = _read_json(folder / "build_plan.json")
    if plan.get("key") != key:
        raise InputRefused(f"{folder / 'build_plan.json'} names build {plan.get('key')}, not {key}")
    if plan.get("overrides"):
        raise InputRefused(f"build {key} was planned with run-time overrides ({plan['overrides']}): a tuning build, "
                           "not the committed settings")
    missing_m = set(months) - set(plan.get("months") or [])
    if missing_m:
        raise InputRefused(f"build {key} covers ledger months {plan.get('months')}, not {sorted(missing_m)}")
    order_types = frozen_order_types(settings)
    ldir = folder / "labels" / lkey
    lplans: dict[str, dict[str, Any]] = {}
    labelled: set[date] = set()
    for name in LABEL_PLAN_NAMES:
        p = ldir / name
        if not p.exists():
            continue
        lp = _read_json(p)
        if lp.get("build_key") != key or lp.get("label_key") != lkey:
            raise InputRefused(f"{p} names build {lp.get('build_key')} / labels {lp.get('label_key')}, not {key} / "
                               f"{lkey}")
        if lp.get("overrides"):
            raise InputRefused(f"{p}: a labels plan with run-time overrides ({lp['overrides']}) is a tuning plan, not "
                               "the committed settings")
        params = lp.get("params") or {}
        for style, ot in order_types.items():
            if ot not in (params.get("entry_order_types") or {}).get(style, []):
                raise InputRefused(f"{p}: style ({style}) was labelled without its frozen order type {ot}")
            ttl_plan = (params.get("entry_ttl_sec") or {}).get(style)
            if ttl_plan is None or float(ttl_plan) != float(settings["entry_ttl_sec"][style]):
                raise InputRefused(f"{p}: style ({style}) labelled with entry_ttl_sec {ttl_plan}, the frozen value is "
                                   f"{settings['entry_ttl_sec'][style]}")
        for iso in lp.get("sessions") or []:
            d = date.fromisoformat(iso)
            n = months_mod.month_index(d, settings)
            if n is None or n not in STEP15_MONTHS:   # a plan listing a sealed date is refused, the date never opened
                raise SealedMonthRefused(f"{p} lists {iso} (ledger month {n}): step 15 reads months 1-9 only")
            if n in months:
                labelled.add(d)
        lplans[name] = lp
    if not lplans:
        raise InputRefused(f"labels {lkey} of build {key}: no labels plan in {ldir}")
    params = [json.dumps(x.get("params"), sort_keys=True) for x in lplans.values()]
    if len(set(params)) != 1:
        raise InputRefused(f"labels {lkey}: its plans disagree on the labeler's settings")
    month_of: dict[date, int] = {}
    for iso in plan.get("sessions") or []:
        d = date.fromisoformat(iso)
        n = months_mod.month_index(d, settings)     # by date alone: a later month's files are never opened
        if n in months:
            month_of[d] = n
    unlabelled = sorted(set(month_of) - labelled)
    if unlabelled:
        raise InputRefused(f"labels {lkey} lack {len(unlabelled)} planned sessions of months {list(months)} (first "
                           f"{unlabelled[0]})")
    for d in sorted(month_of):
        iso = d.isoformat()
        summ = _read_json(folder / "days" / f"{iso}.json")
        if not summ.get("pass2"):
            raise InputRefused(f"build {key}: {iso} has no pass 2")
        lsum = ldir / "days" / f"{iso}.json"
        if not lsum.exists() or lsum.with_name(lsum.stem + ".identity_failed.json").exists():
            raise InputRefused(f"labels {lkey}: {iso} is not labelled (or failed its identity check)")
    return Inputs(key, lkey, folder, settings, tuple(sorted(month_of)), month_of, order_types, lplans)

"""Jobs runnable through `nqbot run <job>`. Later steps register their pulls, rebuilds, folds and sweeps here."""

from __future__ import annotations

from typing import Callable

from nqbot.backup import SkylitBackupJob
from nqbot.checks.feature_build_job import FeatureBuildJob
from nqbot.checks.step8b_disloc import DislocationsJob
from nqbot.checks.step13 import CheckJob as Step13CheckJob
from nqbot.checks.step13a import ReactionsJob
from nqbot.checks.step13b import LabelsJob, SlippageJob
from nqbot.checks.step13_buildcheck import BuildCheckJob
from nqbot.checks.step13_rescore import RescoreJob
from nqbot.checks.step13c import TuneJob
from nqbot.checks.step15 import LowerJob as Step15LowerJob
from nqbot.checks.step15_dayid import DayIdJob as Step15DayIdJob
from nqbot.checks.step15_dtmorning import MorningJob as Step15MorningJob
from nqbot.checks.step15_pairs import PairsJob as Step15PairsJob
from nqbot.checks.step8b_gate import GateJob
from nqbot.clients.databento_pull import DatabentoPullJob
from nqbot.clients.skylit_backfill import SkylitBackfillJob
from nqbot.clients.skylit_multiexp import MultiExpJob
from nqbot.clients.skylit_pull import SkylitPullJob
from nqbot.jobs.drill import DrillJob
from nqbot.jobs.dummy import DummyJob
from nqbot.jobs.runner import Job

JOBS: dict[str, Callable[[], Job]] = {
    "dummy": DummyJob,
    "dummy_drill": DrillJob,  # owner 2026-10-28: the resume drill (set up with nqbot drill setup)
    "skylit_sample_days": lambda: SkylitPullJob("skylit_sample_days"),  # step 7 (started by nqbot step7 sample-days)
    # step 7 after skylit_max_strikes was raised (nqbot step7 sample-days --raised; its own state, presd_fixes D4)
    "skylit_sample_days_raise": lambda: SkylitPullJob("skylit_sample_days_raise"),
    "skylit_backfill": SkylitBackfillJob,  # step 10 (plan first: nqbot skylit plan)
    "databento_backfill": DatabentoPullJob,  # step 8 (plan first: nqbot databento plan)
    "skylit_backup": SkylitBackupJob,  # §11 Storage: Skylit history to Google Drive (also: nqbot backup)
    "step8b_dislocations": DislocationsJob,  # step 8b: months 1-6 dislocation count and guard fires, a day per chunk
    "skylit_multiexp": MultiExpJob,  # owner 2026-10-23: multi-expiration snapshots, raw only (plan: skylit multiexp-plan)
    "step8b_gate": GateJob,  # step 8b: bias, estimator, alignment on the 22 development days, a day per chunk
    "feature_build": FeatureBuildJob,  # step 11 part 3: the two-pass feature build (plan: nqbot features plan)
    # owner 2026-11-12: build slot 2, its own plan (nqbot features plan ... --slot 2); at once with slot 1 only with
    # parallel_builds in config/local.yaml (SPEC §13 Q-step13b (f) (2))
    "feature_build_2": lambda: FeatureBuildJob(slot=2),
    "step13_check": Step13CheckJob,  # step 13-0: the corrections check on the development days (owner 2026-11-09)
    "step13a_reactions": ReactionsJob,  # step 13a: reaction distances on months 1-4 (plan: nqbot step13 reactions-plan)
    "step13_slippage": SlippageJob,  # step 13b: exit_slippage_ticks from mbp-1 on months 1-4 (plan: step13 slippage-plan)
    "step13_labels": LabelsJob,  # step 13b: pairs, fills and paths on months 1-4 (plan: nqbot step13 labels-plan)
    # step 13c (owner 2026-11-14, SPEC §13 Q-step13c): the tuning rows 1-14, builds two at a time, labels, scores
    "step13_tune": TuneJob,  # plan: nqbot step13 tune-plan
    # pre-13d (owner 2026-11-20): 13c's execution winners against their runners-up on the corrected build, months 1-4
    "step13_rescore": RescoreJob,  # plan: nqbot step13 rescore-plan --build-key K
    "step13_buildcheck": BuildCheckJob,  # after 13c (owner 2026-11-22): plan: nqbot step13 buildcheck-plan
    # step 15 part 1 (owner 2026-12-05, Q-dryrun15): day-type and structure models, the flip test (plan: step15 lower-plan)
    "step15_lower": Step15LowerJob,
    # step 15 (owner 2026-12-05, Q-dryrun15 (16)): the day-identifier check, report only (plan: step15 dayid-plan)
    "step15_dayid": Step15DayIdJob,
    # step 15 (owner 2026-12-05, Q-dryrun15 (18)): morning inputs for the day-type model, report only
    "step15_dtmorning": Step15MorningJob,  # plan: step15 morning-plan
    # step 15 part 2 (owner 2026-12-06, Q-dryrun15 (20)): the pair scorer, folds 7-9 (plan: step15 pairs-plan [--fold 7])
    "step15_pairs": Step15PairsJob,
}


def get_job(name: str) -> Job:
    try:
        return JOBS[name]()
    except KeyError:
        raise SystemExit(f"unknown job {name!r}; known jobs: {', '.join(sorted(JOBS))}") from None

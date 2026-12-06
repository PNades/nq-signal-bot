"""Step 15's model settings stay outside the build and labels keys (owner 2026-12-05, SPEC §13 Q-dryrun15 (14)).

The current code and configuration must still give build key 721ee9eaa8b2 and labels key 8df1c0ade0a6: the step-15
inputs (`models/inputs.py`). Model-only settings live in `config/models.yaml`, which neither the build nor the labeler
reads. When the owner approves a rebuild (step 19's features_version bump), update the two keys here in the same commit.
"""

from __future__ import annotations

from nqbot import calendar as cal_mod
from nqbot.checks import feature_build as fb
from nqbot.checks.step8b import Env
from nqbot.config import load_features, load_settings
from nqbot.labeler import params as lp
from nqbot.models import inputs as im

BUILD_KEY = "721ee9eaa8b2"
LABELS_KEY = "8df1c0ade0a6"


def test_the_step15_inputs_are_still_this_codes_build_and_labels(paths):
    settings, features = load_settings(), load_features()
    env = Env(settings=settings, features=features, paths=paths, cal=cal_mod.load())
    key = fb.build_key(env)
    assert key == BUILD_KEY == im.INPUT_BUILD
    assert lp.label_key(key, lp.params(settings, features)) == LABELS_KEY == im.INPUT_LABELS


def test_model_settings_are_not_build_or_labeler_inputs():
    settings = load_settings()
    assert "daytype_model" not in settings
    covered = {p.resolve() for p in fb.code_files()}
    assert not any("models" in p.parts[-2:-1] for p in covered)   # no src/nqbot/models module is in the build key

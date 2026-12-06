"""Model-only settings, `config/models.yaml` (owner 2026-12-05, SPEC §11 "Where settings live", §13 Q-dryrun15 (14)).

Outside every build and labels key: neither the feature build nor the labeler reads this file, and this module is not
in `feature_build.CODE_PARTS` (`tests/test_step15_keys.py` checks both keys stay as they are).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from nqbot.config import CONFIG_DIR, ConfigError, load_yaml

FILE = "models.yaml"
REQUIRED = {"daytype_model": ("l2_c_grid", "l2_c_fallback", "cv_folds"),
            "structure_model": ("rare_category_columns", "rare_category_min_events"),
            "structure_report": ("top_features",)}


def load(config_dir: Path | None = None) -> dict[str, Any]:
    path = (config_dir or CONFIG_DIR) / FILE
    doc = load_yaml(path) or {}
    for section, keys in REQUIRED.items():
        missing = [k for k in keys if k not in (doc.get(section) or {})]
        if missing:
            raise ConfigError(f"{path}: {section} lacks {missing}")
    grid = doc["daytype_model"]["l2_c_grid"]
    if not grid or any(float(c) <= 0 for c in grid):
        raise ConfigError(f"{path}: daytype_model.l2_c_grid must be positive numbers, found {grid!r}")
    return doc

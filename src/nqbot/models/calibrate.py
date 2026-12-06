"""Calibration of the pair scorer (SPEC §7 rule 3, §6.3 winner's curse, §7.1 Calibration; step 15 part 2, owner
2026-12-06, SPEC §13 Q-dryrun15 (20)).

- Fitted on the fold's tuning months (§7 rule 2), on the **filled decision-point candidates** (each decision point's
  highest-raw-EV pair passing the 1:1 floor at default costs, §6.3 (1)-(2)), weighted 1 / (decision points of the
  event x events in its touch group).
- **Method:** isotonic when those weights sum to at least `config/models.yaml` `pair_scorer.calib_isotonic_min_weight`
  (§7 rule 3: "~1,000"), otherwise sigmoid (Platt): isotonic overfits small samples.
- **Per outcome, one-vs-rest,** the same method and rows; then the calibrated probabilities are renormalised to sum to
  1 per pair (a pair whose calibrated values are all 0 keeps its raw ones). `E[R | timeout]` is not calibrated.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

ISOTONIC, PLATT = "isotonic", "platt"
EPS = 1e-6


@dataclass
class OneVsRest:
    method: str
    x: list[float]          # isotonic: the fitted step function's knots
    y: list[float]
    a: float = 0.0          # platt: p = 1 / (1 + exp(-(a * logit(raw) + b)))
    b: float = 0.0

    def apply(self, p: np.ndarray) -> np.ndarray:
        p = np.asarray(p, dtype=np.float64)
        if self.method == ISOTONIC:
            return np.interp(p, np.asarray(self.x), np.asarray(self.y))
        z = np.log(np.clip(p, EPS, 1 - EPS) / (1 - np.clip(p, EPS, 1 - EPS)))
        return 1.0 / (1.0 + np.exp(-(self.a * z + self.b)))


def method_for(weight_sum: float, isotonic_min_weight: float) -> str:
    return ISOTONIC if weight_sum >= isotonic_min_weight else PLATT


def fit_one(p: np.ndarray, y: np.ndarray, w: np.ndarray, method: str) -> OneVsRest:
    p, y, w = (np.asarray(v, dtype=np.float64) for v in (p, y, w))
    if method == ISOTONIC:
        from sklearn.isotonic import IsotonicRegression

        iso = IsotonicRegression(y_min=0.0, y_max=1.0, out_of_bounds="clip").fit(p, y, sample_weight=w)
        return OneVsRest(ISOTONIC, iso.X_thresholds_.tolist(), iso.y_thresholds_.tolist())
    from sklearn.linear_model import LogisticRegression

    z = np.log(np.clip(p, EPS, 1 - EPS) / (1 - np.clip(p, EPS, 1 - EPS)))
    if len(set(y.tolist())) < 2:          # one class: the constant rate
        rate = float(np.clip(np.average(y, weights=w), EPS, 1 - EPS))
        return OneVsRest(PLATT, [], [], 0.0, float(np.log(rate / (1 - rate))))
    m = LogisticRegression(C=1e6, max_iter=1000).fit(z[:, None], y, sample_weight=w)   # (almost) unpenalised Platt
    return OneVsRest(PLATT, [], [], float(m.coef_[0, 0]), float(m.intercept_[0]))


@dataclass
class Calibrator:
    method: str
    weight_sum: float
    rows: int
    per_class: list[OneVsRest]

    def apply(self, P: np.ndarray) -> np.ndarray:
        """Calibrated probabilities (rows sum to 1)."""
        P = np.asarray(P, dtype=np.float64)
        C = np.column_stack([c.apply(P[:, k]) for k, c in enumerate(self.per_class)])
        s = C.sum(axis=1, keepdims=True)
        bad = s[:, 0] <= 0
        C[bad] = P[bad]
        s[bad] = P[bad].sum(axis=1, keepdims=True)
        return C / s

    def to_doc(self) -> dict[str, Any]:
        return {"method": self.method, "weight_sum": self.weight_sum, "rows": self.rows,
                "per_class": [vars(c) for c in self.per_class]}

    @classmethod
    def of(cls, d: dict[str, Any]) -> "Calibrator":
        return cls(d["method"], float(d["weight_sum"]), int(d["rows"]), [OneVsRest(**c) for c in d["per_class"]])


def fit(P: np.ndarray, y: np.ndarray, w: np.ndarray, isotonic_min_weight: float) -> Calibrator:
    """P: raw probabilities (n x classes) of the calibration rows, y their outcome codes, w their weights."""
    P = np.asarray(P, dtype=np.float64)
    ws = float(np.sum(w))
    method = method_for(ws, isotonic_min_weight)
    per = [fit_one(P[:, k], (np.asarray(y) == k).astype(np.float64), w, method) for k in range(P.shape[1])]
    return Calibrator(method, ws, int(len(y)), per)


def reliability(p: np.ndarray, y: np.ndarray, w: np.ndarray, bins: int) -> tuple[list[dict[str, float]], float]:
    """Equal-weight bins of `p` (one outcome): [{n, weight, mean_p, rate}], and the weighted ECE."""
    p, y, w = (np.asarray(v, dtype=np.float64) for v in (p, y, w))
    if not len(p) or w.sum() <= 0:
        return [], float("nan")
    o = np.argsort(p, kind="stable")
    cw = np.cumsum(w[o])
    edges = np.searchsorted(cw, np.linspace(0, cw[-1], bins + 1)[1:-1], side="left")
    out, ece = [], 0.0
    for part in np.split(o, edges):
        if not len(part) or w[part].sum() <= 0:
            continue
        ww = w[part]
        mp, rt = float(np.average(p[part], weights=ww)), float(np.average(y[part], weights=ww))
        out.append({"n": int(len(part)), "weight": float(ww.sum()), "mean_p": mp, "rate": rt})
        ece += float(ww.sum()) * abs(mp - rt)
    return out, ece / float(w.sum())

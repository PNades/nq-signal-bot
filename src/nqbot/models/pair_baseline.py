"""The logistic baseline of the pair scorer (SPEC §7.1 Algorithm: "a logistic regression baseline trained alongside on
the same features ... purely as a cheat detector", report only; §12 step 15 (11) / §13 Q-dryrun15 (12): "the logistic
baseline imputes each column's training median and adds a missing flag per column"; step 15 part 2, owner 2026-12-06,
SPEC §13 Q-dryrun15 (20)).

- **Design:** the scorer's own columns (`pair_data.Design`). Numeric columns: missing values take the training median
  (over the training pair rows), and each column with a missing value in training gets a 0/1 missing flag;
  categorical columns are one-hot on the fit's codes (unseen / rare = "other" as in the scorer) plus a null column.
  Everything is standardised on the training rows (weighted).
- **Model:** a multinomial L2 logistic regression (target / stop / timeout), C fixed (`config/models.yaml`
  `pair_baseline.l2_c`, sklearn's convention: 0.5 |W|^2 + C x the sum of weighted losses, the intercept not
  penalised), fitted by L-BFGS; `E[R | timeout]` is the same linear design with a squared loss (ridge).
- **No expanded matrix:** a pair's inputs are its decision's columns plus its own; the logits are
  `Zd[decision] @ Wd + Zp @ Wp + b`, and the decision block's gradient sums the pair residuals per decision, so the
  (pairs x columns) matrix is never built (§11 Low memory).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from nqbot.models import pair_data as pdm

MULTICLASS, REGRESSION = "multiclass", "regression"


def weighted_median(x: np.ndarray, w: np.ndarray) -> np.ndarray:
    """Per column, the weighted median of the non-missing values (0 for an all-missing column)."""
    out = np.zeros(x.shape[1])
    for j in range(x.shape[1]):
        v = x[:, j]
        ok = ~np.isnan(v)
        if not ok.any():
            continue
        o = np.argsort(v[ok], kind="stable")
        vv, ww = v[ok][o], w[ok][o]
        c = np.cumsum(ww)
        out[j] = float(vv[np.searchsorted(c, 0.5 * c[-1], side="left")])
    return out


@dataclass
class Spec:
    """How one block becomes the model's columns: numeric (median, flag?), categorical (n codes)."""
    num_idx: list[int]
    med: np.ndarray
    flag_idx: list[int]
    cat_idx: list[int]
    cat_n: list[int]
    mu: np.ndarray | None = None
    sd: np.ndarray | None = None

    def raw(self, X: np.ndarray) -> np.ndarray:
        parts = []
        if self.num_idx:
            N = X[:, self.num_idx].astype(np.float64)
            miss = np.isnan(N)
            parts.append(np.where(miss, self.med[None, :], N))
            if self.flag_idx:
                parts.append(miss[:, self.flag_idx].astype(np.float64))
        for j, n in zip(self.cat_idx, self.cat_n):
            code = X[:, j]
            oh = np.zeros((len(X), n + 1))
            ok = ~np.isnan(code)
            oh[np.flatnonzero(ok), code[ok].astype(int)] = 1.0
            oh[~ok, n] = 1.0                                   # the null column
            parts.append(oh)
        return np.hstack(parts) if parts else np.zeros((len(X), 0))

    def transform(self, X: np.ndarray) -> np.ndarray:
        return (self.raw(X) - self.mu) / self.sd

    def to_doc(self) -> dict[str, Any]:
        return {"num_idx": self.num_idx, "med": self.med.tolist(), "flag_idx": self.flag_idx, "cat_idx": self.cat_idx,
                "cat_n": self.cat_n, "mu": self.mu.tolist(), "sd": self.sd.tolist()}

    @classmethod
    def of(cls, d: dict[str, Any]) -> "Spec":
        return cls(list(d["num_idx"]), np.array(d["med"]), list(d["flag_idx"]), list(d["cat_idx"]), list(d["cat_n"]),
                   np.array(d["mu"]), np.array(d["sd"]))


def make_spec(X: np.ndarray, w: np.ndarray, cat_cols: dict[int, int]) -> Spec:
    """A block's spec from its training rows `X` (one row per training row, or per decision with its weight)."""
    num_idx = [j for j in range(X.shape[1]) if j not in cat_cols]
    N = X[:, num_idx].astype(np.float64)
    med = weighted_median(N, w) if num_idx else np.zeros(0)
    flag_idx = [k for k in range(len(num_idx)) if np.isnan(N[:, k]).any()]
    spec = Spec(num_idx, med, flag_idx, sorted(cat_cols), [cat_cols[j] for j in sorted(cat_cols)])
    R = spec.raw(X)
    mu = np.average(R, axis=0, weights=w) if R.shape[1] else np.zeros(0)
    sd = np.sqrt(np.average((R - mu) ** 2, axis=0, weights=w)) if R.shape[1] else np.zeros(0)
    spec.mu, spec.sd = mu, np.where(sd > 0, sd, 1.0)
    return spec


def _cat_cols(design: pdm.Design) -> tuple[dict[int, int], dict[int, int]]:
    dnames = list(design.dec_cols) + ([pdm.P_HELD] if design.p_held else []) + ([pdm.P_TREND] if design.p_trend else [])
    dc = {i: len(design.dec_maps[c]) for i, c in enumerate(dnames) if c in design.dec_maps}
    pc = {i: len(design.pair_maps[c]) for i, c in enumerate(design.pair_cols) if c in design.pair_maps}
    return dc, pc


@dataclass
class Linear:
    task: str
    n_out: int
    dspec: Spec
    pspec: Spec
    Wd: np.ndarray
    Wp: np.ndarray
    b: np.ndarray
    info: dict[str, Any]

    def predict(self, data: pdm.PairData, design: pdm.Design, mask: np.ndarray) -> np.ndarray:
        _decs, inv, Xd, Xp = pdm.blocks(data, design, mask)
        L = (self.dspec.transform(Xd) @ self.Wd)[inv] + self.pspec.transform(Xp) @ self.Wp + self.b
        if self.task == MULTICLASS:
            return _softmax(L)
        return L[:, 0]

    def to_doc(self) -> dict[str, Any]:
        return {"task": self.task, "n_out": self.n_out, "dspec": self.dspec.to_doc(), "pspec": self.pspec.to_doc(),
                "Wd": self.Wd.tolist(), "Wp": self.Wp.tolist(), "b": self.b.tolist(), "info": self.info}

    @classmethod
    def of(cls, d: dict[str, Any]) -> "Linear":
        n = int(d["n_out"])
        return cls(d["task"], n, Spec.of(d["dspec"]), Spec.of(d["pspec"]), np.array(d["Wd"]).reshape(-1, n),
                   np.array(d["Wp"]).reshape(-1, n), np.array(d["b"]), d["info"])


def _softmax(L: np.ndarray) -> np.ndarray:
    z = L - L.max(axis=1, keepdims=True)
    e = np.exp(z)
    return e / e.sum(axis=1, keepdims=True)


def fit(data: pdm.PairData, design: pdm.Design, mask: np.ndarray, y: np.ndarray, w: np.ndarray, task: str,
        n_out: int, c: float, max_iter: int) -> Linear:
    """Fit on the pair rows `mask` (y, w aligned with `mask`'s rows in order)."""
    from scipy.optimize import minimize

    decs, inv, Xd, Xp = pdm.blocks(data, design, mask)
    w = np.asarray(w, dtype=np.float64)
    wd = np.bincount(inv, weights=w, minlength=len(decs))             # each decision weighed by its pairs' weights
    dcat, pcat = _cat_cols(design)
    dspec = make_spec(Xd, np.where(wd > 0, wd, 1e-12), dcat)
    pspec = make_spec(Xp, w, pcat)
    Zd = dspec.transform(Xd)
    Zp = pspec.transform(Xp)
    nd, np_ = Zd.shape[1], Zp.shape[1]
    K = n_out
    if task == MULTICLASS:
        Y = np.zeros((len(y), K))
        Y[np.arange(len(y)), np.asarray(y, dtype=int)] = 1.0
    else:
        yv = np.asarray(y, dtype=np.float64)

    def unpack(theta):
        Wd = theta[:nd * K].reshape(nd, K)
        Wp = theta[nd * K:(nd + np_) * K].reshape(np_, K)
        b = theta[(nd + np_) * K:]
        return Wd, Wp, b

    def obj(theta):
        Wd, Wp, b = unpack(theta)
        L = (Zd @ Wd)[inv] + Zp @ Wp + b
        if task == MULTICLASS:
            m = L.max(axis=1, keepdims=True)
            lse = (m + np.log(np.exp(L - m).sum(axis=1, keepdims=True)))[:, 0]
            loss = float(np.sum(w * (lse - (L * Y).sum(axis=1))))
            G = w[:, None] * (np.exp(L - lse[:, None]) - Y)
        else:
            r = L[:, 0] - yv
            loss = float(0.5 * np.sum(w * r * r))
            G = (w * r)[:, None]
        Gd = np.zeros((len(decs), K))
        for k in range(K):
            Gd[:, k] = np.bincount(inv, weights=G[:, k], minlength=len(decs))
        gWd = Zd.T @ Gd
        gWp = Zp.T @ G
        gb = G.sum(axis=0)
        f = c * loss + 0.5 * (np.sum(Wd * Wd) + np.sum(Wp * Wp))
        g = np.concatenate([(c * gWd + Wd).ravel(), (c * gWp + Wp).ravel(), c * gb])
        return f, g

    theta0 = np.zeros((nd + np_ + 1) * K)
    res = minimize(obj, theta0, jac=True, method="L-BFGS-B", options={"maxiter": int(max_iter)})
    Wd, Wp, b = unpack(res.x)
    info = {"converged": bool(res.success), "iterations": int(res.nit), "message": str(res.message),
            "columns": int(nd + np_), "rows": int(len(w))}
    return Linear(task, K, dspec, pspec, Wd, Wp, b, info)

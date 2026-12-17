"""Fixed-effects demand model.

log(sales per person) = county level + growth * week + season effect + noise

One growth rate and one set of season effects are shared by all counties; every county has its own
level. On a balanced panel the within estimator gives the same answer as one dummy per county.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from .features import X_COLS

QUANTILES = (0.1, 0.5, 0.9)


@dataclass
class FixedEffectsModel:
    beta: np.ndarray | None = None
    alpha: dict = field(default_factory=dict)          # county level, keyed by FIPS
    resid_q: dict = field(default_factory=dict)        # quantiles of the training residuals (log scale)
    smear: float = 1.0                                 # mean of exp(residual): turns a median into a mean
    resid_sd: float = float("nan")
    last_week: int = 0

    def fit(self, d: pd.DataFrame) -> "FixedEffectsModel":
        g = d.groupby("FIPS")
        Xd = d[X_COLS] - g[X_COLS].transform("mean")
        yd = d["LSPC"] - g["LSPC"].transform("mean")
        self.beta = np.linalg.lstsq(Xd.values, yd.values, rcond=None)[0]
        alpha = g["LSPC"].mean() - g[X_COLS].mean().values @ self.beta
        self.alpha = {int(k): float(v) for k, v in alpha.items()}
        resid = d["LSPC"].values - self.linear(d)
        self.resid_q = {str(q): float(np.quantile(resid, q)) for q in QUANTILES}
        self.smear = float(np.exp(resid).mean())
        self.resid_sd = float(resid.std())
        self.last_week = int(d["Trend"].max())
        return self

    @property
    def growth_per_year(self) -> float:
        return float(np.exp(52 * self.beta[0]) - 1)

    def linear(self, d: pd.DataFrame) -> np.ndarray:
        unknown = set(d["FIPS"].unique()) - set(self.alpha)
        if unknown:
            raise KeyError(f"{len(unknown)} counties were not in the training data, e.g. {sorted(unknown)[:3]}")
        return d["FIPS"].map(self.alpha).values + d[X_COLS].values @ self.beta

    def predict(self, d: pd.DataFrame, kind: str = "mean", damping: float = 1.0) -> np.ndarray:
        """Sales in dollars. kind: 'mean', 'median', or a quantile such as '0.9'.

        damping < 1 lets the weekly growth rate shrink by that factor per year after the last training week.
        """
        lin = self.linear(d)
        if damping != 1.0:
            h = np.clip(d["Trend"].values - self.last_week, 0, None).astype(float)
            pw = damping ** (1 / 52)
            lin = lin - self.beta[0] * h + self.beta[0] * pw * (1 - pw ** h) / (1 - pw)
        shift = {"mean": np.log(self.smear), "median": 0.0}.get(kind)
        if shift is None:
            shift = self.resid_q[str(float(kind))]
        return np.exp(lin + shift) * d["Population"].values

    def to_json(self, path: str | Path) -> None:
        payload = {"beta": self.beta.tolist(), "alpha": self.alpha, "resid_q": self.resid_q, "smear": self.smear,
                   "resid_sd": self.resid_sd, "last_week": self.last_week, "x_cols": X_COLS}
        Path(path).write_text(json.dumps(payload))

    @classmethod
    def from_json(cls, path: str | Path) -> "FixedEffectsModel":
        p = json.loads(Path(path).read_text())
        return cls(beta=np.array(p["beta"]), alpha={int(k): v for k, v in p["alpha"].items()}, resid_q=p["resid_q"],
                   smear=p["smear"], resid_sd=p["resid_sd"], last_week=p["last_week"])

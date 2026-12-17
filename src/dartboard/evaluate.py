"""Scores, the baseline every model must beat, and a rolling-origin backtest."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .model import FixedEffectsModel


def scores(y, p) -> dict:
    y, p = np.asarray(y, float), np.asarray(p, float)
    return {"wape": float(np.abs(y - p).sum() / y.sum()),          # weighted absolute percentage error
            "bias": float(p.sum() / y.sum() - 1),                  # > 0 means the total is over-forecast
            "rmse": float(np.sqrt(np.mean((y - p) ** 2)))}


def pinball(y, q, tau: float) -> float:
    d = np.asarray(y, float) - np.asarray(q, float)
    return float(np.mean(np.maximum(tau * d, (tau - 1) * d)))


def naive_with_growth(train: pd.DataFrame, test: pd.DataFrame) -> np.ndarray:
    """Same county, same week last year, times the overall growth of the latest 52 weeks."""
    last = train["Trend"].max()
    sales = train.set_index(["FIPS", "Trend"])["Sales"]
    recent = train[train["Trend"] > last - 52]
    prior = sales.reindex(pd.MultiIndex.from_arrays([recent["FIPS"], recent["Trend"] - 52])).values
    growth = recent["Sales"].sum() / np.nansum(prior)
    lag = sales.reindex(pd.MultiIndex.from_arrays([test["FIPS"], test["Trend"] - 52])).values
    return lag * growth


def backtest(hist: pd.DataFrame, origin: int, horizon: int) -> dict:
    train = hist[hist["Trend"] <= origin]
    test = hist[(hist["Trend"] > origin) & (hist["Trend"] <= origin + horizon)]
    model = FixedEffectsModel().fit(train)
    p = model.predict(test)
    lo, hi = model.predict(test, "0.1"), model.predict(test, "0.9")
    out = {"origin": int(origin), "horizon": int(horizon), "model": scores(test["Sales"], p),
           "baseline": scores(test["Sales"], naive_with_growth(train, test)),
           "coverage_80": float(np.mean((test["Sales"].values >= lo) & (test["Sales"].values <= hi)))}
    size = train.groupby("FIPS")["Population"].mean()
    q = pd.qcut(test["FIPS"].map(size), 5, labels=False, duplicates="drop")
    seg = pd.DataFrame({"y": test["Sales"].values, "p": p, "q": q.values}).groupby("q")[["y", "p"]].sum()
    out["bias_by_size"] = [float(v) for v in (seg["p"] / seg["y"] - 1)]     # smallest to largest counties
    return out


def rolling(hist: pd.DataFrame, horizon: int = 13, folds: int = 4) -> list[dict]:
    last = int(hist["Trend"].max())
    origins = [last - horizon * k for k in range(folds, 0, -1)]
    return [backtest(hist, o, horizon) for o in origins if o - hist["Trend"].min() + 1 >= 104]

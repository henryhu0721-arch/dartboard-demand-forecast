"""Hierarchical reconciliation: county -> state -> total.

All series are S @ (county series). Reconciled forecasts are S (S' W^-1 S)^-1 S' W^-1 y_hat, the
generalized-least-squares projection of the base forecasts onto forecasts that add up.
"""
from __future__ import annotations

import numpy as np


def summing_matrix(state_of_county) -> np.ndarray:
    state_of_county = np.asarray(state_of_county)
    states = sorted(set(state_of_county))
    A = np.array([(state_of_county == s).astype(float) for s in states])
    return np.vstack([np.ones((1, len(state_of_county))), A, np.eye(len(state_of_county))])


def shrink_cov(E: np.ndarray) -> tuple[np.ndarray, float]:
    """Schafer-Strimmer shrinkage of the error covariance toward its diagonal. E is series x time."""
    n, T = E.shape
    E = E - E.mean(1, keepdims=True)
    W = E @ E.T / T
    sd = np.sqrt(np.diag(W)); R = W / np.outer(sd, sd); Z = E / sd[:, None]
    num = den = 0.0
    for i in range(0, n, 64):
        prod = Z[i:i + 64][:, None, :] * Z[None, :, :]
        var = ((prod - prod.mean(2, keepdims=True)) ** 2).sum(2) * T / (T - 1) ** 3
        off = np.ones_like(var, bool); idx = np.arange(i, min(i + 64, n)); off[np.arange(len(idx)), idx] = False
        num += var[off].sum(); den += (R[i:i + 64][off] ** 2).sum()
    lam = float(np.clip(num / den, 0, 1)) if den > 0 else 1.0
    return lam * np.diag(np.diag(W)) + (1 - lam) * W, lam


def reconcile(base: np.ndarray, S: np.ndarray, W: np.ndarray | None = None) -> np.ndarray:
    """base is (all series) x (horizon). W=None gives OLS reconciliation."""
    W = np.eye(len(S)) if W is None else W
    WiS = np.linalg.solve(W, S)
    G = np.linalg.solve(S.T @ WiS, WiS.T)
    return S @ (G @ base)


def bottom_up(base: np.ndarray, S: np.ndarray) -> np.ndarray:
    return S @ base[-S.shape[1]:]

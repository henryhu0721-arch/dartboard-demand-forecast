"""Distribution-network design as a mixed-integer program, solved with HiGHS through scipy.

Decisions: which candidate sites to build, how many square feet each, and which DC serves each county.
Cost: fixed cost per new site + variable cost per square foot + transport cost per pallet-mile.
"""
from __future__ import annotations

import time

import numpy as np
import pandas as pd
import scipy.sparse as sp
from scipy.optimize import Bounds, LinearConstraint, milp

PALLETS_PER_SQFT = 5 / 13.5
DOLLARS_PER_PALLET_MILE = 0.078
DOLLARS_PER_PALLET = 1000.0


def miles(lat1, lon1, lat2, lon2):
    """Distance on the WGS-84 ellipsoid (Vincenty inverse formula), vectorised."""
    a = 6378137.0; f = 1 / 298.257223563; b = (1 - f) * a
    U1 = np.arctan((1 - f) * np.tan(np.radians(lat1))); U2 = np.arctan((1 - f) * np.tan(np.radians(lat2)))
    L = np.radians(lon2 - lon1) + 0 * U1 * U2; lam = L.copy()
    sU1, cU1, sU2, cU2 = np.sin(U1), np.cos(U1), np.sin(U2), np.cos(U2)
    for _ in range(200):
        sl, cl = np.sin(lam), np.cos(lam)
        ss = np.sqrt((cU2 * sl) ** 2 + (cU1 * sU2 - sU1 * cU2 * cl) ** 2); cs = sU1 * sU2 + cU1 * cU2 * cl
        sig = np.arctan2(ss, cs)
        sa = cU1 * cU2 * sl / np.where(ss == 0, 1, ss); c2a = 1 - sa ** 2
        c2m = cs - 2 * sU1 * sU2 / np.where(c2a == 0, 1, c2a)
        C = f / 16 * c2a * (4 + f * (4 - 3 * c2a))
        new = L + (1 - C) * f * sa * (sig + C * ss * (c2m + C * cs * (-1 + 2 * c2m ** 2)))
        done = np.max(np.abs(new - lam)) < 1e-12; lam = new
        if done:
            break
    u2 = c2a * (a * a - b * b) / (b * b)
    A = 1 + u2 / 16384 * (4096 + u2 * (-768 + u2 * (320 - 175 * u2)))
    B = u2 / 1024 * (256 + u2 * (-128 + u2 * (74 - 47 * u2)))
    ds = B * ss * (c2m + B / 4 * (cs * (-1 + 2 * c2m ** 2) - B / 6 * c2m * (-3 + 4 * ss ** 2) * (-3 + 4 * c2m ** 2)))
    return b * A * (sig - ds) / 1609.344


def solve_network(counties: pd.DataFrame, dcs: pd.DataFrame, time_limit: float = 1800) -> dict:
    """counties: one row per county with Latitude, Longitude, peak_pallets, total_pallets.
    dcs: Location, Status (1 = existing), Latitude, Longitude, Fixed_Cost, Variable_Cost, Current_Size, Max_Size."""
    dcs = dcs.reset_index(drop=True)
    D = miles(counties["Latitude"].values[:, None], counties["Longitude"].values[:, None],
              dcs["Latitude"].values[None, :], dcs["Longitude"].values[None, :])
    peak, total = counties["peak_pallets"].values.astype(float), counties["total_pallets"].values.astype(float)
    nI, nK = D.shape
    new = np.where(dcs["Status"].values == 0)[0]; old = np.where(dcs["Status"].values == 1)[0]; nN = len(new)
    nx = nI * nK; n = nx + 2 * nN                       # variables: x[i,k], then build[j], then sqft[j]
    cost = np.concatenate([(total[:, None] * D * DOLLARS_PER_PALLET_MILE).ravel(),
                           dcs["Fixed_Cost"].values[new].astype(float), dcs["Variable_Cost"].values[new].astype(float)])
    ii = np.repeat(np.arange(nI), nK)
    one_dc = sp.csr_matrix((np.ones(nx), (ii, np.arange(nx))), shape=(nI, n))
    r = np.arange(nI * nN); ci = np.repeat(np.arange(nI), nN); cj = np.tile(np.arange(nN), nI)
    only_built = sp.csr_matrix((np.r_[np.ones(nI * nN), -np.ones(nI * nN)], (np.r_[r, r], np.r_[ci * nK + new[cj], nx + cj])),
                               shape=(nI * nN, n))
    size_limit = sp.csr_matrix((np.r_[np.ones(nN), -dcs["Max_Size"].values[new].astype(float)],
                                (np.r_[np.arange(nN), np.arange(nN)], np.r_[nx + nN + np.arange(nN), nx + np.arange(nN)])), shape=(nN, n))
    capacity = sp.lil_matrix((nK, n))
    for k in range(nK):
        capacity[k, np.arange(nI) * nK + k] = peak
    for j, k in enumerate(new):
        capacity[k, nx + nN + j] = -PALLETS_PER_SQFT
    cap_rhs = np.zeros(nK); cap_rhs[old] = PALLETS_PER_SQFT * dcs["Current_Size"].values[old]
    A = sp.vstack([one_dc, only_built, size_limit, capacity.tocsr()]).tocsr()
    lo = np.r_[np.ones(nI), np.full(nI * nN + nN + nK, -np.inf)]
    hi = np.r_[np.ones(nI), np.zeros(nI * nN + nN), cap_rhs]
    t0 = time.time()
    res = milp(cost, constraints=LinearConstraint(A, lo, hi), integrality=np.r_[np.ones(nx + nN), np.zeros(nN)],
               bounds=Bounds(np.zeros(n), np.r_[np.ones(nx + nN), np.full(nN, np.inf)]),
               options={"time_limit": time_limit, "mip_rel_gap": 0.0})
    if res.x is None:
        return {"status": int(res.status), "message": str(res.message), "feasible": False}
    build, sqft = res.x[nx:nx + nN], res.x[nx + nN:]
    return {"status": int(res.status), "message": str(res.message), "feasible": True,
            "proven_optimal": bool(res.status == 0), "gap": float(res.mip_gap),
            "total_cost": float(res.fun), "construction_cost": float(cost[nx:] @ res.x[nx:]),
            "transport_cost": float(cost[:nx] @ res.x[:nx]),
            "new_sites": {str(dcs["Location"][k]): float(sqft[j]) for j, k in enumerate(new) if build[j] > 0.5},
            "assignment": [str(dcs["Location"][k]) for k in res.x[:nx].reshape(nI, nK).argmax(1)],
            "seconds": round(time.time() - t0, 1)}

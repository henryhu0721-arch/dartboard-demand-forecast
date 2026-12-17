import itertools

import numpy as np
import pandas as pd

from dartboard.network import PALLETS_PER_SQFT, miles, solve_network
from dartboard.reconcile import bottom_up, reconcile, shrink_cov, summing_matrix


def test_summing_matrix_shape_and_totals():
    S = summing_matrix(["a", "a", "b"])
    assert S.shape == (1 + 2 + 3, 3)
    assert np.allclose(S @ np.array([1.0, 2.0, 3.0]), [6, 3, 3, 1, 2, 3])


def test_reconciled_forecasts_add_up_and_coherent_input_is_unchanged():
    rng = np.random.default_rng(0)
    S = summing_matrix(["a", "a", "b", "b", "b"])
    base = np.abs(rng.normal(10, 2, (len(S), 4)))                      # incoherent on purpose
    W, lam = shrink_cov(rng.normal(0, 1, (len(S), 60)))
    assert 0 <= lam <= 1
    for P in (reconcile(base, S), reconcile(base, S, W), bottom_up(base, S)):
        assert np.allclose(P[0], P[3:].sum(0)) and np.allclose(P[1], P[3:5].sum(0))
    coherent = S @ base[3:]
    assert np.allclose(reconcile(coherent, S, W), coherent)             # a projection leaves coherent forecasts alone


def test_miles_matches_a_known_distance():
    d = miles(np.array([40.7128]), np.array([-74.0060]), np.array([42.3601]), np.array([-71.0589]))   # New York to Boston
    assert 188 < float(d[0]) < 192


def test_small_network_matches_brute_force():
    counties = pd.DataFrame({"Latitude": [40.0, 40.5, 41.0, 41.5, 42.0, 42.5], "Longitude": [-75.0, -76.0, -77.0, -78.0, -79.0, -80.0],
                             "peak_pallets": [40.0, 60, 50, 70, 30, 55], "total_pallets": [400.0, 600, 500, 700, 300, 550]})
    dcs = pd.DataFrame({"Location": ["Old", "NewA", "NewB"], "Status": [1, 0, 0], "Latitude": [40.2, 41.2, 42.4], "Longitude": [-75.5, -77.5, -79.5],
                        "Fixed_Cost": [0, 3000, 3000], "Variable_Cost": [0.0, 2.0, 2.5], "Current_Size": [300, 0, 0], "Max_Size": [300, 400, 400]})
    plan = solve_network(counties, dcs, time_limit=60)
    assert plan["proven_optimal"]
    D = miles(counties.Latitude.values[:, None], counties.Longitude.values[:, None], dcs.Latitude.values[None, :], dcs.Longitude.values[None, :])
    cap = PALLETS_PER_SQFT * np.array([300, 400, 400]); best = np.inf
    for assign in itertools.product(range(3), repeat=6):
        a = np.array(assign); load = np.array([counties.peak_pallets.values[a == k].sum() for k in range(3)])
        if np.any(load > cap + 1e-9):
            continue
        cost = sum(counties.total_pallets.values[i] * D[i, a[i]] * 0.078 for i in range(6))
        for k, (fixed, var) in {1: (3000, 2.0), 2: (3000, 2.5)}.items():
            if load[k] > 0:
                cost += fixed + var * load[k] / PALLETS_PER_SQFT
        best = min(best, cost)
    assert abs(plan["total_cost"] - best) < 1e-4 * best

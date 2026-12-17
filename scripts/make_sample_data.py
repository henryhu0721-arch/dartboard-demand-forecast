"""Generate a synthetic sample with the same columns as the course dataset.

The course data is not redistributed. This sample has made-up counties and different parameters, plus
features real data has and the course data lacks: counties that grow at different rates and a weekly
shock shared by all counties.

    python scripts/make_sample_data.py data/sample
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd


def make(out_dir, n_counties=120, n_states=6, seed=7):
    rng = np.random.default_rng(seed)
    out = Path(out_dir); out.mkdir(parents=True, exist_ok=True)
    state = rng.integers(0, n_states, n_counties)
    pop0 = np.exp(rng.normal(11.0, 1.1, n_counties))
    inc0 = np.exp(10.6 + 0.12 * (np.log(pop0) - 11.0) + rng.normal(0, 0.18, n_counties))
    level = 0.25 - 0.20 * (np.log(pop0) - 11.0) + rng.normal(0, 0.15, n_counties)   # big counties buy less per person
    growth = 0.0035 + rng.normal(0, 0.0004, n_counties)                             # about 20% a year, varies by county
    season = np.array([0, 0, 0, 0, 0, .04, .05, .05, .04, .04, 0, .13, .16])
    lat = rng.uniform(37.5, 44.5, n_counties); lon = rng.uniform(-84.5, -71.0, n_counties)
    base = pd.DataFrame({"FIPS.Code": 90001 + 2 * np.arange(n_counties), "State.Name": [f"State {'ABCDEFGH'[s]}" for s in state],
                         "County.Name": [f"County {i + 1:03d}" for i in range(n_counties)], "Latitude": lat.round(3), "Longitude": lon.round(3)})
    weeks = np.arange(1, 313)                                                        # 2012 through 2017
    shock = np.zeros(len(weeks))
    for t in range(1, len(weeks)):
        shock[t] = 0.6 * shock[t - 1] + rng.normal(0, 0.012)                         # shared weekly shock, AR(1)
    rows = []
    for i in range(n_counties):
        d = pd.DataFrame({"Week_Num": weeks}); d["Year"] = 2012 + (weeks - 1) // 52; d["Week"] = (weeks - 1) % 52 + 1
        d["Income"] = (inc0[i] * np.exp(0.0004 * weeks)).round(2); d["Population"] = (pop0[i] * np.exp(0.00006 * weeks)).round(2)
        lspc = level[i] + growth[i] * weeks + season[(d["Week"].values - 1) // 4] + shock + rng.normal(0, 0.15, len(weeks))
        d["Sales"] = (np.exp(lspc) * d["Population"]).round(2)
        for c in base.columns:
            d[c] = base.loc[i, c]
        rows.append(d)
    full = pd.concat(rows, ignore_index=True)
    cols = ["FIPS.Code", "State.Name", "County.Name", "Latitude", "Longitude", "Year", "Week", "Week_Num", "Income", "Population"]
    full[full["Week_Num"] <= 156][cols + ["Sales"]].to_csv(out / "Dartboard_historical.csv", index=False)
    full[full["Week_Num"] >= 182][cols].to_csv(out / "Dartboard_future.csv", index=False)

    # three existing DCs and eight candidate sites; existing capacity covers about a third of the 2017 peak
    peak = full[(full["Year"] == 2017) & (full["Week"] >= 45)]["Sales"].sum() / 1000
    cap = round(peak / 3 * 13.5 / 5 / 3, -3)
    names = ["North Hub", "South Hub", "West Hub"] + [f"Site {c}" for c in "ABCDEFGH"]
    dcs = pd.DataFrame({"Location": names, "Status": [1] * 3 + [0] * 8,
                        "Latitude": rng.uniform(38.0, 44.0, 11).round(1), "Longitude": rng.uniform(-84.0, -72.0, 11).round(1),
                        "Fixed_Cost": [0] * 3 + [4_000_000] * 8, "Variable_Cost": [0.0] * 3 + list(rng.integers(80, 140, 8).astype(float)),
                        "Current_Size": [int(cap)] * 3 + [0] * 8, "Max_Size": [int(cap)] * 3 + [int(cap * 1.2)] * 8})
    dcs.to_csv(out / "Dartboard_DCs.csv", index=False)
    return out


if __name__ == "__main__":
    print("wrote", make(sys.argv[1] if len(sys.argv) > 1 else "data/sample"))

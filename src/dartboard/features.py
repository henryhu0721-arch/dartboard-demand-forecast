"""Loading and feature construction. One row is one county in one week."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

RENAME = {"FIPS.Code": "FIPS", "State.Name": "State", "County.Name": "County"}
SEASONS = [f"s_{s}" for s in range(2, 14)]   # 13 four-week seasons; season 1 is the baseline
X_COLS = ["Trend"] + SEASONS
BASE_YEAR = 2012


def add_features(df: pd.DataFrame) -> pd.DataFrame:
    """Trend = weeks since the start of BASE_YEAR; Season = four-week block of the year (1..13)."""
    d = df.rename(columns=RENAME).copy()
    d["Trend"] = (d["Year"] - BASE_YEAR) * 52 + d["Week"]
    d["Season"] = (d["Week"] - 1) // 4 + 1
    for s in range(2, 14):
        d[f"s_{s}"] = (d["Season"] == s).astype(float)
    if "Sales" in d:
        d["LSPC"] = np.log(d["Sales"] / d["Population"])   # log sales per person
    return d.sort_values(["FIPS", "Trend"]).reset_index(drop=True)


def load(data_dir: str | Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    data_dir = Path(data_dir)
    hist = add_features(pd.read_csv(data_dir / "Dartboard_historical.csv"))
    future = add_features(pd.read_csv(data_dir / "Dartboard_future.csv"))
    return hist, future

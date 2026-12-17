"""Input checks that run before any model is fitted. A failed check stops the job."""
from __future__ import annotations

import pandas as pd

REQUIRED = ["FIPS", "State", "Year", "Week", "Population", "Sales"]


class DataError(ValueError):
    pass


def check_history(hist: pd.DataFrame) -> dict:
    missing = [c for c in REQUIRED if c not in hist.columns]
    if missing:
        raise DataError(f"missing columns: {missing}")
    problems = []
    if hist.duplicated(["FIPS", "Trend"]).any():
        problems.append(f"{int(hist.duplicated(['FIPS', 'Trend']).sum())} duplicate county-weeks")
    if hist[REQUIRED].isna().any().any():
        problems.append("missing values in required columns")
    if (hist["Sales"] <= 0).any() or (hist["Population"] <= 0).any():
        problems.append("non-positive sales or population (the model works in logs)")
    weeks = hist.groupby("FIPS")["Trend"].agg(["min", "max", "count"])
    expected = hist["Trend"].max() - hist["Trend"].min() + 1
    gaps = weeks[(weeks["count"] != expected)]
    if len(gaps):
        problems.append(f"{len(gaps)} counties do not have every week (the panel must be balanced)")
    if problems:
        raise DataError("; ".join(problems))
    return {"rows": int(len(hist)), "counties": int(hist["FIPS"].nunique()), "weeks": int(expected),
            "first_week": int(hist["Trend"].min()), "last_week": int(hist["Trend"].max())}

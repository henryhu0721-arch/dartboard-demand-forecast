import pandas as pd
import pytest

from dartboard.features import add_features
from dartboard.validate import DataError, check_history


def test_trend_and_season():
    d = add_features(pd.DataFrame({"FIPS.Code": [1, 1, 1], "Year": [2012, 2012, 2013], "Week": [1, 52, 5],
                                   "Population": [10.0] * 3, "Sales": [5.0] * 3}))
    assert d["Trend"].tolist() == [1, 52, 57]
    assert d["Season"].tolist() == [1, 13, 2]
    assert d.loc[2, "s_2"] == 1.0 and d.loc[0, "s_2"] == 0.0


def test_clean_history_passes(data):
    hist, _ = data
    info = check_history(hist)
    assert info["weeks"] == 156 and info["counties"] == 40


def test_missing_week_is_rejected(data):
    hist, _ = data
    with pytest.raises(DataError, match="balanced"):
        check_history(hist.drop(index=hist.index[10]))


def test_duplicates_and_bad_sales_are_rejected(data):
    hist, _ = data
    with pytest.raises(DataError, match="duplicate"):
        check_history(pd.concat([hist, hist.iloc[[0]]]))
    bad = hist.copy(); bad.loc[5, "Sales"] = 0.0
    with pytest.raises(DataError, match="non-positive"):
        check_history(bad)

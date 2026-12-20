import pytest

from dartboard.dashboard import ALL, headline, series
from dartboard.model import FixedEffectsModel


@pytest.fixture(scope="module")
def fitted(data):
    return FixedEffectsModel().fit(data[0])


def test_total_series_adds_up_to_the_county_forecasts(data, fitted):
    hist, future = data
    d = series(hist, future, fitted, ALL, None, 1.0)
    assert d["actual"].notna().sum() == hist["Trend"].nunique() and "p90" not in d       # no band for a group
    assert d["forecast"].sum() == pytest.approx(fitted.predict(future).sum())


def test_one_county_has_a_band_around_the_forecast(data, fitted):
    hist, future = data
    d = series(hist, future, fitted, ALL, int(hist["FIPS"].iloc[0]), 1.0).dropna(subset=["forecast"])
    assert (d["p10"] < d["forecast"]).all() and (d["forecast"] < d["p90"]).all()


def test_fading_growth_lowers_the_network_peak(data, fitted):
    base, faded = headline(data[1], fitted, 1.0), headline(data[1], fitted, 0.8)
    assert base["change"] == 0 and faded["change"] < 0 and faded["base_peak_pallets"] == base["peak_pallets"]


def test_page_builds(sample_dir):
    pytest.importorskip("dash")
    from dartboard.dashboard import create_dashboard
    assert create_dashboard(sample_dir).layout is not None

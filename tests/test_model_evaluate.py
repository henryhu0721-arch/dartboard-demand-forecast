import numpy as np

from dartboard.evaluate import backtest, naive_with_growth, pinball, rolling, scores
from dartboard.model import FixedEffectsModel


def test_scores_known_values():
    s = scores([100, 200], [110, 180])
    assert abs(s["wape"] - 30 / 300) < 1e-12 and abs(s["bias"] - (290 / 300 - 1)) < 1e-12


def test_pinball_is_asymmetric():
    assert pinball([10], [8], 0.9) == 0.9 * 2 and abs(pinball([10], [12], 0.9) - 0.1 * 2) < 1e-12


def test_recovers_growth_and_is_unbiased(data):
    hist, _ = data
    train, test = hist[hist.Trend <= 104], hist[hist.Trend > 104]
    m = FixedEffectsModel().fit(train)
    assert 0.15 < m.growth_per_year < 0.25            # the sample is generated with about 20% a year
    s = scores(test.Sales, m.predict(test))
    assert abs(s["bias"]) < 0.05 and s["wape"] < 0.20


def test_beats_baseline_and_interval_covers(data):
    hist, _ = data
    b = backtest(hist, origin=104, horizon=52)
    assert b["model"]["wape"] < b["baseline"]["wape"]
    assert 0.70 < b["coverage_80"] < 0.90
    assert max(abs(v) for v in b["bias_by_size"]) < 0.10   # no size group is far off: the failure mode of a pooled model


def test_quantiles_are_ordered_and_json_roundtrip(data, tmp_path):
    hist, future = data
    m = FixedEffectsModel().fit(hist)
    lo, mid, hi = m.predict(future, "0.1"), m.predict(future, "median"), m.predict(future, "0.9")
    assert np.all(lo < mid) and np.all(mid < hi)
    m.to_json(tmp_path / "model.json")
    again = FixedEffectsModel.from_json(tmp_path / "model.json")
    assert np.allclose(again.predict(future), m.predict(future))


def test_damping_lowers_the_long_horizon_only(data):
    hist, future = data
    m = FixedEffectsModel().fit(hist)
    full, damped = m.predict(future), m.predict(future, damping=0.8)
    assert np.all(damped < full)
    far = future.Trend.values == future.Trend.max(); near = future.Trend.values == future.Trend.min()
    assert (damped[far] / full[far]).mean() < (damped[near] / full[near]).mean()


def test_naive_with_growth_uses_last_year(data):
    hist, _ = data
    train, test = hist[hist.Trend <= 104], hist[(hist.Trend > 104) & (hist.Trend <= 117)]
    p = naive_with_growth(train, test)
    lag = hist.set_index(["FIPS", "Trend"]).Sales.reindex(list(zip(test.FIPS, test.Trend - 52))).values
    ratio = p / lag
    assert np.allclose(ratio, ratio[0]) and ratio[0] > 1


def test_rolling_has_four_folds(data):
    hist, _ = data
    folds = rolling(hist, horizon=13, folds=4)
    assert [f["origin"] for f in folds] == [104, 117, 130, 143]

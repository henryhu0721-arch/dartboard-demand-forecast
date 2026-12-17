# Model card: county-week demand forecast

**What it predicts.** Weekly online sales in dollars for each county, up to three years ahead, with a 10th and 90th percentile.

**Form.** `log(sales per person) = county level + growth x week + season effect + noise`. One growth rate and 13 four-week season effects are shared by all counties. Each county has its own level. Fitted by the within (fixed-effects) estimator.

**Why this form.** The earlier pooled regression had no county level and over-forecast total dollars by 16.5%, because the largest fifth of counties (68% of sales) sat below the fitted line. A level per county removes that. A gradient-boosted tree model was tested and rejected: it cannot extrapolate a trend, and with lag features it reads the trend as noise.

**Data.** Course dataset, not included here: 765 counties in 18 Northeast states, weekly, 2012 to 2014, 119,340 rows, balanced panel. Inputs used: sales, population, week. Income is available and is not used (see below).

**Validation.** Trained on 2012 to 2013, scored on 2014; then rolling origin, four folds of 13 weeks.

| | WAPE | total bias |
|---|---|---|
| Same week last year | 23.8% | -22.1% |
| Same week last year x growth | 15.8% | -0.3% |
| Pooled regression (earlier version) | 23.4% | +16.5% |
| **This model** | **11.3%** | **-1.3%** (-0.4% after the retransformation correction) |

Noise floor: the residual standard deviation is 0.14 in logs, which alone gives a WAPE of 11.1%. Residuals show no autocorrelation and no season or county-size group with a mean error above 1.6%.

**Uncertainty.** County-week 80% interval covers 79.2% of the held-out year. Quantiles are for one county-week and must not be added across counties: the sum of county P90s is 19% above the sum of medians, while the P90 of the simulated weekly total is 1.4% above its median.

**Known limits.**

- One growth rate for every county and every year. Three years of history cannot tell whether 28% a year will continue for three more. The `--damping` option exists to run that scenario; it is an assumption, not an estimate.
- The interval reflects noise and estimation error only. It does not contain the risk that the growth assumption is wrong, which is the larger risk for any decision more than a year out.
- Income is left out. Across counties its coefficient is -0.23 and within a county it is +0.23; within-county income barely moves and moves with time, so neither number is a causal effect, and dropping it costs no accuracy.
- A county that is not in the training data cannot be forecast. The job fails loudly in that case.
- The course data is unusually clean (independent noise, the same growth everywhere). On operational data expect autocorrelation, level shifts, missing weeks and stockouts; the checks in `validate.py` and the quality gates in `cli.py` are there for that.

**Quality gates before a forecast is published.** Backtest WAPE below the baseline's; absolute total bias at most 5%; coverage of the 80% interval between 70% and 90%. If any gate fails the job writes `metrics.json`, exits with code 2 and publishes no forecast.

**What to monitor each run.** WAPE and bias against the baseline; bias by county-size group (the way the earlier model failed); interval coverage.

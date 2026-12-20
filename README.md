# Demand forecast to network design

A county-level weekly demand forecast, validated and packaged as a batch job, feeding a mixed-integer model that decides how many distribution centers to build.

![Forecast](docs/figures/forecast.png)

*(a) Held-out year: the earlier pooled model (dashed) is 16.5% too high in total; the model with a level per county tracks the actuals, with an 80% interval. (b) The network decision depends on the growth assumption more than on anything the confidence interval measures.*

## The short version

An online retailer has three distribution centers in the Northeast and has to decide how many to add for demand three years out. The first version of this project used one pooled regression for all 765 counties and reported R² 0.785 on a held-out year. Rebuilding it showed three things.

1. **The model was 16.5% too high in total, and R² hid it.** It also lost to "same week last year times the growth rate" (WAPE 23.4% against 15.8%). The cause was structural: no county-specific level, so the largest fifth of counties, which carry 68% of sales, were over-forecast by 24%.
2. **A level per county fixes it.** WAPE 11.3%, total bias under 1%, the same in rolling-origin validation. That is the noise floor of the data (11.1%). LightGBM was worse both ways I set it up, because trees do not extrapolate a 28% yearly trend.
3. **The bias was worth one warehouse.** With the corrected forecast the optimal plan needs four new DCs at $690M, against five at $854M. The statistical P10 to P90 range does not change the plan. The growth assumption does: if growth fades by 20% a year, three DCs are enough.

Full analysis with every number: [`notebooks/analysis.ipynb`](notebooks/analysis.ipynb). Model card: [`docs/model_card.md`](docs/model_card.md).

## What is in the repository

```
src/dartboard/
  features.py    load the files, build trend and season features
  validate.py    input checks; a failed check stops the job
  model.py       fixed-effects model, quantiles, damped-growth scenario, JSON persistence
  evaluate.py    WAPE, bias, pinball loss, baseline, rolling-origin backtest
  reconcile.py   county / state / total reconciliation (bottom-up, OLS, MinT with shrinkage)
  network.py     DC location as a MILP, solved with HiGHS through scipy
  cli.py         the batch job: validate -> backtest -> quality gates -> fit -> forecast
  api.py         read-only scenario API (FastAPI) on the model the batch job wrote
  dashboard.py   planner-facing page (Dash): state or county, growth slider, forecast with its interval
scripts/make_sample_data.py   synthetic data with the same columns
tests/                        29 tests
Dockerfile                    the job as a container
docs/deploy_aws.md            run it on AWS Fargate on a schedule
docs/aws_run.md               record of the Fargate runs, with logs
```

## Run it

```bash
pip install -r requirements.txt
python scripts/make_sample_data.py data/sample
PYTHONPATH=src python -m dartboard.cli run  --data-dir data/sample --out-dir out
PYTHONPATH=src python -m dartboard.cli plan --data-dir data/sample --out-dir out
pytest -q
```

Or as a container:

```bash
docker build -t dartboard-forecast .
docker run --rm dartboard-forecast
```

The same image runs on AWS ECS Fargate on a weekly EventBridge schedule, with logs in CloudWatch and outputs in S3. Steps: [`docs/deploy_aws.md`](docs/deploy_aws.md). Record of the runs: [`docs/aws_run.md`](docs/aws_run.md).

`run` writes `forecast.csv` (mean, P10, P90 per county-week), `metrics.json` and `model.json`. `plan` writes `plan.json` and `assignment.csv`. Add `--damping 0.8` to either command for the scenario where growth fades by 20% a year.

## Ask it a question between two runs

The forecast itself is a weekly batch job, because planning does not need an answer in milliseconds. The API is for the questions planners ask in between: "what does this county look like next quarter" and "what if growth fades". It loads the model file the batch job wrote (`MODEL_PATH`), or fits once at start-up if there is none. It never trains on a request.

```bash
PYTHONPATH=src python -m dartboard.cli serve --data-dir data/sample --port 8000
# or: docker run --rm -p 8000:8000 dartboard-forecast serve

curl localhost:8000/health
curl -X POST localhost:8000/forecast -H 'content-type: application/json' \
     -d '{"fips": [90001, 90003], "year": 2016, "week_from": 1, "week_to": 13}'
curl -X POST localhost:8000/scenario -H 'content-type: application/json' -d '{"damping": 0.8}'
```

| Endpoint | Answers |
|---|---|
| `GET /health` | is the service up, and which model is loaded |
| `GET /model` | growth rate, residual sd, last training week, counties |
| `POST /forecast` | mean, P10, P90 for up to 200 counties and a range of weeks, with an optional `damping` |
| `POST /scenario` | network peak pallets and yearly sales under a `damping` factor, against the base case |

Interactive docs are at `/docs`. Requests are validated before they reach the model: an unknown county is a 404 that lists the codes, and a bad week range, a year outside the horizon or a damping factor above 1 is a 422. The network optimization is deliberately not an endpoint. A solve takes minutes, so it stays the batch command `plan`.

## A page for planners

```bash
pip install -r requirements-dashboard.txt
PYTHONPATH=src python -m dartboard.cli dashboard --data-dir data/sample    # http://127.0.0.1:8050
```

Pick a state or a county and move the growth slider. The chart shows history and forecast, and the line above it shows the network peak against the base case. The P10 to P90 band appears for a single county only: county quantiles do not add up, so a band built by summing them for a state would be far too wide. The page, the API and the batch job all call the same model class.

## How the job protects itself

A forecast is published only if the backtest passes three gates: it beats the baseline, total bias is within 5%, and the 80% interval covers between 70% and 90% of actuals. Otherwise the job exits with code 2 and writes only the metrics. Bad input (duplicates, missing weeks, non-positive sales) exits with code 3 before any model is fitted. The backtest also reports bias by county size, because that is exactly how the first model failed while its headline metric looked fine.

## Results on the course data

| | WAPE | total bias |
|---|---|---|
| Same week last year | 23.8% | -22.1% |
| Same week last year x growth | 15.8% | -0.3% |
| Pooled regression (first version) | 23.4% | +16.5% |
| LightGBM, level as target | 14.1% | -6.8% |
| LightGBM, year-over-year change as target | 21.3% | -20.6% |
| **Level per county (this repository)** | **11.3%** | **-1.3%** |

| Forecast used for the network | Peak pallets | New DCs | Total cost |
|---|---|---|---|
| Pooled regression | 3.32M | 5 | $854.0M |
| Level per county | 2.86M | 4 | $690.1M |
| Level per county, growth fades 20% a year | 2.35M | 3 | $547.2M |

All three plans are proven optimal (gap 0). Hierarchy: county forecasts made independently sum to 0.8% below the total-level forecast; MinT reconciliation makes them consistent and brings the total error from 1.3% (bottom-up) to 1.0%.

## Data

The course dataset is not redistributed. `scripts/make_sample_data.py` generates a synthetic sample with the same columns and different parameters, with two things the course data lacks: counties that grow at different rates and a weekly shock shared by all counties. The tests and the container run on that sample. The numbers above come from the course data.

## Background

This started as a three-person team project in a graduate supply chain analytics course, where the forecast model was given by the case and the network model was solved with PuLP. This repository is a later rebuild of the forecasting side and a rewrite of the network model, done individually after the course. One more finding from the original work is kept in the notebook: a solver that stops at a time limit can still report "Optimal". GLPK returned a six-DC plan at $888.7M after an hour; HiGHS proved the optimum at $854.0M in under five minutes.

## Limits

One growth rate for all counties and all years; three years of history; a teaching dataset that is cleaner than operational data. See the model card for what that means for anyone using the numbers.

"""Batch entry point.

    python -m dartboard.cli run  --data-dir data/sample --out-dir out
    python -m dartboard.cli plan --data-dir data/sample --out-dir out
    python -m dartboard.cli serve --data-dir data/sample --port 8000

`run` validates the input, backtests the model against the baseline, refuses to publish if the quality
gates fail, then refits on all history and writes the forecast. `plan` sizes the network from that forecast.
If OUTPUT_S3 is set (s3://bucket/prefix), every output file is also uploaded there. `serve` starts the
read-only scenario API (see api.py) on the model the batch job wrote, or fits once if there is none.
`dashboard` starts the planner-facing Dash page (see dashboard.py; needs requirements-dashboard.txt).
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from . import __version__
from .evaluate import rolling
from .features import load
from .model import FixedEffectsModel
from .network import DOLLARS_PER_PALLET, solve_network
from .validate import DataError, check_history

log = logging.getLogger("dartboard")
MAX_ABS_BIAS = 0.05          # quality gate: total bias in the backtest
COVERAGE_RANGE = (0.70, 0.90)  # quality gate: coverage of the 80% interval


def upload(path: Path) -> None:
    target = os.environ.get("OUTPUT_S3")
    if not target:
        return
    import boto3                                         # only needed when uploading
    bucket, _, prefix = target.removeprefix("s3://").partition("/")
    key = f"{prefix.rstrip('/')}/{path.name}".lstrip("/")
    boto3.client("s3").upload_file(str(path), bucket, key)
    log.info("uploaded s3://%s/%s", bucket, key)


def write(path: Path, obj) -> None:
    if isinstance(obj, pd.DataFrame):
        obj.to_csv(path, index=False)
    else:
        path.write_text(json.dumps(obj, indent=2))
    log.info("wrote %s", path)
    upload(path)


def cmd_run(args) -> int:
    hist, future = load(args.data_dir)
    summary = check_history(hist)
    log.info("input ok: %s", summary)

    folds = rolling(hist, horizon=args.horizon, folds=args.folds)
    wape = float(np.mean([f["model"]["wape"] for f in folds])); base = float(np.mean([f["baseline"]["wape"] for f in folds]))
    bias = float(np.mean([f["model"]["bias"] for f in folds])); cover = float(np.mean([f["coverage_80"] for f in folds]))
    gates = {"beats_baseline": wape < base, "bias_within_limit": abs(bias) <= MAX_ABS_BIAS,
             "coverage_in_range": COVERAGE_RANGE[0] <= cover <= COVERAGE_RANGE[1]}
    log.info("backtest: WAPE %.3f (baseline %.3f), bias %+.3f, 80%% coverage %.3f", wape, base, bias, cover)

    model = FixedEffectsModel().fit(hist)
    out = Path(args.out_dir); out.mkdir(parents=True, exist_ok=True)
    metrics = {"version": __version__, "run_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "input": summary,
               "backtest": {"wape": wape, "baseline_wape": base, "bias": bias, "coverage_80": cover, "folds": folds},
               "gates": gates, "growth_per_year": model.growth_per_year, "residual_sd": model.resid_sd,
               "published": bool(all(gates.values()) or args.force)}
    write(out / "metrics.json", metrics)
    if not metrics["published"]:
        log.error("quality gates failed: %s. Forecast not published.", {k: v for k, v in gates.items() if not v})
        return 2

    fc = future[["FIPS", "State", "Year", "Week"]].copy()
    fc["forecast"] = model.predict(future, "mean", damping=args.damping)
    fc["p10"] = model.predict(future, "0.1", damping=args.damping)
    fc["p90"] = model.predict(future, "0.9", damping=args.damping)
    write(out / "forecast.csv", fc.round(2))
    model.to_json(out / "model.json"); upload(out / "model.json")
    log.info("forecast published: %d rows, growth %.1f%% a year, damping %.2f", len(fc), 100 * model.growth_per_year, args.damping)
    return 0


def cmd_plan(args) -> int:
    hist, future = load(args.data_dir)
    model = FixedEffectsModel().fit(hist)
    future = future.assign(forecast=model.predict(future, "mean", damping=args.damping))
    last_year = future["Year"].max()
    peak_rows = future[(future["Year"] == last_year) & (future["Week"] >= 45)]     # pallets stay about 8 weeks
    counties = future.drop_duplicates("FIPS").set_index("FIPS")[["Latitude", "Longitude"]].sort_index()
    counties["peak_pallets"] = peak_rows.groupby("FIPS")["forecast"].sum() / DOLLARS_PER_PALLET
    counties["total_pallets"] = future.groupby("FIPS")["forecast"].sum() / DOLLARS_PER_PALLET
    dcs = pd.read_csv(Path(args.data_dir) / "Dartboard_DCs.csv")
    plan = solve_network(counties, dcs, time_limit=args.time_limit)
    assignment = plan.pop("assignment", [])
    out = Path(args.out_dir); out.mkdir(parents=True, exist_ok=True)
    write(out / "plan.json", {"damping": args.damping, "peak_pallets": float(counties["peak_pallets"].sum()), **plan})
    if assignment:
        write(out / "assignment.csv", pd.DataFrame({"FIPS": counties.index, "DC": assignment}))
    if not plan.get("proven_optimal"):
        log.warning("plan is not proven optimal: %s", plan.get("message"))
    return 0 if plan.get("feasible") else 2


def cmd_serve(args) -> int:
    import uvicorn                                       # only needed when serving

    from .api import create_app
    uvicorn.run(create_app(args.data_dir, args.model_path), host=args.host, port=args.port, log_level="info")
    return 0


def cmd_dashboard(args) -> int:
    from .dashboard import create_dashboard
    create_dashboard(args.data_dir, args.model_path).run(host=args.host, port=args.port, debug=False)
    return 0


def main(argv=None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    p = argparse.ArgumentParser(prog="dartboard")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name, fn in [("run", cmd_run), ("plan", cmd_plan)]:
        s = sub.add_parser(name)
        s.add_argument("--data-dir", default=os.environ.get("DATA_DIR", "data/sample"))
        s.add_argument("--out-dir", default=os.environ.get("OUT_DIR", "out"))
        s.add_argument("--damping", type=float, default=float(os.environ.get("DAMPING", 1.0)),
                       help="yearly factor on the growth rate after the last observed week; 1.0 keeps the fitted growth")
        s.set_defaults(fn=fn)
    sub.choices["run"].add_argument("--horizon", type=int, default=13)
    sub.choices["run"].add_argument("--folds", type=int, default=4)
    sub.choices["run"].add_argument("--force", action="store_true", help="publish even if a quality gate fails")
    sub.choices["plan"].add_argument("--time-limit", type=float, default=1800)
    s = sub.add_parser("serve")
    s.add_argument("--data-dir", default=os.environ.get("DATA_DIR", "data/sample"))
    s.add_argument("--model-path", default=os.environ.get("MODEL_PATH"), help="model.json from a batch run; fitted at start-up if absent")
    s.add_argument("--host", default=os.environ.get("HOST", "0.0.0.0"))
    s.add_argument("--port", type=int, default=int(os.environ.get("PORT", 8000)))
    s.set_defaults(fn=cmd_serve)
    s = sub.add_parser("dashboard")
    s.add_argument("--data-dir", default=os.environ.get("DATA_DIR", "data/sample"))
    s.add_argument("--model-path", default=os.environ.get("MODEL_PATH"))
    s.add_argument("--host", default=os.environ.get("HOST", "127.0.0.1"))
    s.add_argument("--port", type=int, default=8050)
    s.set_defaults(fn=cmd_dashboard)
    args = p.parse_args(argv)
    try:
        return args.fn(args)
    except DataError as e:
        log.error("input rejected: %s", e)
        return 3


if __name__ == "__main__":
    sys.exit(main())

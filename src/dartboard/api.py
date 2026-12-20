"""Scenario API in front of the same model code as the batch job.

    python -m dartboard.cli serve --data-dir data/sample --port 8000

The weekly batch job trains the model and writes model.json. This service never trains on a request.
At start-up it loads that file (MODEL_PATH), or fits once from the history if there is none, and then
answers questions a planner asks between two batch runs:

    GET  /health      is the service up, and which model is loaded
    GET  /model       growth rate, residual sd, last training week, number of counties
    POST /forecast    mean, P10 and P90 for chosen counties and weeks, under a growth assumption
    POST /scenario    network peak pallets and yearly sales under a growth assumption, against the base case

The network optimization is not exposed here. A solve takes minutes, so it stays a batch command (`plan`).
"""
from __future__ import annotations

import os
from pathlib import Path

import pandas as pd
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field, model_validator

from . import __version__
from .features import load
from .model import FixedEffectsModel
from .network import DOLLARS_PER_PALLET

MAX_COUNTIES = 200           # per request; the full table is what the batch job writes
PEAK_FROM_WEEK = 45          # pallets stay about 8 weeks, so the peak is the last 8 weeks of the year


class ForecastRequest(BaseModel):
    fips: list[int] = Field(min_length=1, max_length=MAX_COUNTIES, description="county FIPS codes")
    year: int | None = Field(None, description="forecast year; default is the first year after the history")
    week_from: int = Field(1, ge=1, le=52)
    week_to: int = Field(52, ge=1, le=52)
    damping: float = Field(1.0, gt=0, le=1.0, description="yearly factor on the growth rate; 1.0 keeps the fitted growth")

    @model_validator(mode="after")
    def weeks_in_order(self):
        if self.week_from > self.week_to:
            raise ValueError("week_from must not be after week_to")
        return self


class ScenarioRequest(BaseModel):
    damping: float = Field(1.0, gt=0, le=1.0)


def load_model(data_dir: str | Path, model_path: str | Path | None) -> tuple[FixedEffectsModel, pd.DataFrame, str]:
    """Returns the model, the table of future county-weeks it can be asked about, and where the model came from."""
    hist, future = load(data_dir)
    if model_path and Path(model_path).exists():
        return FixedEffectsModel.from_json(model_path), future, f"file:{Path(model_path).name}"
    return FixedEffectsModel().fit(hist), future, "fitted at start-up"


def create_app(data_dir: str | Path | None = None, model_path: str | Path | None = None) -> FastAPI:
    data_dir = data_dir or os.environ.get("DATA_DIR", "data/sample")
    model_path = model_path or os.environ.get("MODEL_PATH")
    model, future, source = load_model(data_dir, model_path)
    years = sorted(int(y) for y in future["Year"].unique())

    app = FastAPI(title="Dartboard demand forecast", version=__version__,
                  description="Read-only scenario service on top of the weekly batch forecast.")

    def peak_pallets(frame: pd.DataFrame, damping: float) -> float:
        last = frame[(frame["Year"] == years[-1]) & (frame["Week"] >= PEAK_FROM_WEEK)]
        return float(model.predict(last, "mean", damping=damping).sum() / DOLLARS_PER_PALLET)

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok", "version": __version__, "model_source": source, "counties": len(model.alpha)}

    @app.get("/model")
    def model_info() -> dict:
        return {"form": "log(sales per person) = county level + growth * week + season",
                "growth_per_year": model.growth_per_year, "residual_sd": model.resid_sd,
                "last_training_week": model.last_week, "counties": len(model.alpha),
                "forecast_years": years, "quantiles": sorted(model.resid_q)}

    @app.post("/forecast")
    def forecast(req: ForecastRequest) -> dict:
        unknown = sorted(set(req.fips) - set(model.alpha))
        if unknown:
            raise HTTPException(404, detail={"error": "counties not in the training data", "fips": unknown})
        year = req.year if req.year is not None else years[0]
        if year not in years:
            raise HTTPException(422, detail={"error": "year outside the forecast horizon", "available": years})
        rows = future[future["FIPS"].isin(req.fips) & (future["Year"] == year)
                      & future["Week"].between(req.week_from, req.week_to)]
        if rows.empty:
            raise HTTPException(422, detail={"error": "those weeks are history, not forecast", "year": year})
        out = rows[["FIPS", "State", "Year", "Week"]].copy()
        out["forecast"] = model.predict(rows, "mean", damping=req.damping)
        out["p10"] = model.predict(rows, "0.1", damping=req.damping)
        out["p90"] = model.predict(rows, "0.9", damping=req.damping)
        out.columns = [c.lower() for c in out.columns]
        return {"damping": req.damping, "rows": len(out), "unit": "dollars per county-week",
                "note": "p10 and p90 are for one county-week and must not be added across counties",
                "forecast": out.round(2).to_dict(orient="records")}

    @app.post("/scenario")
    def scenario(req: ScenarioRequest) -> dict:
        sales = future.assign(f=model.predict(future, "mean", damping=req.damping)).groupby("Year")["f"].sum()
        base, peak = peak_pallets(future, 1.0), peak_pallets(future, req.damping)
        return {"damping": req.damping, "peak_year": years[-1], "peak_pallets": round(peak),
                "base_peak_pallets": round(base), "change_vs_base": round(peak / base - 1, 4),
                "sales_by_year": {int(y): round(float(v), 2) for y, v in sales.items()}}

    return app

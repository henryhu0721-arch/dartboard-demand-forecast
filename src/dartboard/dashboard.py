"""Planner-facing page on top of the same model: pick a state or a county and a growth assumption.

    pip install -r requirements-dashboard.txt
    python -m dartboard.cli dashboard --data-dir data/sample --port 8050

The page answers the two questions the batch table cannot answer by itself: what does this place look like
against its own history, and how much does the plan move if growth fades. All numbers come from
FixedEffectsModel, the same class the batch job and the API use.
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from .features import load
from .model import FixedEffectsModel
from .network import DOLLARS_PER_PALLET

ALL = "All counties"
PEAK_FROM_WEEK = 45


def series(hist: pd.DataFrame, future: pd.DataFrame, model: FixedEffectsModel, state: str, fips, damping: float) -> pd.DataFrame:
    """Weekly actuals and forecast for one county, one state, or everything. Columns: week, actual, forecast, p10, p90.

    P10 and P90 are shown for a single county only. Quantiles of single counties do not add up to the
    quantile of a group, so for a state or the total the page shows the mean and no band.
    """
    def pick(d):
        if fips is not None:
            return d[d["FIPS"] == int(fips)]
        return d if state == ALL else d[d["State"] == state]

    h, f = pick(hist), pick(future)
    f = f.assign(forecast=model.predict(f, "mean", damping=damping))
    out_h = h.groupby("Trend", as_index=False)["Sales"].sum().rename(columns={"Trend": "week", "Sales": "actual"})
    out_f = f.groupby("Trend", as_index=False)["forecast"].sum().rename(columns={"Trend": "week"})
    if fips is not None:
        out_f["p10"] = model.predict(f, "0.1", damping=damping)
        out_f["p90"] = model.predict(f, "0.9", damping=damping)
    return pd.concat([out_h, out_f], ignore_index=True)


def headline(future: pd.DataFrame, model: FixedEffectsModel, damping: float) -> dict:
    """Network peak pallets (last 8 weeks of the last year) under the growth assumption, against the base case."""
    last = future[(future["Year"] == future["Year"].max()) & (future["Week"] >= PEAK_FROM_WEEK)]
    base = float(model.predict(last, "mean").sum() / DOLLARS_PER_PALLET)
    peak = float(model.predict(last, "mean", damping=damping).sum() / DOLLARS_PER_PALLET)
    return {"peak_pallets": peak, "base_peak_pallets": base, "change": peak / base - 1}


def create_dashboard(data_dir: str | Path, model_path: str | Path | None = None):
    import plotly.graph_objects as go                    # only needed for the page
    from dash import Dash, Input, Output, dcc, html

    hist, future = load(data_dir)
    model = FixedEffectsModel.from_json(model_path) if model_path and Path(model_path).exists() else FixedEffectsModel().fit(hist)
    states = [ALL] + sorted(hist["State"].unique())
    names = hist.drop_duplicates("FIPS").set_index("FIPS")[["County", "State"]]

    app = Dash(__name__, title="Dartboard demand forecast")
    app.layout = html.Div(style={"maxWidth": "980px", "margin": "0 auto", "fontFamily": "system-ui, sans-serif", "padding": "16px"}, children=[
        html.H2("Demand forecast and growth scenario"),
        html.P(f"Fitted growth {model.growth_per_year:.1%} a year, {len(model.alpha)} counties. "
               "Move the slider to let that growth fade; 1.0 keeps it as fitted."),
        html.Div(style={"display": "flex", "gap": "16px", "flexWrap": "wrap"}, children=[
            html.Div([html.Label("State", htmlFor="state"), dcc.Dropdown(states, ALL, id="state", clearable=False)], style={"flex": "1 1 220px"}),
            html.Div([html.Label("County", htmlFor="county"), dcc.Dropdown(id="county", placeholder="whole state")], style={"flex": "1 1 220px"}),
            html.Div([html.Label("Yearly factor on growth", htmlFor="damping"),
                      dcc.Slider(0.5, 1.0, 0.05, value=1.0, id="damping")], style={"flex": "2 1 320px"}),
        ]),
        html.P(id="headline", style={"fontWeight": 600}),
        dcc.Graph(id="chart"),
        html.P("The shaded band is P10 to P90 for one county-week. It is hidden for a state or the total, "
               "because county quantiles do not add up.", style={"color": "#555"}),
    ])

    @app.callback(Output("county", "options"), Output("county", "value"), Input("state", "value"))
    def counties_of(state):
        rows = names if state == ALL else names[names["State"] == state]
        return [{"label": f"{r.County}, {r.State}", "value": int(i)} for i, r in rows.iterrows()], None

    @app.callback(Output("chart", "figure"), Output("headline", "children"),
                  Input("state", "value"), Input("county", "value"), Input("damping", "value"))
    def update(state, fips, damping):
        d = series(hist, future, model, state, fips, damping)
        fig = go.Figure()
        if "p90" in d:
            band = d.dropna(subset=["p90"])
            fig.add_scatter(x=band["week"], y=band["p90"], line={"width": 0}, showlegend=False, hoverinfo="skip")
            fig.add_scatter(x=band["week"], y=band["p10"], line={"width": 0}, fill="tonexty", fillcolor="rgba(28,107,71,0.18)", name="P10 to P90")
        fig.add_scatter(x=d["week"], y=d["actual"], name="actual", line={"color": "#444"})
        fig.add_scatter(x=d["week"], y=d["forecast"], name="forecast", line={"color": "#1c6b47"})
        fig.update_layout(margin={"l": 40, "r": 10, "t": 10, "b": 40}, xaxis_title="week since the start of 2012",
                          yaxis_title="weekly sales, dollars", legend={"orientation": "h"})
        k = headline(future, model, damping)
        return fig, (f"Network peak: {k['peak_pallets']:,.0f} pallets "
                     f"({k['change']:+.1%} against {k['base_peak_pallets']:,.0f} at fitted growth).")

    return app

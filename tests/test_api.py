import pytest

pytest.importorskip("httpx")
from fastapi.testclient import TestClient

from dartboard.api import create_app
from dartboard.model import FixedEffectsModel


@pytest.fixture(scope="module")
def client(sample_dir):
    return TestClient(create_app(sample_dir))


def test_health_and_model_info(client):
    assert client.get("/health").json()["status"] == "ok"
    info = client.get("/model").json()
    assert info["counties"] == 40 and 0.10 < info["growth_per_year"] < 0.35 and info["forecast_years"] == [2015, 2016, 2017]


def test_forecast_matches_the_batch_model(client, data):
    hist, future = data
    fips = int(future["FIPS"].iloc[0])
    body = client.post("/forecast", json={"fips": [fips], "year": 2016, "week_from": 1, "week_to": 13}).json()
    assert body["rows"] == 13 and all(r["p10"] < r["forecast"] < r["p90"] for r in body["forecast"])
    rows = future[(future["FIPS"] == fips) & (future["Year"] == 2016) & (future["Week"] <= 13)]
    expected = FixedEffectsModel().fit(hist).predict(rows)
    assert [r["forecast"] for r in body["forecast"]] == pytest.approx(expected.round(2).tolist())


def test_damping_lowers_the_forecast(client, data):
    fips = int(data[1]["FIPS"].iloc[0])
    ask = {"fips": [fips], "year": 2017, "week_from": 52, "week_to": 52}
    full = client.post("/forecast", json=ask).json()["forecast"][0]["forecast"]
    damped = client.post("/forecast", json={**ask, "damping": 0.8}).json()["forecast"][0]["forecast"]
    assert damped < full


def test_unknown_county_and_bad_input_are_rejected(client):
    assert client.post("/forecast", json={"fips": [1]}).status_code == 404
    assert client.post("/forecast", json={"fips": []}).status_code == 422
    assert client.post("/forecast", json={"fips": [90001], "week_from": 20, "week_to": 10}).status_code == 422
    assert client.post("/forecast", json={"fips": [90001], "damping": 1.5}).status_code == 422
    assert client.post("/forecast", json={"fips": [90001], "year": 2030}).status_code == 422
    assert client.post("/forecast", json={"fips": [90001], "year": 2015, "week_to": 20}).status_code == 422   # already history


def test_scenario_compares_with_the_base_case(client):
    base = client.post("/scenario", json={}).json()
    faded = client.post("/scenario", json={"damping": 0.8}).json()
    assert base["change_vs_base"] == 0 and faded["change_vs_base"] < 0
    assert faded["peak_pallets"] < base["peak_pallets"] == faded["base_peak_pallets"]


def test_service_reads_the_model_file_the_batch_job_wrote(sample_dir, tmp_path, data):
    FixedEffectsModel().fit(data[0]).to_json(tmp_path / "model.json")
    client = TestClient(create_app(sample_dir, tmp_path / "model.json"))
    assert client.get("/health").json()["model_source"] == "file:model.json"

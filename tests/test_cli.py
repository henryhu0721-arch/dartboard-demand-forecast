import json

from dartboard.cli import main


def test_run_publishes_forecast_and_metrics(sample_dir, tmp_path):
    code = main(["run", "--data-dir", str(sample_dir), "--out-dir", str(tmp_path)])
    assert code == 0
    metrics = json.loads((tmp_path / "metrics.json").read_text())
    assert metrics["published"] and all(metrics["gates"].values())
    forecast = (tmp_path / "forecast.csv").read_text().splitlines()
    assert forecast[0] == "FIPS,State,Year,Week,forecast,p10,p90" and len(forecast) == 1 + 40 * 131


def test_bad_input_stops_the_job(sample_dir, tmp_path):
    import pandas as pd
    bad = tmp_path / "bad"; bad.mkdir()
    hist = pd.read_csv(sample_dir / "Dartboard_historical.csv")
    hist.iloc[:-7].to_csv(bad / "Dartboard_historical.csv", index=False)          # one county loses its last weeks
    pd.read_csv(sample_dir / "Dartboard_future.csv").to_csv(bad / "Dartboard_future.csv", index=False)
    assert main(["run", "--data-dir", str(bad), "--out-dir", str(tmp_path / "out")]) == 3
    assert not (tmp_path / "out" / "forecast.csv").exists()


def test_plan_is_feasible_and_proven(sample_dir, tmp_path):
    assert main(["plan", "--data-dir", str(sample_dir), "--out-dir", str(tmp_path), "--time-limit", "120"]) == 0
    plan = json.loads((tmp_path / "plan.json").read_text())
    assert plan["feasible"] and plan["proven_optimal"] and len(plan["new_sites"]) >= 1

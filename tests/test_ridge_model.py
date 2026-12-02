from pathlib import Path
import json
import subprocess
import sys
import tempfile
import unittest

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from capstone import forecasting
from capstone import ridge
from capstone.evaluation import evaluate_predictions, read_prediction_exports

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "ridge_model.py"


def synthetic_study(seed=0):
    """Software-test fixture only: invented prices and controls, not research data."""
    rng = np.random.default_rng(seed)
    periods = pd.period_range("2017-01", "2025-12", freq="M")
    t = np.arange(len(periods))
    season = 0.6 * np.cos(2 * np.pi * (periods.month.to_numpy() - 7) / 12)
    gas = np.clip(3 + np.cumsum(rng.normal(0, 0.3, len(t))), 1, None)
    price = 11 + 0.03 * t + season + 0.15 * np.roll(gas, 6) + rng.normal(0, 0.1, len(t))
    cpi = 245 * np.exp(0.002 * t)
    data = pd.DataFrame({"period": periods.astype(str), "utility_id": 19876, "state": "VA",
                         "price_cents_per_kwh": price, "henry_hub_usd_mmbtu": gas, "cpi_u": cpi})
    data.loc[data.period.eq("2025-10"), "cpi_u"] = np.nan
    return data


class RidgeModelTests(unittest.TestCase):
    def setUp(self):
        self.protocol = forecasting.load_protocol()
        self.data = synthetic_study()
        self.series = ridge.study_series(self.data)
        self.config = dict(target_form="yoy_change", feature_groups=["gas", "cpi"], alpha=3.0)

    def test_features_respect_release_delays(self):
        row, anchor = ridge.ridge_feature_row(self.series, "2024-01", "level", ["gas", "cpi"], self.protocol)
        prices = self.series["price"]
        self.assertAlmostEqual(row["price_lag4"], prices["2023-09"])
        self.assertAlmostEqual(anchor, prices["2023-01"])
        self.assertAlmostEqual(row["price_yoy_recent"], prices["2023-09"] - prices["2022-09"])
        self.assertAlmostEqual(row["gas_lag2"], self.series["gas"]["2023-11"])

    def test_forecast_ignores_values_released_after_the_origin(self):
        before = ridge.ridge_forecast_target(self.data, self.series, "2024-01", self.config, self.protocol)
        changed = self.data.copy()
        changed.loc[changed.period.ge("2023-10"), "price_cents_per_kwh"] = 999.0
        changed.loc[changed.period.ge("2023-12"), ["henry_hub_usd_mmbtu", "cpi_u"]] = 999.0
        after = ridge.ridge_forecast_target(changed, ridge.study_series(changed), "2024-01", self.config, self.protocol)
        self.assertEqual(before["prediction"], after["prediction"])
        self.assertEqual(before["training_label_cutoff"], "2023-09")

    def test_missing_cpi_falls_back_to_previous_released_month(self):
        row, _ = ridge.ridge_feature_row(self.series, "2025-12", "yoy_change", ["cpi"], self.protocol)
        cpi = self.series["cpi"]
        self.assertAlmostEqual(row["cpi_inflation_12m"], 100 * (cpi["2025-09"] / cpi["2024-09"] - 1))

    def test_heavy_shrinkage_reduces_to_seasonal_naive_plus_mean_drift(self):
        config = dict(target_form="yoy_change", feature_groups=[], alpha=1e12)
        result = ridge.ridge_forecast_target(self.data, self.series, "2021-06", config, self.protocol)
        labels = forecasting.training_rows(self.data, "2021-05-31", self.protocol).period
        prices = self.series["price"]
        drift = np.mean([prices[p] - prices[str(pd.Period(p, freq="M") - 12)] for p in labels
                         if pd.Period(p, freq="M") - 16 >= pd.Period("2017-01", freq="M")])
        self.assertAlmostEqual(result["prediction"], prices["2020-06"] + drift, places=6)

    def test_solver_matches_least_squares_without_penalty(self):
        rng = np.random.default_rng(1)
        x = rng.normal(size=(40, 3))
        y = 2 + x @ np.array([1.0, -0.5, 0.25]) + rng.normal(0, 0.01, 40)
        model = ridge.fit_ridge(x, y, alpha=1e-10)
        design = np.column_stack([np.ones(40), x])
        expected = np.linalg.lstsq(design, y, rcond=None)[0]
        np.testing.assert_allclose(ridge.predict_ridge(model, x), design @ expected, atol=1e-8)

    def test_selection_refuses_data_past_validation(self):
        with self.assertRaisesRegex(ValueError, "past"):
            ridge.select_ridge_settings(self.data, self.protocol, "fixture")

    def test_exports_pass_the_independent_evaluator(self):
        development = self.data.loc[self.data.period.le("2021-12")]
        grid, chosen, predictions, _ = ridge.select_ridge_settings(development, self.protocol, "fixture")
        self.assertEqual(len(grid), 24)
        report = evaluate_predictions(predictions, self.data, "validation", self.protocol)
        self.assertEqual(report["models"]["ridge"]["overall"]["months"], 12)

    def test_end_to_end_freeze_then_forecast(self):
        with tempfile.TemporaryDirectory() as directory:
            directory = Path(directory)
            development, full = directory / "development.csv", directory / "full.csv"
            self.data.loc[self.data.period.le("2021-12")].to_csv(development, index=False)
            self.data.to_csv(full, index=False)
            procedure, output = directory / "procedure.json", directory / "ridge"
            common = ["--procedure", str(procedure), "--output-dir", str(output)]
            subprocess.run([sys.executable, str(SCRIPT), "select", "--data", str(development), *common],
                           check=True, capture_output=True)
            frozen = json.loads(procedure.read_text())
            self.assertEqual(frozen["status"], "frozen")
            again = subprocess.run([sys.executable, str(SCRIPT), "select", "--data", str(development), *common],
                                   capture_output=True, text=True)
            self.assertNotEqual(again.returncode, 0)
            result = subprocess.run([sys.executable, str(SCRIPT), "forecast", "--data", str(full), *common],
                                    check=True, capture_output=True, text=True)
            self.assertIn("identical to frozen selection export", result.stdout)
            run_dir = next((output / "frozen").iterdir())
            test = read_prediction_exports([run_dir / "ridge_test.csv"])
            report = evaluate_predictions(test, self.data, "test", self.protocol)
            overall = report["models"]["ridge"]["overall"]
            self.assertEqual(overall["months"], 24)
            self.assertEqual(overall["interval_total_months"], 24)


if __name__ == "__main__":
    unittest.main()

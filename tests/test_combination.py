import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from capstone import forecasting
from capstone.combination import COMBINATION_ID, combination_reports, combine_forecasts
from capstone.evaluation import evaluate_predictions
from test_ridge_model import synthetic_study


def member_forecasts(data, partition="test"):
    """Baseline exports plus a fake 'ridge' member offset by +0.2 cents, all on valid calendars."""
    protocol = forecasting.load_protocol()
    baselines = forecasting.baseline_predictions(data, [partition], protocol, run_id="base-run")
    ridge = baselines.loc[baselines.model_id.eq("last_released")].copy()
    ridge["model_id"], ridge["run_id"] = "ridge", "ridge-run"
    ridge["predicted_price_cents_kwh"] += 0.2
    return pd.concat([baselines, ridge], ignore_index=True)


class CombinationTests(unittest.TestCase):
    def setUp(self):
        self.data = synthetic_study()
        self.members = member_forecasts(self.data)

    def test_equal_weight_mean_of_members(self):
        combined = combine_forecasts(self.members)
        last = self.members.loc[self.members.model_id.eq("last_released")].set_index("target_month")
        self.assertEqual(list(combined.model_id.unique()), [COMBINATION_ID])
        self.assertTrue(np.allclose(combined.set_index("target_month").predicted_price_cents_kwh,
                                    last.predicted_price_cents_kwh + 0.1))
        self.assertTrue(combined.lower_bound.isna().all() and combined.upper_bound.isna().all())

    def test_combination_passes_project_validation_and_scoring(self):
        frame = pd.concat([self.members, combine_forecasts(self.members)], ignore_index=True)
        report = evaluate_predictions(frame, self.data, "test", forecasting.load_protocol())
        self.assertEqual(report["models"][COMBINATION_ID]["overall"]["months"], 24)

    def test_rejects_missing_member_or_month(self):
        with self.assertRaises(ValueError):
            combine_forecasts(self.members.loc[self.members.model_id.ne("ridge")])
        partial = self.members.drop(self.members.index[(self.members.model_id == "ridge")][:1])
        with self.assertRaises(ValueError):
            combine_forecasts(partial)

    def test_rejects_members_that_disagree_on_actuals(self):
        bad = self.members.copy()
        bad.loc[bad.model_id.eq("ridge"), "actual_price_cents_kwh"] += 1
        with self.assertRaises(ValueError):
            combine_forecasts(bad)

    def test_reports_from_saved_files(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            data_path = directory / "study.csv"
            self.data.to_csv(data_path, index=False)
            files = {}
            for name, ids in (("base", ["last_released", "seasonal_naive"]), ("ridge", ["ridge"])):
                path = directory / f"{name}.csv"
                self.members.loc[self.members.model_id.isin(ids)].to_csv(path, index=False)
                files[name] = {"test": path}
            reports = combination_reports(files["base"], files["ridge"], data_path, partitions=("test",))
        self.assertEqual(set(reports["test"]["models"]), {"ridge", "last_released", "seasonal_naive", COMBINATION_ID})


if __name__ == "__main__":
    unittest.main()

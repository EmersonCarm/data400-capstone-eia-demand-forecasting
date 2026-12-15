import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from capstone import forecasting
from capstone.classical import CLASSICAL_COMBINATION_ID, CLASSICAL_MODELS, classical_predictions, with_calibrated_bands
from capstone.evaluation import evaluate_predictions
from test_ridge_model import synthetic_study


class ClassicalForecastTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.protocol = forecasting.load_protocol()
        cls.data = synthetic_study()
        cls.predictions = classical_predictions(cls.data, ("calibration", "test"), cls.protocol)

    def test_every_model_covers_each_partition_and_passes_scoring(self):
        report = evaluate_predictions(self.predictions, self.data, "test", self.protocol)
        self.assertEqual(set(report["models"]), {*CLASSICAL_MODELS, CLASSICAL_COMBINATION_ID})
        self.assertTrue(all(model["overall"]["months"] == 24 for model in report["models"].values()))

    def test_average_is_the_mean_of_members(self):
        test = self.predictions.pivot(index="target_month", columns="model_id", values="predicted_price_cents_kwh")
        self.assertTrue(np.allclose(test[CLASSICAL_COMBINATION_ID], test[list(CLASSICAL_MODELS)].mean(axis=1)))

    def test_forecasts_ignore_prices_released_after_the_origin(self):
        # 2024-01 is forecast at 2023-12-31, when the latest released price is 2023-09.
        changed = self.data.copy()
        changed.loc[changed.period.gt("2023-09"), "price_cents_per_kwh"] *= 3
        again = classical_predictions(changed, ("test",), self.protocol)
        first = lambda frame: frame.loc[frame.target_month.eq("2024-01")].set_index("model_id")  # noqa: E731
        self.assertTrue(np.allclose(first(again).predicted_price_cents_kwh,
                                    first(self.predictions).predicted_price_cents_kwh))

    def test_calibrated_bands_contain_forecasts(self):
        banded = with_calibrated_bands(self.predictions, self.data, self.protocol)
        self.assertTrue((banded.lower_bound <= banded.predicted_price_cents_kwh).all())
        self.assertTrue((banded.upper_bound >= banded.predicted_price_cents_kwh).all())
        widths = (banded.upper_bound - banded.lower_bound).groupby(banded.model_id).nunique()
        self.assertTrue(widths.eq(1).all())


if __name__ == "__main__":
    unittest.main()

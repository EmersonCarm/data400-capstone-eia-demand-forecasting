from argparse import Namespace
from contextlib import redirect_stdout
import hashlib
from io import StringIO
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from capstone import forecasting
from capstone import ridge


class RidgeValidationTests(unittest.TestCase):
    def setUp(self):
        self.protocol = forecasting.load_protocol()
        index = np.arange(108, dtype=float)
        self.data = pd.DataFrame({
            "period": pd.period_range("2017-01", "2025-12", freq="M").astype(str),
            "utility_id": 19876, "state": "VA",
            "price_cents_per_kwh": 10 + 0.02 * index + np.sin(index / 3),
            "henry_hub_usd_mmbtu": 3 + 0.01 * index + np.cos(index / 4),
            "cpi_u": 240 + index,
        })
        self.config = dict(target_form="yoy_change", feature_groups=["gas", "cpi"], alpha=3.0)

    def test_ridge_matches_augmented_least_squares_with_unpenalized_intercept(self):
        features = np.array([[1, 4, 7], [2, 1, 7], [5, 3, 7], [7, 2, 7]], dtype=float)
        outcomes = np.array([3, 5, 9, 8], dtype=float)
        model = ridge.fit_ridge(features, outcomes, 3.0)
        scale = features.std(axis=0)
        scale[scale == 0] = 1
        standardized = (features - features.mean(axis=0)) / scale
        design = np.column_stack([np.ones(len(features)), standardized])
        penalty = np.diag([0, *([np.sqrt(3.0)] * features.shape[1])])
        expected, *_ = np.linalg.lstsq(np.vstack([design, penalty]),
                                      np.concatenate([outcomes, np.zeros(design.shape[1])]), rcond=None)
        np.testing.assert_allclose(ridge.predict_ridge(model, features), design @ expected, rtol=1e-12)
        self.assertAlmostEqual(model["intercept"], outcomes.mean())

    def test_forecast_ignores_unreleased_prices_and_controls(self):
        original = ridge.ridge_forecast_target(self.data, ridge.study_series(self.data), "2021-01",
                                         self.config, self.protocol)
        changed = self.data.copy()
        changed.loc[changed.period.ge("2020-10"), "price_cents_per_kwh"] = 9999
        changed.loc[changed.period.ge("2020-12"), ["henry_hub_usd_mmbtu", "cpi_u"]] = 9999
        altered = ridge.ridge_forecast_target(changed, ridge.study_series(changed), "2021-01",
                                        self.config, self.protocol)
        self.assertEqual(original, altered)
        self.assertEqual(original["training_label_cutoff"], "2020-09")
        self.assertEqual(original["training_rows"], 29)

    def test_historical_training_features_use_their_own_forecast_origin(self):
        original = ridge.ridge_feature_row(ridge.study_series(self.data), "2019-05", "level", ["gas", "cpi"],
                                           self.protocol)
        changed = self.data.copy()
        changed.loc[changed.period.ge("2019-02"), "price_cents_per_kwh"] = 9999
        changed.loc[changed.period.ge("2019-04"), ["henry_hub_usd_mmbtu", "cpi_u"]] = 9999
        altered = ridge.ridge_feature_row(ridge.study_series(changed), "2019-05", "level", ["gas", "cpi"],
                                          self.protocol)
        self.assertEqual(original, altered)

    def test_missing_cpi_uses_the_latest_complete_released_inflation_pair(self):
        changed = self.data.copy()
        changed.loc[changed.period.eq("2025-10"), "cpi_u"] = np.nan
        changed.loc[changed.period.ge("2025-11"), "cpi_u"] = 9999
        series = ridge.study_series(changed)
        row, _ = ridge.ridge_feature_row(series, "2025-12", "level", ["cpi"], self.protocol)
        expected = 100 * (series["cpi"]["2025-09"] / series["cpi"]["2024-09"] - 1)
        self.assertAlmostEqual(row["cpi_inflation_12m"], expected)

    def test_development_calendar_rejects_later_outcomes_and_duplicate_months(self):
        with self.assertRaisesRegex(ValueError, "past"):
            ridge.check_development_data(self.data, self.protocol)
        duplicate = self.data.iloc[:60].copy()
        duplicate.loc[0, "period"] = duplicate.loc[1, "period"]
        with self.assertRaisesRegex(ValueError, "every month"):
            ridge.check_development_data(duplicate, self.protocol)

    def test_development_prices_must_be_positive_and_finite(self):
        for value in (0, -1, np.nan, np.inf):
            changed = self.data.iloc[:60].copy()
            changed.loc[0, "price_cents_per_kwh"] = value
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "positive finite"):
                ridge.check_development_data(changed, self.protocol)

    def test_nullable_development_prices_reject_missing_values(self):
        changed = self.data.iloc[:60].copy()
        changed["price_cents_per_kwh"] = changed.price_cents_per_kwh.astype("Float64")
        changed.loc[0, "price_cents_per_kwh"] = pd.NA
        with self.assertRaisesRegex(ValueError, "positive finite"):
            ridge.check_development_data(changed, self.protocol)

    def test_validation_export_matches_the_independent_evaluator_schema(self):
        development = self.data.iloc[:60].copy()
        predictions, _ = ridge.ridge_forecast_partition(development, "validation", self.config, self.protocol,
                                                        "fixture")
        checked = forecasting.validate_predictions(predictions, self.data, "validation", self.protocol)
        self.assertEqual(len(checked), 12)
        self.assertEqual(predictions.columns.tolist(), forecasting.PREDICTION_COLUMNS)

    def test_replay_hash_is_checked_even_without_local_selection_export(self):
        validation = pd.DataFrame({"prediction": [1.0]})
        expected_hash = hashlib.sha256(pd.DataFrame({"prediction": [2.0]}).to_csv(index=False).encode()).hexdigest()
        procedure = dict(self.config,
                         selection={"selection_run_id": "fixture", "ridge_validation_sha256": expected_hash})
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            data_path = directory / "study.csv"
            self.data.to_csv(data_path, index=False)
            args = Namespace(data=data_path, procedure=directory / "procedure.json", output_dir=directory / "ridge")
            args.procedure.write_text(json.dumps(procedure))
            def forecast(data, partition, config, protocol, run_id):
                if partition != "validation":
                    raise AssertionError("Calibration or final-test prediction attempted "
                                         "before validation replay passed")
                return validation, pd.DataFrame()
            with patch.object(ridge, "load_frozen_procedure", return_value=procedure), \
                    patch.object(ridge, "ridge_forecast_partition", side_effect=forecast), \
                    self.assertRaisesRegex(ValueError, "Validation forecasts"):
                ridge.run_frozen_forecasts(args.data, args.output_dir, args.procedure)
            self.assertFalse(args.output_dir.exists())

    def test_evaluated_snapshot_rejects_changes_after_validation(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            path = directory / "study.csv"
            self.data.to_csv(path, index=False, lineterminator="\n")
            original_hash = hashlib.sha256(path.read_bytes()).hexdigest()
            changed = self.data.copy()
            changed.loc[changed.period.eq("2025-12"), "price_cents_per_kwh"] += 1
            changed.to_csv(path, index=False, lineterminator="\n")
            validation, _ = ridge.ridge_forecast_partition(
                pd.read_csv(path, dtype={"period": "string"}), "validation", self.config, self.protocol, "fixture")
            validation_hash = hashlib.sha256(validation.to_csv(index=False, lineterminator="\n").encode()).hexdigest()
            procedure = dict(self.config, full_study_sha256_lf=original_hash, code_sha256=ridge.ridge_code_hash(),
                             selection={"selection_run_id": "fixture", "ridge_validation_sha256": validation_hash})
            (directory / "procedure.json").write_text(json.dumps(procedure))
            with patch.object(ridge, "load_frozen_procedure", return_value=procedure), \
                    self.assertRaisesRegex(ValueError, "source snapshot"):
                ridge.run_frozen_forecasts(path, directory / "ridge", directory / "procedure.json")

    def test_evaluated_snapshot_accepts_equivalent_crlf_input(self):
        class SnapshotPassed(Exception):
            pass

        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            path = directory / "study.csv"
            content = self.data.to_csv(index=False, lineterminator="\n").encode()
            path.write_bytes(content.replace(b"\n", b"\r\n"))
            procedure = dict(self.config, full_study_sha256_lf=hashlib.sha256(content).hexdigest(),
                             selection={"selection_run_id": "fixture"})
            with patch.object(ridge, "load_frozen_procedure", return_value=procedure), \
                    patch.object(ridge, "ridge_forecast_partition", side_effect=SnapshotPassed), \
                    self.assertRaises(SnapshotPassed):
                ridge.run_frozen_forecasts(path, directory / "ridge", directory / "procedure.json")

    def test_frozen_procedure_rejects_model_or_protocol_changes(self):
        valid = dict(status="frozen", code_sha256=ridge.ridge_code_hash(),
                     protocol_sha256=forecasting.protocol_hash(self.protocol))
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "procedure.json"
            for field in ("status", "code_sha256", "protocol_sha256"):
                changed = dict(valid, **{field: "changed"})
                path.write_text(json.dumps(changed))
                with self.subTest(field=field), self.assertRaises(ValueError):
                    ridge.load_frozen_procedure(path, self.protocol)

    def test_frozen_fingerprint_includes_predictive_helpers(self):
        package = Path(ridge.__file__).parent
        for helper in ("forecasting.py", "files.py"):
            with self.subTest(helper=helper), tempfile.TemporaryDirectory() as temporary:
                directory = Path(temporary)
                for name in ("ridge.py", "forecasting.py", "files.py"):
                    shutil.copyfile(package / name, directory / name)
                with patch.object(ridge, "__file__", str(directory / "ridge.py")):
                    original = ridge.ridge_code_hash()
                    procedure = dict(status="frozen", code_sha256=original,
                                     protocol_sha256=forecasting.protocol_hash(self.protocol))
                    path = directory / "procedure.json"
                    path.write_text(json.dumps(procedure))
                    with (directory / helper).open("a") as stream:
                        stream.write("\n# changed predictive dependency\n")
                    with self.assertRaisesRegex(ValueError, "changed after"):
                        ridge.load_frozen_procedure(path, self.protocol)

    def test_selection_exports_use_canonical_lf_across_platforms(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            data_path = directory / "development.csv"
            self.data.iloc[:60].to_csv(data_path, index=False, lineterminator="\n")
            args = Namespace(data=data_path, procedure=directory / "procedure.json",
                             output_dir=directory / "ridge", overwrite_procedure=False)
            with patch("pandas.io.formats.csvs.os.linesep", "\r\n"), \
                    patch.object(ridge, "ridge_candidate_configs", return_value=iter([self.config])), \
                    redirect_stdout(StringIO()):
                ridge.freeze_ridge_procedure(args.data, args.output_dir, args.procedure, args.overwrite_procedure)
            procedure = json.loads(args.procedure.read_text())
            selection = args.output_dir / "selection" / procedure["selection"]["selection_run_id"]
            for path in selection.glob("*.csv"):
                with self.subTest(path=path.name):
                    self.assertNotIn(b"\r\n", path.read_bytes())

    def test_replay_uses_canonical_lf_across_platforms(self):
        class ReplayPassed(Exception):
            pass

        validation = pd.DataFrame({"prediction": [1.0]})
        expected = hashlib.sha256(validation.to_csv(index=False, lineterminator="\n").encode()).hexdigest()
        procedure = dict(self.config, selection={"selection_run_id": "fixture", "ridge_validation_sha256": expected})
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            args = Namespace(data=directory / "study.csv", procedure=directory / "procedure.json",
                             output_dir=directory / "ridge")
            self.data.to_csv(args.data, index=False, lineterminator="\n")
            args.procedure.write_text(json.dumps(procedure))

            def forecast(data, partition, config, protocol, run_id):
                if partition == "validation":
                    return validation, pd.DataFrame()
                raise ReplayPassed()

            with patch("pandas.io.formats.csvs.os.linesep", "\r\n"), \
                    patch.object(ridge, "load_frozen_procedure", return_value=procedure), \
                    patch.object(ridge, "ridge_forecast_partition", side_effect=forecast), \
                    self.assertRaises(ReplayPassed):
                ridge.run_frozen_forecasts(args.data, args.output_dir, args.procedure)


if __name__ == "__main__":
    unittest.main()

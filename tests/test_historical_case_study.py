"""Guard the historical study's units, weighting, missing data and scenario arithmetic."""

from pathlib import Path
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from capstone import history
from capstone.evaluation import evaluate_prediction_files
from capstone.forecasting import load_protocol
from capstone.baselines import export_baseline_run
from capstone.paths import PROCEDURE_PATH
from capstone.ridge import freeze_ridge_procedure, run_frozen_forecasts


def historical_fixture():
    records = []
    for year in range(2017, 2026):
        for month in range(1, 13):
            sales = 1000 if month == 1 else 3000
            revenue = 100 if year == 2017 else 200
            records.append(dict(period=f"{year}-{month:02d}", utility_id=19876, state="VA",
                                revenue_thousand_usd=revenue, sales_mwh=sales,
                                customers=1000 if month == 1 else 2000,
                                price_cents_per_kwh=100 * revenue / sales,
                                cpi_u=100 if year == 2017 else 200))
    return pd.DataFrame(records)


def _frozen_report_fixture(directory):
    data = historical_fixture()
    data_path, development = directory / "study.csv", directory / "development.csv"
    data.to_csv(data_path, index=False)
    data.iloc[:60].to_csv(development, index=False)
    procedure_path = directory / "procedure.json"
    config = dict(target_form="yoy_change", feature_groups=["cpi"], alpha=30.0)
    with patch("capstone.ridge.ridge_candidate_configs", return_value=iter([config])):
        freeze_ridge_procedure(development, directory / "ridge", procedure_path)
    record = json.loads(procedure_path.read_text())
    record["full_study_sha256_lf"] = hashlib.sha256(data_path.read_bytes()).hexdigest()
    procedure_path.write_text(json.dumps(record))
    ridge = run_frozen_forecasts(data_path, directory / "ridge", procedure_path)
    base = export_baseline_run(data_path, directory / "baselines", ["test"])
    forecasts = directory / "forecasts.csv"
    pd.concat([pd.read_csv(base["files"]["test"]), pd.read_csv(ridge["files"]["test"])],
              ignore_index=True).to_csv(forecasts, index=False)
    report_path = directory / "test.json"
    evaluate_prediction_files([forecasts], data_path, "test", report_path)
    return data_path, procedure_path, forecasts, report_path


class HistoricalCalculationsTests(unittest.TestCase):
    def test_annual_prices_use_sales_weights_and_customer_month_exposure(self):
        data = historical_fixture()
        original = data.copy(deep=True)
        annual = history.annual_case_table(data).set_index("year")
        self.assertAlmostEqual(annual.loc[2017, "nominal_price_cents_per_kwh"], 3.5294117647058822)
        self.assertAlmostEqual(annual.loc[2017, "mean_customers"], 1916.6666666666667)
        self.assertAlmostEqual(annual.loc[2017, "mean_monthly_kwh_per_customer"], 1478.2608695652175)
        self.assertAlmostEqual(annual.loc[2017, "annual_kwh_per_average_customer"], 17739.130434782608)
        self.assertEqual(annual.loc[2017, "months"], 12)
        pd.testing.assert_frame_equal(data, original)

    def test_each_months_revenue_is_deflated_before_annual_aggregation(self):
        data = historical_fixture()
        data.loc[data.period.eq("2018-01"), "cpi_u"] = 100
        annual = history.annual_case_table(data).set_index("year")
        self.assertAlmostEqual(annual.loc[2018, "nominal_price_cents_per_kwh"], 7.0588235294117645)
        self.assertAlmostEqual(annual.loc[2018, "real_price_2017_cents_per_kwh"], 3.823529411764706)
        self.assertEqual(annual.loc[2018, "cpi_months"], 12)

    def test_missing_cpi_leaves_full_year_real_price_missing_without_dropping_nominal_data(self):
        data = historical_fixture()
        data.loc[data.period.eq("2025-10"), "cpi_u"] = np.nan
        annual = history.annual_case_table(data).set_index("year")
        self.assertEqual(annual.loc[2025, "months"], 12)
        self.assertEqual(annual.loc[2025, "cpi_months"], 11)
        self.assertTrue(pd.isna(annual.loc[2025, "real_price_2017_cents_per_kwh"]))
        self.assertAlmostEqual(annual.loc[2025, "nominal_price_cents_per_kwh"], 7.0588235294117645)

    def test_missing_base_year_cpi_is_rejected_instead_of_redefining_the_base(self):
        data = historical_fixture()
        data.loc[data.period.eq("2017-03"), "cpi_u"] = np.nan
        with self.assertRaisesRegex(ValueError, "base"):
            history.annual_case_table(data)

    def test_invalid_measurements_and_inconsistent_price_units_are_rejected(self):
        for field, value in [("customers", 0), ("customers", np.nan), ("sales_mwh", np.inf),
                             ("revenue_thousand_usd", -1), ("cpi_u", 0),
                             ("price_cents_per_kwh", 999)]:
            data = historical_fixture()
            data[field] = data[field].astype(float)
            data.loc[0, field] = value
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                history.annual_case_table(data)

    def test_incomplete_duplicate_or_other_population_months_are_rejected(self):
        duplicate = historical_fixture()
        duplicate.loc[0, "period"] = "2017-02"
        mixed = historical_fixture()
        mixed.loc[0, "state"] = "NC"
        for data in [historical_fixture().iloc[:-1], duplicate, mixed]:
            with self.subTest(rows=len(data)), self.assertRaises(ValueError):
                history.annual_case_table(data)

    def test_summary_compares_common_years_and_stops_real_price_comparison_before_missing_cpi(self):
        data = historical_fixture()
        data.loc[data.period.eq("2025-10"), "cpi_u"] = np.nan
        annual = history.annual_case_table(data)
        demand = pd.DataFrame([dict(year=year, measure="billing_demand", value_mw=100 * (year - 2012))
                               for year in range(2013, 2026)])
        pjm = pd.DataFrame([dict(year=year, historical_july_peak_mw=100 + 20 * (year - 2017))
                            for year in range(2017, 2026)])
        summary = history.summarize_case(annual, demand, pjm)
        self.assertAlmostEqual(summary["nominal_price_change_pct"], 100)
        self.assertEqual(summary["real_comparison_end"], 2024)
        self.assertAlmostEqual(summary["real_price_change_pct"], 0)
        self.assertEqual(summary["data_center_start_year"], 2017)
        self.assertEqual(summary["data_center_billing_first_mw"], 500)
        self.assertAlmostEqual(summary["data_center_billing_change_pct"], 160)
        self.assertEqual(summary["incomplete_cpi_years"], [{"year": 2025, "cpi_months": 11}])

    def test_source_sensitivity_derives_the_maximum_year_and_retains_2017_separately(self):
        reported = pd.DataFrame([dict(year=year, price_cents_per_kwh=10 + 0.5 * (year - 2017))
                                 for year in range(2017, 2026)])
        comparison = pd.DataFrame([dict(year=year, revenue_difference_pct=1.37 if year == 2017 else
                                        -2.5 if year == 2023 else 0) for year in range(2017, 2026)])
        summary = history.annual_source_sensitivity(reported, comparison)
        self.assertEqual(summary["maximum_revenue_source_difference_year"], 2023)
        self.assertEqual(summary["maximum_revenue_source_difference_pct"], 2.5)
        self.assertEqual(summary["year_2017_revenue_difference_pct"], 1.37)
        self.assertAlmostEqual(summary["reported_annual_price_change_pct"], 40)


class HouseholdScenarioTests(unittest.TestCase):
    def test_signed_price_changes_convert_cents_to_monthly_dollars_at_fixed_usage(self):
        table = history.household_cost_scenarios([500, 1000, 1500], [-1, 0, 0.5, 1, 2])
        self.assertEqual(len(table), 15)
        indexed = table.set_index(["usage_kwh", "price_change_cents_per_kwh"])
        self.assertEqual(indexed.loc[(1000, 1), "monthly_change_usd"], 10)
        self.assertEqual(indexed.loc[(500, -1), "monthly_change_usd"], -5)
        self.assertEqual(indexed.loc[(1500, 0.5), "monthly_change_usd"], 7.5)
        self.assertEqual(indexed.loc[(1000, 0), "monthly_change_usd"], 0)
        self.assertEqual(indexed.loc[(1000, 2), "annual_change_usd"], 240)

    def test_empty_nonfinite_negative_usage_or_duplicate_assumptions_are_rejected(self):
        cases = [([], [1]), ([1000], []), ([-1], [1]), ([np.nan], [1]),
                 ([1000], [np.inf]), ([1000, 1000], [1]), ([1000], [1, 1])]
        for usage, changes in cases:
            with self.subTest(usage=usage, changes=changes), self.assertRaises(ValueError):
                history.household_cost_scenarios(usage, changes)


class HistoricalProvenanceTests(unittest.TestCase):
    def test_full_window_analysis_requires_a_frozen_matching_snapshot(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            data_path = directory / "study.csv"
            historical_fixture().to_csv(data_path, index=False)
            record = json.loads(PROCEDURE_PATH.read_text())
            record["full_study_sha256_lf"] = hashlib.sha256(data_path.read_bytes()).hexdigest()
            procedure_path = directory / "procedure.json"
            procedure_path.write_text(json.dumps(record))
            result = history.verify_historical_snapshot(data_path, procedure_path)
            self.assertEqual(result["status"], "frozen")
            data_path.write_bytes(data_path.read_bytes() + b"\n")
            with self.assertRaisesRegex(ValueError, "snapshot"):
                history.verify_historical_snapshot(data_path, procedure_path)
            record["status"] = "draft"
            procedure_path.write_text(json.dumps(record))
            with self.assertRaises(ValueError):
                history.verify_historical_snapshot(data_path, procedure_path)

    def test_report_is_rescored_and_tampered_metrics_or_exports_are_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            data_path, procedure_path, forecasts, report_path = _frozen_report_fixture(directory)
            saved = json.loads(report_path.read_text())
            checked = history.verify_historical_test_report(report_path, data_path, procedure_path)
            self.assertEqual(checked["models"], saved["models"])
            saved["models"]["ridge"]["overall"]["mae_cents_per_kwh"] += 10
            report_path.write_text(json.dumps(saved))
            with self.assertRaisesRegex(ValueError, "scores"):
                history.verify_historical_test_report(report_path, data_path, procedure_path)
            evaluate_prediction_files([forecasts], data_path, "test", report_path)
            forecasts.write_bytes(forecasts.read_bytes() + b"\n")
            with self.assertRaisesRegex(ValueError, "checksum"):
                history.verify_historical_test_report(report_path, data_path, procedure_path)

    def test_relabeling_baseline_predictions_as_frozen_ridge_is_rejected_despite_consistent_scores(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            data_path, procedure_path, forecasts, report_path = _frozen_report_fixture(directory)
            table = pd.read_csv(forecasts)
            seasonal = table.loc[table.model_id.eq("seasonal_naive")].set_index("target_month")
            is_ridge = table.model_id.eq("ridge")
            table.loc[is_ridge, "predicted_price_cents_kwh"] = table.loc[is_ridge, "target_month"].map(
                seasonal.predicted_price_cents_kwh).to_numpy()
            table.to_csv(forecasts, index=False)
            evaluate_prediction_files([forecasts], data_path, "test", report_path)
            with self.assertRaisesRegex(ValueError, "frozen|procedure|forecast"):
                history.verify_historical_test_report(report_path, data_path, procedure_path)

    def test_cli_requests_a_real_scoring_report_before_attempting_to_read_cached_data(self):
        script = Path(__file__).resolve().parents[1] / "scripts/build_historical_case_study.py"
        result = subprocess.run([sys.executable, str(script)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn("--test-report", result.stderr)

    def test_pjm_context_rejects_duplicate_years_or_changed_population_labels(self):
        data = pd.DataFrame([dict(year=year, zone="DOM Energy", metric="Historical July Peak",
                                  provider="Dominion Energy", historical_july_peak_mw=100,
                                  geographic_mapping="context_only_unverified_utility_crosswalk")
                             for year in range(2017, 2026)])
        self.assertEqual(len(history.validate_historical_pjm(data)), 9)
        duplicate = pd.concat([data, data.iloc[:1]])
        wrong_provider = data.copy()
        wrong_provider.loc[0, "provider"] = "Other utility"
        bad_value = data.copy()
        bad_value.loc[0, "historical_july_peak_mw"] = -1
        for frame in [duplicate, wrong_provider, bad_value]:
            with self.assertRaises(ValueError):
                history.validate_historical_pjm(frame)


class HistoricalDocumentTests(unittest.TestCase):
    def test_exported_pdfs_are_identical_across_clock_and_staging_directory_changes(self):
        from PIL import Image
        from capstone.history_documents import write_historical_documents

        data = historical_fixture()
        data.loc[data.period.eq("2025-10"), "cpi_u"] = np.nan
        annual = history.annual_case_table(data)
        demand = pd.DataFrame([dict(year=year, measure="billing_demand", value_mw=100 * (year - 2012))
                               for year in range(2013, 2026)])
        pjm = pd.DataFrame([dict(year=year, historical_july_peak_mw=100) for year in range(2017, 2026)])
        summary = history.summarize_case(annual, demand, pjm)
        summary.update(reported_annual_price_change_pct=31.9, maximum_revenue_source_difference_pct=1.37,
                       maximum_revenue_source_difference_year=2017, year_2017_revenue_difference_pct=1.37)
        report = {"models": {key: {"overall": {"mae_cents_per_kwh": mae, "rmse_cents_per_kwh": mae + 0.1}}
                             for key, mae in [("ridge", 0.7), ("seasonal_naive", 0.85), ("last_released", 0.9)]}}
        with tempfile.TemporaryDirectory() as temporary, patch.dict(os.environ, {"SOURCE_DATE_EPOCH": ""}):
            root = Path(temporary)
            results = []
            for i, timestamp in enumerate([1704067200, 1735689600]):
                output = root / str(i)
                output.mkdir()
                figures = {}
                for name in ["annual_prices", "residential_usage", "data_center_context", "household_scenarios"]:
                    path = output / (name + ".png")
                    Image.new("RGB", (900, 740 if name == "data_center_context" else 470), "white").save(path)
                    figures[name] = path
                with patch("reportlab.lib.utils.time.time", return_value=timestamp):
                    written = write_historical_documents(annual, summary, history.household_cost_scenarios(),
                                                         figures, report, output)
                results.append({key: path.read_bytes() for key, path in written.items()})
            self.assertEqual(results[0]["report_pdf"], results[1]["report_pdf"])
            self.assertEqual(results[0]["poster_pdf"], results[1]["poster_pdf"])


class HistoricalPublicationTests(unittest.TestCase):
    def test_manifest_bytes_do_not_depend_on_directory_enumeration_order(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            files = [root / "a.csv", root / "z.csv"]
            for path in files:
                path.write_text(path.name)
            manifests = []
            for order in [files, files[::-1]]:
                with patch.object(Path, "iterdir", return_value=iter(order)):
                    manifests.append(json.dumps(history._historical_artifact_hashes(root)))
            self.assertEqual(manifests[0], manifests[1])

    def test_identical_first_publication_race_reuses_the_winner_without_overwriting_it(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            staging, destination = root / "staging", root / "published"
            staging.mkdir()
            (staging / "annual.csv").write_bytes(b"year,price\n2017,10\n")

            def another_process_wins(path, target):
                target.mkdir()
                (target / "annual.csv").write_bytes((path / "annual.csv").read_bytes())
                raise FileExistsError("Another first publication completed")

            with patch.object(Path, "rename", another_process_wins):
                history._publish_historical_generation(staging, destination)
            self.assertEqual((destination / "annual.csv").read_bytes(), b"year,price\n2017,10\n")
            (staging / "annual.csv").write_bytes(b"different")
            with self.assertRaises(ValueError):
                history._publish_historical_generation(staging, destination)
            self.assertEqual((destination / "annual.csv").read_bytes(), b"year,price\n2017,10\n")


if __name__ == "__main__":
    unittest.main()

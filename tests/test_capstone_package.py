import ast
from pathlib import Path
import sys
import tempfile
import unittest

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import capstone
from capstone import display, forecasting, ridge
from capstone.evaluation import evaluate_predictions
from test_ridge_model import synthetic_study

PACKAGE = Path(capstone.__file__).parent


def public_definitions():
    """Map each public top-level name (def, class or constant) to the modules that define it."""
    owners = {}
    for path in sorted(PACKAGE.glob("*.py")):
        if path.name == "__init__.py":
            continue
        for node in ast.parse(path.read_text(encoding="utf-8")).body:
            names = []
            if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
                names = [node.name]
            elif isinstance(node, ast.Assign):
                names = [target.id for target in node.targets if isinstance(target, ast.Name)]
            for name in names:
                if not name.startswith("_"):
                    owners.setdefault(name, []).append(path.name)
    return owners


class PackageApiTests(unittest.TestCase):
    def test_no_public_name_is_defined_in_two_modules(self):
        repeated = {name: modules for name, modules in public_definitions().items() if len(modules) > 1}
        self.assertEqual(repeated, {})

    def test_every_export_resolves_and_is_listed_once(self):
        self.assertEqual(len(capstone.__all__), len(set(capstone.__all__)))
        self.assertEqual([name for name in capstone.__all__ if not hasattr(capstone, name)], [])

    def test_every_public_function_is_reachable_from_the_package_or_is_a_command_line_entry(self):
        unreachable = [name for name in public_definitions()
                       if not hasattr(capstone, name) and not name.startswith("cli_")]
        # helpers that are deliberately module-level only
        allowed = {"read_manifest", "GasTable", "MONTHS", "RAW_DIR", "PROCESSED_DIR", "LEGACY_EIA861M_DIR",
                   "HOUR_FORMAT", "EIA_REGION_DATA_URL", "SOURCE_COLUMNS", "OUTPUT_COLUMNS", "MONTHLY_SHEET_NAME",
                   "ridge_config_id", "ridge_candidate_configs", "forecast_origin_for", "study_series",
                   "write_run_files", "read_hourly_cache", "write_hourly_cache", "validate_monthly_snapshot",
                   "validate_annual_snapshot", "PARTITION_PURPOSE"}
        self.assertEqual(sorted(set(unreachable) - allowed), [])

    def test_script_wrappers_only_forward_to_the_package(self):
        for path in (PACKAGE.parent / "scripts").glob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            defined = [node.name for node in tree.body if isinstance(node, (ast.FunctionDef, ast.ClassDef))]
            self.assertEqual(defined, [], f"{path.name} should contain no logic")


class ReadableOutputTests(unittest.TestCase):
    def setUp(self):
        self.protocol = forecasting.load_protocol()
        self.data = synthetic_study()

    def test_timeline_and_delays_are_small_tables(self):
        timeline = display.protocol_timeline()
        self.assertEqual(timeline.partition.tolist(), ["validation", "calibration", "test"])
        self.assertEqual(timeline.months.tolist(), [12, 12, 24])
        self.assertEqual(timeline.set_index("partition").loc["validation", "last_label_released"], "2022-03-31")
        self.assertEqual(display.release_delays().set_index("source").loc["electricity", "assumed_delay_months"], 3)

    def test_explain_inputs_marks_only_released_values_usable(self):
        table = display.explain_forecast_inputs(self.data, "2024-01").set_index("input")
        self.assertEqual(table.loc["Latest released price", "month_used"], "2023-09")
        self.assertEqual(table.loc["Natural gas, latest released", "month_used"], "2023-11")
        usable = table.usable_at_origin
        self.assertTrue(usable.drop("Previous month's price (cannot be used)").all())
        self.assertFalse(usable["Previous month's price (cannot be used)"])

    def test_explanation_identifies_missing_cpi_fallback_and_frozen_inputs(self):
        procedure = dict(target_form="yoy_change", feature_groups=["cpi"], alpha=30.0)
        table = display.explain_forecast_inputs(self.data, "2025-12", procedure=procedure)
        nominal = table.loc[table.input.eq("CPI-U, latest released")].iloc[0]
        self.assertEqual(nominal.month_used, "2025-10")
        self.assertFalse(nominal.usable_at_origin)
        cpi_used = table.loc[table.input.str.startswith("CPI-U") & table.used_by_frozen_model]
        self.assertEqual(set(cpi_used.month_used), {"2025-09", "2024-09"})
        self.assertFalse(table.loc[table.input.str.startswith("Natural gas"), "used_by_frozen_model"].any())
        expected = 100 * (self.data.set_index("period").loc["2025-09", "cpi_u"] /
                          self.data.set_index("period").loc["2024-09", "cpi_u"] - 1)
        self.assertAlmostEqual(table.attrs["cpi_inflation_12m"], expected)

    def test_scores_forecasts_and_selection_tables(self):
        development = self.data.loc[self.data.period.le("2021-12")]
        grid, _, predictions, coefficients = ridge.select_ridge_settings(development, self.protocol, "fixture")
        self.assertEqual(display.selection_table(grid, top=3)["rank"].tolist(), [1, 2, 3])
        baseline = forecasting.baseline_predictions(self.data, ["validation"], self.protocol, "fixture")
        both = pd.concat([baseline, predictions], ignore_index=True)
        report = evaluate_predictions(both, self.data, "validation", self.protocol)
        scores = display.scores_table(report)
        self.assertEqual(set(scores.model), {"last_released", "seasonal_naive", "ridge"})
        self.assertTrue(scores.MAE.is_monotonic_increasing)
        self.assertEqual(scores.set_index("model").loc["seasonal_naive", "MAE_vs_seasonal_naive_pct"], 0)
        self.assertEqual(display.scores_by_group(report, "by_season").columns.tolist(), ["cool", "warm"])
        paired = display.paired_summary(report)
        self.assertEqual(set(paired.baseline_id), {"last_released", "seasonal_naive"})
        self.assertEqual(len(display.forecast_table(both)), 36)
        self.assertIn("coef_price_yoy_recent", coefficients.columns)
        self.assertIn("price_yoy_recent", display.coefficient_table(coefficients).feature.tolist())

    def test_plot_runs_without_a_display(self):
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        baseline = forecasting.baseline_predictions(self.data, ["validation"], self.protocol, "fixture")
        figure = display.plot_forecasts(baseline)
        self.assertEqual(len(figure.axes), 1)
        plt.close(figure)


class NotebookWorkflowTests(unittest.TestCase):
    """The notebook-style calls, end to end, on an invented series (not research data)."""

    def test_functions_return_results_and_write_expected_files(self):
        data = synthetic_study()
        data["customers"] = 2_500_000
        data["sales_mwh"] = 1_000_000.0
        data["revenue_thousand_usd"] = data.price_cents_per_kwh * data.sales_mwh / 100
        data["kwh_per_customer"] = 1000 * data.sales_mwh / data.customers
        data["real_price_2017_cents_per_kwh"] = data.price_cents_per_kwh * 245 / data.cpi_u
        with tempfile.TemporaryDirectory() as directory:
            directory = Path(directory)
            full, development = directory / "study_monthly.csv", directory / "study_development.csv"
            data.to_csv(full, index=False)
            data.loc[data.period.le("2021-12")].to_csv(development, index=False)
            self.assertEqual(len(capstone.load_study_table("development", directory)), 60)
            with self.assertRaises(ValueError):
                capstone.load_study_table("everything", directory)
            explored = capstone.run_exploration(development, directory / "eda")
            self.assertEqual(sorted(explored["figures"]),
                             ["price_trend", "price_vs_usage", "seasonal_profile", "yoy_change_vs_gas"])
            with self.assertRaisesRegex(ValueError, "past"):
                capstone.run_exploration(full, directory / "eda_full")
            frozen = capstone.freeze_ridge_procedure(development, directory / "ridge", directory / "procedure.json")
            self.assertEqual(len(frozen["grid"]), 24)
            self.assertEqual(frozen["procedure"]["status"], "frozen")
            with self.assertRaisesRegex(ValueError, "already exists"):
                capstone.freeze_ridge_procedure(development, directory / "ridge", directory / "procedure.json")
            forecasts = capstone.run_frozen_forecasts(full, directory / "ridge", directory / "procedure.json")
            self.assertEqual((len(forecasts["calibration"]), len(forecasts["test"])), (12, 24))
            self.assertEqual(forecasts["validation_check"], "identical to frozen selection export")
            baselines = capstone.export_baseline_run(full, directory / "baselines",
                                                     ["validation", "calibration", "test"])
            report = capstone.evaluate_prediction_files([baselines["files"]["test"], forecasts["files"]["test"]],
                                                        full, "test", directory / "test_metrics.json")
            scores = capstone.scores_table(report)
            self.assertEqual(set(scores.model), {"last_released", "seasonal_naive", "ridge"})
            self.assertTrue((directory / "test_metrics.json").exists())

    def test_frozen_procedure_survives_windows_line_endings(self):
        """A CRLF checkout of the Ridge code must still match the fingerprint recorded at freeze time."""
        with tempfile.TemporaryDirectory() as directory:
            unix, windows = Path(directory) / "unix.py", Path(directory) / "windows.py"
            unix.write_bytes(b"a = 1\nb = 2\n")
            windows.write_bytes(b"a = 1\r\nb = 2\r\n")
            self.assertEqual(capstone.source_hash(unix), capstone.source_hash(windows))


if __name__ == "__main__":
    unittest.main()

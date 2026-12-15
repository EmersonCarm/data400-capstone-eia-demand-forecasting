"""Regression checks against the team's captured sources and published runs.

Skipped when the local (git-ignored) data are absent, e.g. on a fresh clone. They fail if
code changes would silently alter the recorded study table, frozen model or historical run.
"""

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from capstone.combination import COMBINATION_ID, combination_reports
from capstone.files import file_sha256, source_hash
from capstone.forecasting import load_protocol
from capstone.history import verify_historical_snapshot
from capstone.history_figures import make_historical_figures
from capstone.paths import MONTHLY_DIR, MONTHLY_SOURCES_DIR, PROCEDURE_PATH
from capstone.ridge import load_frozen_procedure
from capstone.study import build_study

STUDY = MONTHLY_DIR / "study_monthly.csv"
QUALITY = MONTHLY_DIR / "quality.json"
HISTORICAL = MONTHLY_DIR / "historical" / "current.json"


def historical_run():
    return MONTHLY_DIR / "historical" / json.loads(HISTORICAL.read_text())["directory"]


@unittest.skipUnless((MONTHLY_SOURCES_DIR / "manifest.json").exists() and QUALITY.exists(),
                     "captured monthly sources not present")
class CapturedStudyTests(unittest.TestCase):
    def test_rebuild_from_captured_sources_matches_recorded_study_table(self):
        data, _, _, _ = build_study(MONTHLY_SOURCES_DIR)
        recorded = json.loads(QUALITY.read_text())["output_sha256"]["study_monthly.csv"]
        self.assertEqual(hashlib.sha256(data.to_csv(index=False).encode()).hexdigest(), recorded)


@unittest.skipUnless(STUDY.exists(), "study table not built")
class FrozenProcedureTests(unittest.TestCase):
    def test_frozen_procedure_still_matches_code_protocol_and_study(self):
        load_frozen_procedure(PROCEDURE_PATH, load_protocol())
        verify_historical_snapshot(STUDY)


PARTITIONS = ("validation", "calibration", "test")


def verified_forecast_files():
    """Baseline and frozen Ridge files whose test report the published historical run verified."""
    wanted = json.loads((historical_run() / "run.json").read_text())["inputs"]["test_report"]
    report = next(p for p in (MONTHLY_DIR / "ridge" / "frozen").glob("*/evaluation/test_metrics.json")
                  if file_sha256(p) == wanted)
    verified = set(json.loads(report.read_text())["prediction_files_sha256"].values())
    base_dir = next(p.parent for p in (MONTHLY_DIR / "baselines").glob("*/baseline_test.csv")
                    if file_sha256(p) in verified)
    return ({p: base_dir / f"baseline_{p}.csv" for p in PARTITIONS},
            {p: report.parents[1] / f"ridge_{p}.csv" for p in PARTITIONS})


def run_notebook_cell(cell_id, **names):
    import capstone
    notebook = Path(__file__).resolve().parents[1] / "notebooks" / "capstone_walkthrough.ipynb"
    cells = json.loads(notebook.read_text())["cells"]
    shown = []
    exec("".join(next(c["source"] for c in cells if c.get("id") == cell_id)),
         dict(cap=capstone, pd=pd, display=shown.append, print=lambda *args: None, **names))
    return shown


@unittest.skipUnless(HISTORICAL.exists() and STUDY.exists(), "published runs not present")
class ExploratoryForecastTests(unittest.TestCase):
    def test_ridge_latest_price_average_on_the_verified_files(self):
        baseline_files, ridge_files = verified_forecast_files()
        reports = combination_reports(baseline_files, ridge_files)
        mae = {p: {m: r["overall"]["mae_cents_per_kwh"] for m, r in reports[p]["models"].items()} for p in PARTITIONS}
        self.assertAlmostEqual(mae["test"]["ridge"], 0.6940, places=4)
        self.assertAlmostEqual(mae["test"][COMBINATION_ID], 0.6436, places=4)
        self.assertAlmostEqual(mae["validation"][COMBINATION_ID], 0.6278, places=4)
        self.assertAlmostEqual(mae["calibration"][COMBINATION_ID], 0.8606, places=4)
        shown = run_notebook_cell("combination", base={"files": baseline_files}, ridge={"files": ridge_files})
        self.assertEqual(shown[2].model.iloc[0], COMBINATION_ID)

    def test_classical_forecasts_on_the_captured_study(self):
        from capstone.classical import CLASSICAL_COMBINATION_ID, classical_predictions, with_calibrated_bands
        from capstone.evaluation import evaluate_predictions
        protocol, data = load_protocol(), pd.read_csv(STUDY)
        predictions = with_calibrated_bands(classical_predictions(data, PARTITIONS, protocol), data, protocol)
        test = evaluate_predictions(predictions, data, "test", protocol)["models"]
        validation = evaluate_predictions(predictions, data, "validation", protocol)["models"]
        self.assertAlmostEqual(test[CLASSICAL_COMBINATION_ID]["overall"]["mae_cents_per_kwh"], 0.6281, places=4)
        self.assertEqual(test[CLASSICAL_COMBINATION_ID]["overall"]["interval_covered_months"], 22)
        self.assertAlmostEqual(test["ets_additive"]["overall"]["mae_cents_per_kwh"], 0.6145, places=4)
        self.assertAlmostEqual(validation["theta"]["overall"]["mae_cents_per_kwh"], 0.2977, places=4)
        baseline_files, ridge_files = verified_forecast_files()
        shown = run_notebook_cell("classical", base={"files": baseline_files}, ridge={"files": ridge_files})
        self.assertEqual(len(shown), 3)
        self.assertIn(CLASSICAL_COMBINATION_ID, set(shown[2].model))


@unittest.skipUnless(HISTORICAL.exists(), "historical run not published")
class PublishedHistoricalRunTests(unittest.TestCase):
    def test_history_code_is_unchanged_since_the_published_run(self):
        package = Path(__file__).resolve().parents[1] / "capstone"
        manifest = json.loads((historical_run() / "run.json").read_text())
        self.assertEqual(manifest["code_sha256"], source_hash(*sorted(package.glob("history*.py"))))

    def test_figures_render_from_published_tables(self):
        import matplotlib
        matplotlib.use("Agg")
        run = historical_run()
        tables = {name: pd.read_csv(run / f"{name}.csv")
                  for name in ("historical_annual", "data_center_history", "pjm_context", "household_scenarios")}
        monthly = pd.read_csv(STUDY, dtype={"period": "string"})
        with tempfile.TemporaryDirectory() as temporary:
            saved = make_historical_figures(monthly, tables["historical_annual"], tables["data_center_history"],
                                            tables["pjm_context"], tables["household_scenarios"], temporary)
            self.assertEqual(sorted(saved), ["annual_prices", "data_center_context", "household_scenarios",
                                             "residential_usage"])
            self.assertTrue(all(path.stat().st_size > 10_000 for path in saved.values()))


if __name__ == "__main__":
    unittest.main()

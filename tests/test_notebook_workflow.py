import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import capstone as cap
from capstone import ridge
from test_ridge_model import synthetic_study


ROOT = Path(__file__).resolve().parents[1]
NOTEBOOK = ROOT / "notebooks" / "capstone_walkthrough.ipynb"


class NotebookWorkflowTests(unittest.TestCase):
    def test_development_loader_rejects_mislabeled_held_out_rows(self):
        data = synthetic_study()
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            data.loc[data.period.eq("2024-01")].to_csv(directory / "study_development.csv", index=False)
            with self.assertRaisesRegex(ValueError, "past"):
                cap.load_study_table("development", directory)

    def test_full_loader_requires_the_complete_study_calendar(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            synthetic_study().iloc[:-1].to_csv(directory / "study_monthly.csv", index=False)
            with self.assertRaises(ValueError):
                cap.load_study_table("full", directory)

    def test_missing_frozen_record_does_not_start_model_selection(self):
        cells = json.loads(NOTEBOOK.read_text())["cells"]
        source = next("".join(cell["source"]) for cell in cells
                      if cell["cell_type"] == "code" and "cap.procedure_summary(" in "".join(cell["source"]))
        with tempfile.TemporaryDirectory() as temporary:
            missing = Path(temporary) / "procedure.json"
            reselect = AssertionError("Unexpected model reselection")
            with patch.object(cap, "PROCEDURE_PATH", missing), \
                    patch.object(cap, "freeze_ridge_procedure", side_effect=reselect), \
                    self.assertRaises(FileNotFoundError):
                exec(compile(source, "notebook_frozen_procedure", "exec"), {"cap": cap})

    def test_startup_finds_the_package_from_the_notebooks_directory(self):
        cells = json.loads(NOTEBOOK.read_text())["cells"]
        source = next("".join(cell["source"]) for cell in cells if cell["cell_type"] == "code")
        result = subprocess.run([sys.executable, "-c", source], cwd=ROOT / "notebooks", capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(str(ROOT), result.stdout)

    def test_frozen_run_exposes_verified_validation_for_independent_scoring(self):
        data = synthetic_study()
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            full, development = directory / "full.csv", directory / "development.csv"
            data.to_csv(full, index=False)
            data.iloc[:60].to_csv(development, index=False)
            procedure = directory / "procedure.json"
            chosen = dict(target_form="yoy_change", feature_groups=["cpi"], alpha=30.0)
            with patch.object(ridge, "ridge_candidate_configs", return_value=iter([chosen])):
                frozen = cap.freeze_ridge_procedure(development, directory / "ridge", procedure)
            result = cap.run_frozen_forecasts(full, directory / "ridge", procedure)
            self.assertIn("validation", result["files"])
            predictions = cap.read_prediction_exports([result["files"]["validation"]])
            report = cap.evaluate_predictions(predictions, data, "validation", cap.load_protocol())
            self.assertEqual(report["models"]["ridge"]["overall"]["months"], 12)
            self.assertEqual(cap.file_sha256(result["files"]["validation"]),
                             frozen["procedure"]["selection"]["ridge_validation_sha256"])

    def test_runtime_changes_create_distinct_immutable_forecast_runs(self):
        data = synthetic_study()
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            full, development = directory / "full.csv", directory / "development.csv"
            data.to_csv(full, index=False)
            data.iloc[:60].to_csv(development, index=False)
            procedure = directory / "procedure.json"
            chosen = dict(target_form="yoy_change", feature_groups=["cpi"], alpha=30.0)
            with patch.object(ridge, "ridge_candidate_configs", return_value=iter([chosen])):
                cap.freeze_ridge_procedure(development, directory / "ridge", procedure)
            with patch.object(ridge, "runtime_metadata", return_value={"git_revision": "first"}):
                first = cap.run_frozen_forecasts(full, directory / "ridge", procedure)
            original = (first["output_dir"] / "run.json").read_bytes()
            with patch.object(ridge, "runtime_metadata", return_value={"git_revision": "second"}):
                second = cap.run_frozen_forecasts(full, directory / "ridge", procedure)
            self.assertNotEqual(first["run_id"], second["run_id"])
            self.assertEqual((first["output_dir"] / "run.json").read_bytes(), original)

    def test_facility_demand_cell_runs_and_reproduces_the_plan_example(self):
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        cells = json.loads(NOTEBOOK.read_text())["cells"]
        source = next("".join(cell["source"]) for cell in cells if cell.get("id") == "facility-demand")
        shown = []
        namespace = dict(cap=cap, display=shown.append)
        exec(source, namespace)
        plt.close("all")
        self.assertAlmostEqual(namespace["flat"].energy_mwh.sum(), 613_200)
        self.assertEqual(list(shown[0].year), [2027, 2028, 2029])


if __name__ == "__main__":
    unittest.main()

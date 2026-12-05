"""Retrospective price/use summaries and illustrative household cost scenarios.

Annual prices use summed revenue and sales. Full-year inflation-adjusted prices
remain missing if any CPI month is missing. Data-center context is descriptive.
"""

import argparse
import hashlib
from importlib.metadata import version
import json
from pathlib import Path
import platform
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd

from .audit import build_annual_audit
from .baselines import export_baseline_run
from .evaluation import evaluate_prediction_files, read_prediction_exports
from .files import atomic_write, file_sha256, source_hash
from .forecasting import load_protocol, protocol_hash, runtime_metadata, validate_prices
from .paths import ANNUAL_SOURCES_DIR, MONTHLY_DIR, PROCEDURE_PATH, ROOT
from .ridge import load_frozen_procedure, run_frozen_forecasts


def annual_case_table(data):
    """Summarize the complete VA study, retaining CPI coverage and customer-stock units."""
    data = validate_prices(data, load_protocol())
    for field in ("revenue_thousand_usd", "sales_mwh", "customers", "cpi_u"):
        if field not in data:
            raise ValueError(f"Missing historical field: {field}.")
        values = pd.to_numeric(data[field], errors="raise").to_numpy(dtype=float, na_value=np.nan)
        valid = np.isfinite(values) & (values > 0)
        if field == "cpi_u":
            valid |= np.isnan(values)
        if not valid.all():
            raise ValueError(f"Expected positive finite {field}, with missing values allowed only for CPI.")
        data[field] = values
    if not np.allclose(data.price_cents_per_kwh, 100 * data.revenue_thousand_usd / data.sales_mwh,
                       rtol=1e-10, atol=1e-12):
        raise ValueError("Monthly price does not reconcile with revenue and sales units.")
    data["year"] = data.period.str[:4].astype(int)
    base = data.loc[data.year.eq(2017), "cpi_u"]
    if base.notna().sum() != 12:
        raise ValueError("The 2017 CPI base requires all twelve observations.")
    data["real_revenue_2017_thousand_usd"] = data.revenue_thousand_usd * base.mean() / data.cpi_u
    annual = data.groupby("year", as_index=False).agg(
        months=("period", "size"), revenue_thousand_usd=("revenue_thousand_usd", "sum"),
        sales_mwh=("sales_mwh", "sum"), mean_customers=("customers", "mean"),
        customer_months=("customers", "sum"), cpi_months=("cpi_u", "count"),
        real_revenue_2017_thousand_usd=("real_revenue_2017_thousand_usd", "sum"))
    annual["nominal_price_cents_per_kwh"] = 100 * annual.revenue_thousand_usd / annual.sales_mwh
    annual["real_price_2017_cents_per_kwh"] = 100 * annual.real_revenue_2017_thousand_usd / annual.sales_mwh
    incomplete = annual.cpi_months.ne(annual.months)
    annual.loc[incomplete, ["real_revenue_2017_thousand_usd", "real_price_2017_cents_per_kwh"]] = np.nan
    annual["mean_monthly_kwh_per_customer"] = 1000 * annual.sales_mwh / annual.customer_months
    annual["annual_kwh_per_average_customer"] = 1000 * annual.sales_mwh / annual.mean_customers
    return annual


def household_cost_scenarios(usage_kwh=(500, 1000, 1500), price_changes_cents=(-1, 0.5, 1, 2)):
    """Convert specified price changes into expenditure changes at fixed monthly usage.

Annual values assume the same usage and price change for all twelve months.
These are arithmetic scenarios, not predictions of a tariff or data-center effect.
"""
    usage, changes = np.asarray(list(usage_kwh), dtype=float), np.asarray(list(price_changes_cents), dtype=float)
    if (not len(usage) or not len(changes) or usage.ndim != 1 or changes.ndim != 1
            or not np.isfinite(usage).all() or not np.isfinite(changes).all()
            or (usage < 0).any() or len(np.unique(usage)) != len(usage)
            or len(np.unique(changes)) != len(changes)):
        raise ValueError("Use nonempty, unique, finite assumptions and nonnegative electricity use.")
    rows = []
    for amount in usage:
        for change in changes:
            with np.errstate(over="ignore", invalid="ignore"):
                monthly = amount * change / 100
                yearly = monthly * 12
            if not np.isfinite([monthly, yearly]).all():
                raise ValueError("Scenario assumptions produce nonfinite expenditure changes.")
            rows.append(dict(usage_kwh=float(amount), price_change_cents_per_kwh=float(change),
                             monthly_change_usd=float(monthly), annual_change_usd=float(yearly)))
    return pd.DataFrame(rows)


def summarize_case(annual, history, pjm):
    """Describe endpoint changes on explicit calendars without estimating causal effects."""
    annual = annual.sort_values("year").reset_index(drop=True)
    first, last = annual.iloc[0], annual.iloc[-1]
    real = annual.dropna(subset=["real_price_2017_cents_per_kwh"])
    billing = history.loc[history.measure.eq("billing_demand") & history.year.between(first.year, last.year)]
    billing = billing.sort_values("year")
    pjm = pjm.sort_values("year")
    if real.empty or billing.empty or pjm.empty:
        raise ValueError("Historical summaries require complete-year real prices and demand context.")

    def change(start, end):
        return float(100 * (end / start - 1))

    return dict(
        study_start=int(first.year), study_end=int(last.year),
        first_nominal_price=float(first.nominal_price_cents_per_kwh),
        last_nominal_price=float(last.nominal_price_cents_per_kwh),
        nominal_price_change_pct=change(first.nominal_price_cents_per_kwh, last.nominal_price_cents_per_kwh),
        real_comparison_start=int(real.iloc[0].year), real_comparison_end=int(real.iloc[-1].year),
        first_real_price=float(real.iloc[0].real_price_2017_cents_per_kwh),
        last_real_price=float(real.iloc[-1].real_price_2017_cents_per_kwh),
        real_price_change_pct=change(real.iloc[0].real_price_2017_cents_per_kwh,
                                   real.iloc[-1].real_price_2017_cents_per_kwh),
        first_monthly_use_kwh=float(first.mean_monthly_kwh_per_customer),
        last_monthly_use_kwh=float(last.mean_monthly_kwh_per_customer),
        usage_change_pct=change(first.mean_monthly_kwh_per_customer, last.mean_monthly_kwh_per_customer),
        incomplete_cpi_years=annual.loc[annual.cpi_months.lt(12), ["year", "cpi_months"]].astype(int).to_dict("records"),
        data_center_start_year=int(billing.iloc[0].year), data_center_end_year=int(billing.iloc[-1].year),
        data_center_billing_first_mw=float(billing.iloc[0].value_mw),
        data_center_billing_last_mw=float(billing.iloc[-1].value_mw),
        data_center_billing_change_pct=change(billing.iloc[0].value_mw, billing.iloc[-1].value_mw),
        pjm_start_year=int(pjm.iloc[0].year), pjm_end_year=int(pjm.iloc[-1].year),
        pjm_peak_first_mw=float(pjm.iloc[0].historical_july_peak_mw),
        pjm_peak_last_mw=float(pjm.iloc[-1].historical_july_peak_mw),
        interpretation="Separate retrospective trends; provider-to-VA allocation is unverified. No causal effect is estimated.")


def annual_source_sensitivity(reported, reconciliation):
    """Describe both annual-source endpoints and the observed years of source differences."""
    reported = reported.sort_values("year")
    differences = reconciliation.sort_values("year")
    largest = differences.loc[differences.revenue_difference_pct.abs().idxmax()]
    year_2017 = differences.loc[differences.year.eq(2017), "revenue_difference_pct"]
    if len(year_2017) != 1:
        raise ValueError("The annual-source sensitivity requires the separate 2017 comparison.")
    return dict(reported_annual_first_price=float(reported.iloc[0].price_cents_per_kwh),
                reported_annual_last_price=float(reported.iloc[-1].price_cents_per_kwh),
                reported_annual_price_change_pct=float(100 * (reported.iloc[-1].price_cents_per_kwh /
                                                            reported.iloc[0].price_cents_per_kwh - 1)),
                maximum_revenue_source_difference_pct=float(abs(largest.revenue_difference_pct)),
                maximum_revenue_source_difference_year=int(largest.year),
                year_2017_revenue_difference_pct=float(year_2017.iloc[0]))


def verify_historical_snapshot(data_path, procedure_path=PROCEDURE_PATH):
    """Require the fixed procedure and approved full study before retrospective analysis."""
    procedure = load_frozen_procedure(procedure_path, load_protocol())
    digest = hashlib.sha256(Path(data_path).read_bytes().replace(b"\r\n", b"\n")).hexdigest()
    if not procedure.get("full_study_sha256_lf") or digest != procedure["full_study_sha256_lf"]:
        raise ValueError("Historical analysis requires the approved study snapshot; source revisions are a separate analysis.")
    return procedure


def validate_historical_pjm(data):
    """Keep the exact annual provider/metric population and reject changed context labels."""
    fields = {"year", "zone", "metric", "provider", "historical_july_peak_mw", "geographic_mapping"}
    if not fields.issubset(data.columns):
        raise ValueError("Missing PJM historical context fields.")
    frame = data.copy().sort_values("year").reset_index(drop=True)
    values = pd.to_numeric(frame.historical_july_peak_mw, errors="raise")
    if (frame.year.tolist() != list(range(2017, 2026))
            or not frame.zone.eq("DOM Energy").all()
            or not frame.metric.eq("Historical July Peak").all()
            or not frame.provider.eq("Dominion Energy").all()
            or not frame.geographic_mapping.eq("context_only_unverified_utility_crosswalk").all()
            or values.isna().any() or not (np.isfinite(values) & values.gt(0)).all()):
        raise ValueError("PJM context must retain its nine historical provider years, metric and unverified mapping.")
    frame["historical_july_peak_mw"] = values
    return frame


def verify_historical_test_report(report_path, data_path, procedure_path=PROCEDURE_PATH):
    """Rescore exports and bind their values/bounds to the frozen model and fixed baselines."""
    saved = json.loads(Path(report_path).read_text())
    if (saved.get("partition") != "test"
            or saved.get("protocol_sha256") != protocol_hash(load_protocol())
            or saved.get("source_sha256") != file_sha256(data_path)):
        raise ValueError("Test report source or protocol differs from the historical study.")
    recorded = saved.get("prediction_files_sha256", {})
    if not recorded:
        raise ValueError("Test report has no saved forecast exports to verify.")
    paths = []
    for name, digest in recorded.items():
        path = Path(name)
        if not path.is_absolute():
            path = ROOT / path
        if file_sha256(path) != digest:
            raise ValueError("A test forecast export checksum differs from its report.")
        paths.append(path)
    checked = evaluate_prediction_files(paths, data_path, "test")
    if (set(checked["models"]) != {"ridge", "last_released", "seasonal_naive"}
            or checked["models"] != saved.get("models")):
        raise ValueError("Saved test scores do not match independent rescoring of the forecast exports.")
    submitted = read_prediction_exports(paths).sort_values(["model_id", "target_month"]).reset_index(drop=True)
    with TemporaryDirectory(prefix="data400-forecast-verification-") as temporary:
        directory = Path(temporary)
        replay = run_frozen_forecasts(data_path, directory / "ridge", procedure_path)
        baseline = export_baseline_run(data_path, directory / "baselines", ["test"])
        expected = read_prediction_exports([replay["files"]["test"], baseline["files"]["test"]])
    expected = expected.sort_values(["model_id", "target_month"]).reset_index(drop=True)
    labels = ["model_id", "target_month", "origin", "training_label_cutoff", "state", "protocol_sha256"]
    numeric = ["utility_id", "horizon_months", "training_rows", "predicted_price_cents_kwh", "lower_bound", "upper_bound"]
    if (len(submitted) != len(expected)
            or any(not np.array_equal(submitted[field].astype(str), expected[field].astype(str)) for field in labels)
            or not np.allclose(submitted[numeric].to_numpy(dtype=float), expected[numeric].to_numpy(dtype=float),
                               rtol=0, atol=1e-12, equal_nan=True)):
        raise ValueError("Submitted forecasts or bounds do not reproduce the frozen procedure and fixed baselines.")
    return checked


def _historical_artifact_hashes(directory):
    return {path.name: file_sha256(path) for path in sorted(Path(directory).iterdir()) if path.is_file()}


def _publish_historical_generation(staging, destination):
    if not destination.exists():
        try:
            staging.rename(destination)
            return
        except OSError:
            if not destination.is_dir():
                raise
    for path in staging.iterdir():
        if not (destination / path.name).is_file() or path.read_bytes() != (destination / path.name).read_bytes():
            raise ValueError("Existing historical run differs; preserve it and review the inputs or environment.")


def run_historical_case_study(data_path=MONTHLY_DIR / "study_monthly.csv", source_dir=ANNUAL_SOURCES_DIR,
                              output_dir=MONTHLY_DIR / "historical", *, test_report_path, keep_open=False):
    """Publish the case study using verified inputs, fixed forecasts and immutable output runs."""
    from .history_figures import make_historical_figures
    from .history_documents import write_historical_documents

    data_path, source_dir, output_dir = Path(data_path), Path(source_dir), Path(output_dir)
    procedure = verify_historical_snapshot(data_path)
    quality_path = data_path.parent / "quality.json"
    quality = json.loads(quality_path.read_text())
    pjm_path = data_path.parent / "pjm_large_load_context.csv"
    if (file_sha256(data_path) != quality["output_sha256"]["study_monthly.csv"]
            or file_sha256(pjm_path) != quality["output_sha256"]["pjm_large_load_context.csv"]):
        raise ValueError("Historical table checksum differs from the source coverage report.")
    data = pd.read_csv(data_path, dtype={"period": "string"})
    annual = annual_case_table(data)
    pjm = validate_historical_pjm(pd.read_csv(pjm_path))
    reported, reconciliation, history, audit = build_annual_audit(data_path, source_dir)
    comparison = verify_historical_test_report(test_report_path, data_path)
    summary = summarize_case(annual, history, pjm)
    summary.update(annual_source_sensitivity(reported, reconciliation))
    summary.update(
        data_center_scope=audit["data_center_scope"], data_center_mapping=audit["data_center_mapping"],
        cpi_base="2017 annual mean; monthly revenue deflated before annual aggregation",
        annual_price_source="Sum of monthly EIA-861M residential revenue / sum of sales; annual EIA-861 retained as sensitivity",
        scenario_assumption="Fixed monthly kWh and specified cents/kWh change; annual totals assume twelve identical months. No facility effect, fixed charges or taxes estimated.")
    scenarios = household_cost_scenarios()
    runtime = dict(runtime_metadata(), platform=platform.platform(), matplotlib=version("matplotlib"),
                   reportlab=version("reportlab"))
    inputs = dict(study=file_sha256(data_path), quality=file_sha256(quality_path),
                  pjm=file_sha256(pjm_path), test_report=file_sha256(test_report_path),
                  annual_manifest=audit["annual_manifest_sha256"],
                  reference_metadata=audit["reference_metadata_sha256"],
                  procedure=file_sha256(PROCEDURE_PATH))
    code_hash = source_hash(*sorted(Path(__file__).parent.glob("history*.py")))
    identity = dict(inputs=inputs, code_sha256=code_hash, runtime=runtime)
    run_id = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()[:16]
    output_dir.mkdir(parents=True, exist_ok=True)
    destination = output_dir / "runs" / run_id
    destination.parent.mkdir(exist_ok=True)
    with TemporaryDirectory(prefix=".staging-", dir=destination.parent) as temporary:
        staging = Path(temporary)
        tables = {"historical_annual.csv": annual, "annual_source_comparison.csv": reconciliation,
                  "data_center_history.csv": history, "pjm_context.csv": pjm, "household_scenarios.csv": scenarios}
        for name, table in tables.items():
            (staging / name).write_text(table.to_csv(index=False, lineterminator="\n"), encoding="utf-8")
        for name, record in [("historical_summary.json", summary), ("test_comparison.json", comparison)]:
            (staging / name).write_text(json.dumps(record, indent=2, allow_nan=False) + "\n", encoding="utf-8")
        figures = make_historical_figures(data, annual, history, pjm, scenarios, staging, keep_open=keep_open)
        documents = write_historical_documents(annual, summary, scenarios, figures, comparison, staging)
        hashes = _historical_artifact_hashes(staging)
        manifest = dict(run_id=run_id, **identity, frozen_at=procedure["frozen_at"],
                        scope=summary["interpretation"], output_sha256=hashes)
        (staging / "run.json").write_text(json.dumps(manifest, indent=2, allow_nan=False) + "\n", encoding="utf-8")
        _publish_historical_generation(staging, destination)
    atomic_write(output_dir / "current.json", (json.dumps(dict(run_id=run_id, directory=f"runs/{run_id}"), indent=2) + "\n").encode())
    return dict(annual=annual, history=history, pjm=pjm, scenarios=scenarios, summary=summary,
                test_report=comparison, figures={name: destination / path.name for name, path in figures.items()},
                documents={name: destination / path.name for name, path in documents.items()},
                output_dir=destination, run_id=run_id)


def cli_build_historical_case_study():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=MONTHLY_DIR / "study_monthly.csv")
    parser.add_argument("--source-dir", type=Path, default=ANNUAL_SOURCES_DIR)
    parser.add_argument("--output-dir", type=Path, default=MONTHLY_DIR / "historical")
    parser.add_argument("--test-report", type=Path, required=True,
                        help="Path to test_metrics.json in the notebook's printed 'Saved reports' directory.")
    args = parser.parse_args()
    import matplotlib
    matplotlib.use("Agg")
    try:
        result = run_historical_case_study(args.data, args.source_dir, args.output_dir, test_report_path=args.test_report)
    except (OSError, ValueError, KeyError) as error:
        parser.error(str(error))
    print(result["annual"].round(3).to_string(index=False))
    print(f"Saved historical analysis and scenarios to {result['output_dir']}")

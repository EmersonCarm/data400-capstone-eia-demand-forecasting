"""Dominion VA residential electricity-price study: data, forecasting and scoring tools.

Everything is importable from here with one unique name per function, so a notebook can do::

    import capstone as cap

    cap.collect_monthly_sources()                 # download and verify the 15 sources (internet)
    tables = cap.build_monthly_tables()           # study tables + quality report
    dev = cap.load_study_table("development")     # 2017 to 2021 only, safe for exploration
    explored = cap.run_exploration()              # figures and tables
    procedure = cap.load_frozen_procedure(cap.PROCEDURE_PATH, cap.load_protocol())
    ridge = cap.run_frozen_forecasts()            # replay 12 validation + 12 calibration + 24 test forecasts
    base = cap.export_baseline_run(partitions=["validation", "calibration", "test"])
    report = cap.evaluate_prediction_files([...], partition="test")
    cap.scores_table(report)                      # readable result

The command-line scripts in ``scripts/`` call the same functions.
"""

from .annual import REFERENCE_METADATA, read_annual_sales, read_data_center_history
from .audit import build_annual_audit, publish_annual_audit, reconcile_annual
from .baselines import export_baseline_run
from .display import (coefficient_table, explain_forecast_inputs, forecast_table, manifest_table,
                      paired_summary, plot_forecasts, procedure_summary, protocol_timeline,
                      quality_summary, release_delays, scores_by_group, scores_table, selection_table)
from .evaluation import error_metrics, evaluate_prediction_files, evaluate_predictions, read_prediction_exports
from .explore import (check_development_only, development_annual_table, lagged_relationships,
                      make_exploration_figures, run_exploration)
from .files import atomic_write, file_sha256, source_hash
from .forecasting import (PREDICTION_COLUMNS, availability_dates, available_rows, baseline_predictions,
                          calibration_radii, load_protocol, origin_date, partition_months, protocol_hash,
                          require_available, runtime_metadata, training_rows, validate_predictions,
                          validate_prices)
from .hourly import (DEFAULT_REGIONS, build_hourly_dataset, parse_hour, pull_hourly_demand,
                     validate_hourly_request, write_hourly_outputs)
from .history import (annual_case_table, annual_source_sensitivity, household_cost_scenarios, summarize_case,
                      verify_historical_snapshot, validate_historical_pjm, verify_historical_test_report,
                      run_historical_case_study)
from .history_figures import make_historical_figures
from .history_documents import write_historical_documents
from .parsers import check_months, normalize_cpi, normalize_gas, normalize_pjm, normalize_weather
from .paths import (ANNUAL_AUDIT_DIR, ANNUAL_SOURCES_DIR, EDA_DIR, MONTHLY_DIR, MONTHLY_SOURCES_DIR,
                    PROCEDURE_PATH, PROTOCOL_PATH, ROOT)
from .prices import MONTHLY_FIELDS, STATE, UTILITY_ID, read_monthly_year
from .classical import CLASSICAL_COMBINATION_ID, CLASSICAL_MODELS, classical_predictions, with_calibrated_bands
from .combination import COMBINATION_ID, COMBINATION_MEMBERS, combination_reports, combine_forecasts
from .scenarios import CAPACITY_BASES, annual_energy, facility_demand_scenario
from .ridge import (ALPHAS, FEATURE_GROUP_OPTIONS, MODEL_ID, TARGET_FORMS, check_development_data, fit_ridge,
                    freeze_ridge_procedure, load_frozen_procedure, predict_ridge, ridge_code_hash,
                    ridge_feature_names, ridge_feature_row, ridge_forecast_partition, ridge_forecast_target,
                    run_frozen_forecasts, select_ridge_settings)
from .sources import (STATIONS, annual_source_requests, collect_annual_sources, collect_monthly_sources,
                      collect_sources, monthly_source_requests, read_manifest_snapshot)
from .study import build_monthly_tables, build_study, development_table, load_study_table

__all__ = [
    # paths
    "ROOT", "PROTOCOL_PATH", "PROCEDURE_PATH", "MONTHLY_DIR", "MONTHLY_SOURCES_DIR", "ANNUAL_SOURCES_DIR",
    "ANNUAL_AUDIT_DIR", "EDA_DIR",
    # collecting sources
    "STATIONS", "monthly_source_requests", "annual_source_requests", "collect_sources",
    "collect_monthly_sources", "collect_annual_sources", "read_manifest_snapshot",
    # building the study tables
    "UTILITY_ID", "STATE", "MONTHLY_FIELDS", "read_monthly_year", "check_months", "normalize_weather",
    "normalize_cpi", "normalize_gas", "normalize_pjm", "build_study", "build_monthly_tables",
    "development_table", "load_study_table",
    # annual reconciliation
    "REFERENCE_METADATA", "read_annual_sales", "read_data_center_history", "reconcile_annual",
    "build_annual_audit", "publish_annual_audit",
    # timing rules, baselines and scoring
    "PREDICTION_COLUMNS", "load_protocol", "protocol_hash", "runtime_metadata", "partition_months",
    "availability_dates", "origin_date", "available_rows", "require_available", "training_rows",
    "validate_prices", "baseline_predictions", "validate_predictions", "calibration_radii",
    "export_baseline_run", "read_prediction_exports", "error_metrics", "evaluate_predictions",
    "evaluate_prediction_files",
    # exploration
    "check_development_only", "development_annual_table", "lagged_relationships", "make_exploration_figures",
    "run_exploration",
    # Ridge model
    "MODEL_ID", "TARGET_FORMS", "FEATURE_GROUP_OPTIONS", "ALPHAS", "ridge_code_hash", "ridge_feature_names",
    "ridge_feature_row", "fit_ridge", "predict_ridge", "ridge_forecast_target", "ridge_forecast_partition",
    "check_development_data", "select_ridge_settings", "freeze_ridge_procedure", "load_frozen_procedure",
    "run_frozen_forecasts",
    # hourly grid demand
    "DEFAULT_REGIONS", "parse_hour", "validate_hourly_request", "pull_hourly_demand", "build_hourly_dataset",
    "write_hourly_outputs",
    # historical case study and fixed-usage scenarios
    "annual_case_table", "annual_source_sensitivity", "household_cost_scenarios", "summarize_case",
    "verify_historical_snapshot", "validate_historical_pjm", "verify_historical_test_report",
    "run_historical_case_study", "make_historical_figures",
    "write_historical_documents",
    # exploratory forecast combination (post-hoc, not the frozen result)
    "COMBINATION_ID", "COMBINATION_MEMBERS", "combine_forecasts", "combination_reports",
    # exploratory classical forecasts (post-hoc, not the frozen result)
    "CLASSICAL_MODELS", "CLASSICAL_COMBINATION_ID", "classical_predictions", "with_calibrated_bands",
    # conditional facility-demand scenarios
    "CAPACITY_BASES", "facility_demand_scenario", "annual_energy",
    # readable outputs
    "protocol_timeline", "release_delays", "explain_forecast_inputs", "quality_summary", "manifest_table",
    "selection_table", "procedure_summary", "forecast_table", "scores_table", "scores_by_group",
    "paired_summary", "coefficient_table", "plot_forecasts",
    # file helpers
    "atomic_write", "file_sha256", "source_hash",
]

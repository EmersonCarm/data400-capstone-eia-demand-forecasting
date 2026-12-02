"""Ridge forecasts of Dominion VA residential prices.

Two stages, matching the evaluation protocol:

  select    Reads only the development table (through December 2021), scores a
            predeclared grid of Ridge settings on the 12 validation targets,
            exports the chosen model's validation forecasts, and writes the
            frozen procedure to config/ridge_procedure.json.

  forecast  Reads the frozen procedure and the full study table, refuses to run
            if this file changed after the freeze, re-creates the validation
            forecasts as a leakage check, then exports 12 calibration and 24
            test forecasts with fixed empirical error bands.

Every feature value passes the protocol's release-date check at the forecast
origin of the row it belongs to, including historical training rows.
"""

import argparse
from datetime import datetime, timezone
import hashlib
import itertools
import json
from pathlib import Path

import numpy as np
import pandas as pd

from .files import atomic_write, file_sha256, source_hash
from .forecasting import (PREDICTION_COLUMNS, calibration_radii, load_protocol, partition_months,
                          protocol_hash, require_available, runtime_metadata, training_rows,
                          validate_predictions, validate_prices)
from .paths import MONTHLY_DIR, PROCEDURE_PATH


MODEL_ID = "ridge"

# Candidate grid, declared before any study data was inspected.
TARGET_FORMS = ("yoy_change", "level")
FEATURE_GROUP_OPTIONS = ((), ("gas",), ("cpi",), ("gas", "cpi"))
ALPHAS = (0.3, 3.0, 30.0)


def ridge_code_hash():
    """Line-ending-neutral fingerprint of the model and its shared predictive helpers."""
    package = Path(__file__).parent
    return source_hash(__file__, package / "forecasting.py", package / "files.py")


def forecast_origin_for(target):
    """Forecasts are issued at the month-end before the target month."""
    return (pd.Period(target, freq="M") - 1).to_timestamp("M").strftime("%Y-%m-%d")


def study_series(data):
    """Index the price and control columns by YYYY-MM period."""
    frame = data.set_index("period")
    series = {"price": pd.to_numeric(frame.price_cents_per_kwh, errors="raise")}
    if "henry_hub_usd_mmbtu" in frame:
        series["gas"] = pd.to_numeric(frame.henry_hub_usd_mmbtu, errors="coerce")
    if "cpi_u" in frame:
        series["cpi"] = pd.to_numeric(frame.cpi_u, errors="coerce")
    return series


def _value(series, period, family, origin, protocol):
    require_available([str(period)], origin, family, protocol)
    return float(series.get(str(period), np.nan))


def _cpi_inflation(cpi, target, origin, protocol, *, with_period=False):
    """Twelve-month CPI inflation (%) from the latest month where it can be computed.

    Starts at the latest released month (target minus 2). A missing source value,
    such as October 2025, falls back to the previous complete month. Only already
    released observations are used, and nothing is interpolated.
    """
    first = pd.Period(min(cpi.index), freq="M")
    month = target - 2
    while month - 12 >= first:
        current = _value(cpi, month, "cpi", origin, protocol)
        earlier = _value(cpi, month - 12, "cpi", origin, protocol)
        if np.isfinite(current) and np.isfinite(earlier):
            value = 100 * (current / earlier - 1)
            return (value, month) if with_period else value
        month -= 1
    return (np.nan, None) if with_period else np.nan


def ridge_feature_names(target_form, groups):
    names = ["price_yoy_recent"]
    if target_form == "level":
        names += ["price_lag12", "price_lag4"]
    if "gas" in groups:
        names += ["gas_lag2", "gas_change_12m"]
    if "cpi" in groups:
        names += ["cpi_inflation_12m"]
    return names


def ridge_feature_row(series, target, target_form, groups, protocol):
    """Features for one target month, as known at that target's own forecast origin.

    Under the default delays (electricity 3 months, controls 1 month), a month-end
    origin before target T sees prices through T-4 and controls through T-2.
    Returns the feature dict and the seasonal anchor price from T-12.
    """
    target = pd.Period(target, freq="M")
    origin = forecast_origin_for(target)
    price = lambda lag: _value(series["price"], target - lag, "electricity", origin, protocol)
    row = {"price_yoy_recent": price(4) - price(16)}
    anchor = price(12)
    if target_form == "level":
        row["price_lag12"] = anchor
        row["price_lag4"] = price(4)
    if "gas" in groups:
        gas = lambda lag: _value(series["gas"], target - lag, "gas", origin, protocol)
        row["gas_lag2"] = gas(2)
        row["gas_change_12m"] = gas(2) - gas(14)
    if "cpi" in groups:
        row["cpi_inflation_12m"] = _cpi_inflation(series["cpi"], target, origin, protocol)
    return row, anchor


def fit_ridge(features, outcome, alpha):
    """Ridge with an unpenalized intercept on z-scored features (scaling fitted on these rows only)."""
    features = np.asarray(features, dtype=float)
    outcome = np.asarray(outcome, dtype=float)
    mean = features.mean(axis=0)
    scale = features.std(axis=0)
    scale[scale == 0] = 1.0
    standardized = (features - mean) / scale
    centered = outcome - outcome.mean()
    beta = np.linalg.solve(standardized.T @ standardized + alpha * np.eye(features.shape[1]),
                           standardized.T @ centered)
    return dict(mean=mean, scale=scale, beta=beta, intercept=float(outcome.mean()))


def predict_ridge(model, features):
    standardized = (np.asarray(features, dtype=float) - model["mean"]) / model["scale"]
    return model["intercept"] + standardized @ model["beta"]


def ridge_forecast_target(data, series, target, config, protocol):
    """Refit on labels released by the origin, then forecast one target month."""
    names = ridge_feature_names(config["target_form"], config["feature_groups"])
    origin = forecast_origin_for(target)
    rows, outcomes, used = [], [], []
    for label in training_rows(data, origin, protocol).period:
        row, anchor = ridge_feature_row(series, label, config["target_form"], config["feature_groups"], protocol)
        values = [row[name] for name in names]
        if not np.all(np.isfinite(values)) or not np.isfinite(anchor):
            continue
        actual = float(series["price"][label])
        rows.append(values)
        outcomes.append(actual - anchor if config["target_form"] == "yoy_change" else actual)
        used.append(label)
    if len(used) <= len(names) + 1:
        raise ValueError(f"Too few complete training rows ({len(used)}) at origin {origin}.")
    row, anchor = ridge_feature_row(series, target, config["target_form"], config["feature_groups"], protocol)
    values = [row[name] for name in names]
    if not np.all(np.isfinite(values)) or not np.isfinite(anchor):
        raise ValueError(f"Incomplete forecast features for {target}: {row}")
    model = fit_ridge(rows, outcomes, config["alpha"])
    prediction = float(predict_ridge(model, [values])[0])
    if config["target_form"] == "yoy_change":
        prediction += anchor
    coefficients = dict(zip(names, (model["beta"] / model["scale"]).tolist()))
    return dict(prediction=prediction, training_rows=len(used), training_label_cutoff=used[-1],
                origin=origin, coefficients=coefficients, features=dict(zip(names, values)))


def ridge_forecast_partition(data, partition, config, protocol, run_id):
    series = study_series(data)
    prices = series["price"]
    records, coefficients = [], []
    for target in partition_months(partition, protocol):
        result = ridge_forecast_target(data, series, target, config, protocol)
        records.append(dict(utility_id=protocol["utility_id"], state=protocol["state"], origin=result["origin"],
                            target_month=target, horizon_months=protocol["horizon_months"], model_id=MODEL_ID,
                            actual_price_cents_kwh=float(prices[target]),
                            predicted_price_cents_kwh=result["prediction"], lower_bound=np.nan, upper_bound=np.nan,
                            training_label_cutoff=result["training_label_cutoff"],
                            training_rows=result["training_rows"], run_id=run_id,
                            protocol_sha256=protocol_hash(protocol)))
        coefficients.append(dict(partition=partition, target_month=target, origin=result["origin"],
                                 training_rows=result["training_rows"],
                                 **{f"coef_{key}": value for key, value in result["coefficients"].items()}))
    return pd.DataFrame(records, columns=PREDICTION_COLUMNS), pd.DataFrame(coefficients)


def ridge_config_id(config):
    groups = "+".join(("price",) + tuple(config["feature_groups"]))
    return f"{config['target_form']}|{groups}|alpha={config['alpha']:g}"


def ridge_candidate_configs():
    for target_form, groups, alpha in itertools.product(TARGET_FORMS, FEATURE_GROUP_OPTIONS, ALPHAS):
        yield dict(target_form=target_form, feature_groups=list(groups), alpha=alpha)


def check_development_data(data, protocol):
    """Selection may only see source rows through the end of validation."""
    last = protocol["partitions"]["validation"][1]
    if data.period.max() > last:
        raise ValueError(f"Selection data runs past {last}; use study_development.csv, not the full study.")
    if not data.utility_id.eq(protocol["utility_id"]).all() or not data.state.eq(protocol["state"]).all():
        raise ValueError("Development data must contain only the configured utility and state.")
    expected = pd.period_range(protocol["source_start"], last, freq="M").astype(str).tolist()
    if data.sort_values("period").period.tolist() != expected:
        raise ValueError("Development data must have one row for every month through validation.")
    data = data.sort_values("period").reset_index(drop=True).copy()
    values = pd.to_numeric(data.price_cents_per_kwh, errors="raise")
    if values.isna().any() or not (np.isfinite(values) & values.gt(0)).all():
        raise ValueError("Development prices must be positive finite values.")
    data["price_cents_per_kwh"] = values
    return data


def select_ridge_settings(data, protocol, run_id):
    """Score every candidate on the 12 validation targets and pick the lowest MAE.

    Ties (within 1e-9 cents/kWh) go to fewer features, then stronger shrinkage.
    """
    data = check_development_data(data, protocol)
    prices = study_series(data)["price"]
    months = partition_months("validation", protocol)
    seasonal = np.array([abs(prices[str(pd.Period(m, freq="M") - 12)] - prices[m]) for m in months])
    grid, exports = [], {}
    for config in ridge_candidate_configs():
        predictions, coefficients = ridge_forecast_partition(data, "validation", config, protocol, run_id)
        errors = predictions.predicted_price_cents_kwh - predictions.actual_price_cents_kwh
        grid.append(dict(config_id=ridge_config_id(config), target_form=config["target_form"],
                         feature_groups="+".join(config["feature_groups"]) or "none", alpha=config["alpha"],
                         n_features=len(ridge_feature_names(config["target_form"], config["feature_groups"])),
                         validation_mae=float(errors.abs().mean()),
                         validation_rmse=float(np.sqrt((errors ** 2).mean())),
                         validation_mean_error=float(errors.mean()),
                         seasonal_naive_mae_reference=float(seasonal.mean())))
        exports[ridge_config_id(config)] = (config, predictions, coefficients)
    grid = pd.DataFrame(grid)
    grid["rank_key"] = grid.validation_mae.round(9)
    grid = grid.sort_values(["rank_key", "n_features", "alpha"], ascending=[True, True, False]).drop(columns="rank_key")
    grid.insert(0, "rank", range(1, len(grid) + 1))
    chosen, predictions, coefficients = exports[grid.config_id.iloc[0]]
    return grid.reset_index(drop=True), chosen, predictions, coefficients


def write_run_files(output_dir, outputs):
    for name, content in outputs.items():
        path = output_dir / name
        if path.exists() and path.read_bytes() != content:
            raise ValueError(f"Existing run artifact differs: {path}")
    for name, content in outputs.items():
        atomic_write(output_dir / name, content)


def freeze_ridge_procedure(data_path=MONTHLY_DIR / "study_development.csv", output_dir=MONTHLY_DIR / "ridge",
                           procedure_path=PROCEDURE_PATH, overwrite_procedure=False):
    """Choose the Ridge settings on the 2021 validation months and freeze them.

    Reads only the development table. Returns a dict with the ranked candidate ``grid``,
    the chosen ``procedure``, the chosen model's validation ``predictions`` and the run folder.
    """
    data_path, output_dir, procedure_path = Path(data_path), Path(output_dir), Path(procedure_path)
    protocol = load_protocol()
    data = pd.read_csv(data_path, dtype={"period": "string"})
    run_id = hashlib.sha256(data_path.read_bytes() + json.dumps(protocol, sort_keys=True).encode()
                            + ridge_code_hash().encode()).hexdigest()[:16]
    grid, chosen, predictions, coefficients = select_ridge_settings(data, protocol, run_id)
    best = grid.iloc[0]
    outputs = {"validation_grid.csv": grid.to_csv(index=False, lineterminator="\n").encode(),
               "ridge_validation.csv": predictions.to_csv(index=False, lineterminator="\n").encode(),
               "validation_coefficients.csv": coefficients.to_csv(index=False, lineterminator="\n").encode()}
    procedure = dict(
        procedure_version=1, model_id=MODEL_ID, status="frozen",
        target_form=chosen["target_form"], feature_groups=chosen["feature_groups"], alpha=chosen["alpha"],
        features=ridge_feature_names(chosen["target_form"], chosen["feature_groups"]),
        horizon_months=protocol["horizon_months"],
        refit="Refit at every monthly origin on all release-eligible labels from the protocol training_start; "
              "labels whose features are incomplete (early months lacking 16 months of price history) are dropped.",
        preprocessing="Features z-scored with mean and standard deviation of that origin's training rows; "
                      "unpenalized intercept; closed-form Ridge solve.",
        cpi_missing_rule="Use 12-month inflation from the latest released month with both values present; "
                         "no interpolation.",
        interval="Fixed radius = protocol order statistic of the 12 absolute calibration errors (as of "
                 f"{protocol['calibration_available_date']}); test bounds are forecast plus or minus that radius.",
        negative_forecast_rule="No clipping. Negative forecasts or bounds are reported as produced.",
        selection=dict(criterion="validation MAE over 12 targets in "
                                 f"{protocol['partitions']['validation'][0]} to {protocol['partitions']['validation'][1]}",
                       tie_break="fewer features, then larger alpha", candidates=len(grid),
                       chosen_config=best.config_id, validation_mae=float(best.validation_mae),
                       seasonal_naive_validation_mae=float(best.seasonal_naive_mae_reference),
                       development_data_sha256=file_sha256(data_path),
                       validation_grid_sha256=hashlib.sha256(outputs["validation_grid.csv"]).hexdigest(),
                       ridge_validation_sha256=hashlib.sha256(outputs["ridge_validation.csv"]).hexdigest(),
                       selection_run_id=run_id),
        protocol_sha256=protocol_hash(protocol), code_sha256=ridge_code_hash(),
        frozen_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    run_dir = output_dir / "selection" / run_id
    write_run_files(run_dir, outputs)
    if procedure_path.exists() and not overwrite_procedure:
        raise ValueError(f"{procedure_path} already exists. A frozen procedure is not replaced silently; "
                         "pass overwrite_procedure=True (or --overwrite-procedure) and record why.")
    atomic_write(procedure_path, (json.dumps(procedure, indent=2) + "\n").encode())
    return dict(grid=grid, procedure=procedure, predictions=predictions, coefficients=coefficients,
                run_id=run_id, output_dir=run_dir, procedure_path=procedure_path)


def load_frozen_procedure(path, protocol):
    procedure = json.loads(Path(path).read_text(encoding="utf-8"))
    if procedure.get("status") != "frozen":
        raise ValueError("Procedure is not marked frozen.")
    if procedure["protocol_sha256"] != protocol_hash(protocol):
        raise ValueError("Evaluation protocol changed after the procedure was frozen.")
    if procedure["code_sha256"] != ridge_code_hash():
        raise ValueError("The Ridge implementation or shared predictive helpers changed after the procedure was frozen. "
                         "Restore the frozen version, or re-freeze and report it as a new procedure.")
    return procedure


def run_frozen_forecasts(data_path=MONTHLY_DIR / "study_monthly.csv", output_dir=MONTHLY_DIR / "ridge",
                         procedure_path=PROCEDURE_PATH):
    """Make the 12 calibration and 24 test forecasts with the frozen procedure.

    Refuses to run if the Ridge code or evaluation protocol changed since the freeze, and
    re-creates the 2021 validation forecasts from the full table as a leakage check.
    Returns a dict with ``calibration`` and ``test`` forecasts, the interval ``radius``,
    the run folder, and the ``validation_check`` text.
    """
    data_path, output_dir, procedure_path = Path(data_path), Path(output_dir), Path(procedure_path)
    protocol = load_protocol()
    procedure = load_frozen_procedure(procedure_path, protocol)
    if "full_study_sha256_lf" in procedure:
        study_hash = hashlib.sha256(data_path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
        if study_hash != procedure["full_study_sha256_lf"]:
            raise ValueError("The evaluated source snapshot changed. Use the verified study snapshot; "
                             "record source revisions as a separate analysis.")
    data = validate_prices(pd.read_csv(data_path, dtype={"period": "string"}), protocol)
    config = dict(target_form=procedure["target_form"], feature_groups=procedure["feature_groups"],
                  alpha=procedure["alpha"])
    selection_id = procedure["selection"]["selection_run_id"]
    validation, _ = ridge_forecast_partition(data, "validation", config, protocol, selection_id)
    if hashlib.sha256(validation.to_csv(index=False, lineterminator="\n").encode()).hexdigest() != \
            procedure["selection"]["ridge_validation_sha256"]:
        raise ValueError("Validation forecasts from the full study differ from the frozen selection run; "
                         "check for leakage or changed source data.")
    validation_check = "identical to frozen selection export"
    runtime = runtime_metadata()
    run_id = hashlib.sha256(data_path.read_bytes() + procedure_path.read_bytes()
                            + json.dumps(protocol, sort_keys=True).encode()
                            + json.dumps(runtime, sort_keys=True).encode()).hexdigest()[:16]
    calibration, calibration_coef = ridge_forecast_partition(data, "calibration", config, protocol, run_id)
    test, test_coef = ridge_forecast_partition(data, "test", config, protocol, run_id)
    radius = calibration_radii(calibration, data, protocol, protocol["calibration_available_date"])[MODEL_ID]
    test["lower_bound"] = test.predicted_price_cents_kwh - radius
    test["upper_bound"] = test.predicted_price_cents_kwh + radius
    for partition, frame in (("calibration", calibration), ("test", test)):
        validate_predictions(frame, data, partition, protocol)
    outputs = {"ridge_validation.csv": validation.to_csv(index=False, lineterminator="\n").encode(),
               "ridge_calibration.csv": calibration.to_csv(index=False, lineterminator="\n").encode(),
               "ridge_test.csv": test.to_csv(index=False, lineterminator="\n").encode(),
               "coefficients.csv": pd.concat([calibration_coef, test_coef]).to_csv(index=False, lineterminator="\n").encode(),
               "calibration_radii.json": (json.dumps({MODEL_ID: radius}, indent=2) + "\n").encode(),
               "procedure.json": procedure_path.read_bytes()}
    manifest = dict(run_id=run_id, model_id=MODEL_ID, procedure_code_sha256=procedure["code_sha256"],
                    protocol_sha256=protocol_hash(protocol), source_sha256=file_sha256(data_path),
                    validation_reproduction=validation_check, runtime=runtime,
                    output_sha256={name: hashlib.sha256(content).hexdigest() for name, content in outputs.items()})
    outputs["run.json"] = (json.dumps(manifest, indent=2) + "\n").encode()
    run_dir = output_dir / "frozen" / run_id
    write_run_files(run_dir, outputs)
    return dict(validation=validation, calibration=calibration, test=test, radius=radius, run_id=run_id, output_dir=run_dir,
                validation_check=validation_check, coefficients=pd.concat([calibration_coef, test_coef]),
                files=dict(validation=run_dir / "ridge_validation.csv", calibration=run_dir / "ridge_calibration.csv",
                           test=run_dir / "ridge_test.csv"))


def cli_ridge_model():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("stage", choices=("select", "forecast"))
    parser.add_argument("--data", type=Path)
    parser.add_argument("--procedure", type=Path, default=PROCEDURE_PATH)
    parser.add_argument("--output-dir", type=Path, default=MONTHLY_DIR / "ridge")
    parser.add_argument("--overwrite-procedure", action="store_true")
    args = parser.parse_args()
    if args.data is None:
        args.data = MONTHLY_DIR / ("study_development.csv" if args.stage == "select" else "study_monthly.csv")
    try:
        if args.stage == "select":
            result = freeze_ridge_procedure(args.data, args.output_dir, args.procedure, args.overwrite_procedure)
            best = result["grid"].iloc[0]
            print(result["grid"].head(8).to_string(index=False))
            print(f"\nChosen: {best.config_id} (validation MAE {best.validation_mae:.4f}; "
                  f"seasonal naive {best.seasonal_naive_mae_reference:.4f})")
            print(f"Saved validation run to {result['output_dir']}")
            print(f"Froze procedure in {args.procedure}")
        else:
            result = run_frozen_forecasts(args.data, args.output_dir, args.procedure)
            print(f"Validation check: {result['validation_check']}")
            print(f"Calibration radius: {result['radius']:.4f} cents/kWh")
            print(f"Saved calibration and test forecasts to {result['output_dir']}")
    except (OSError, ValueError, KeyError) as error:
        parser.error(str(error))

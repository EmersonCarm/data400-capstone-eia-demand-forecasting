"""Exploratory equal-weight forecast combination, built from saved forecasts (no refitting).

Averaging Ridge with the latest-published-price baseline was chosen AFTER the frozen 2024-25 test had
been seen, from about 17 variants compared on months published by the end of 2023. Its 2024-25 scores
are therefore a post-hoc check, not a fair test, and do not replace the frozen result. A clean test
needs months after 2025, with this combination declared in advance.
"""

from pathlib import Path

import numpy as np
import pandas as pd

from .evaluation import evaluate_predictions, read_prediction_exports
from .forecasting import PREDICTION_COLUMNS, load_protocol
from .paths import MONTHLY_DIR

COMBINATION_ID = "ridge_last_released_mean"
COMBINATION_MEMBERS = ("ridge", "last_released")


def combine_forecasts(predictions, members=COMBINATION_MEMBERS, model_id=COMBINATION_ID):
    """Equal-weight mean of the member forecasts for each target month, without intervals."""
    frame = predictions.loc[predictions.model_id.isin(members)].copy()
    if set(frame.model_id) != set(members):
        raise ValueError(f"Combination needs forecasts from every member: {list(members)}.")
    if frame.duplicated(["model_id", "target_month"]).any():
        raise ValueError("Each member may supply only one forecast per target month.")
    grouped = frame.groupby("target_month", sort=True)
    if grouped.model_id.nunique().ne(len(members)).any():
        raise ValueError("Every target month needs a forecast from every member.")
    if grouped.origin.nunique().gt(1).any() or grouped.actual_price_cents_kwh.nunique().gt(1).any():
        raise ValueError("Members disagree on the forecast origin or actual price.")
    combined = grouped.agg(utility_id=("utility_id", "first"), state=("state", "first"), origin=("origin", "first"),
                           horizon_months=("horizon_months", "first"),
                           actual_price_cents_kwh=("actual_price_cents_kwh", "first"),
                           predicted_price_cents_kwh=("predicted_price_cents_kwh", "mean"),
                           training_label_cutoff=("training_label_cutoff", "max"),
                           training_rows=("training_rows", "max"),
                           protocol_sha256=("protocol_sha256", "first")).reset_index()
    combined["model_id"] = model_id
    combined["lower_bound"] = combined["upper_bound"] = np.nan
    combined["run_id"] = model_id + ":" + "+".join(sorted(frame.run_id.astype(str).unique()))
    return combined[PREDICTION_COLUMNS]


def combination_reports(baseline_files, ridge_files, data_path=MONTHLY_DIR / "study_monthly.csv",
                        partitions=("validation", "calibration", "test")):
    """Score the combination beside its members and the seasonal baseline for each saved partition."""
    data, protocol = pd.read_csv(Path(data_path)), load_protocol()
    reports = {}
    for partition in partitions:
        members = read_prediction_exports([baseline_files[partition], ridge_files[partition]])
        reports[partition] = evaluate_predictions(pd.concat([members, combine_forecasts(members)], ignore_index=True),
                                                  data, partition, protocol)
    return reports

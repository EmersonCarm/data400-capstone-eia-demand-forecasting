"""Exploratory classical forecasts: exponential smoothing (ETS) and the Theta method.

Added AFTER the frozen 2024-25 test had been seen. Each forecast is fitted only on prices released by
its origin (four months old under the protocol's three-month delay) and forecasts h steps ahead to the
target. The average of Theta and additive-trend ETS was chosen as the best of the candidates on months
published before 2024; its 2024-25 scores are a post-hoc check and do not replace the frozen result.
Error bands reuse the protocol's calibration rule (Oct 2022 - Sep 2023 errors).
"""

import warnings

import numpy as np
import pandas as pd

from .combination import combine_forecasts
from .forecasting import (PREDICTION_COLUMNS, available_rows, calibration_radii, partition_months, protocol_hash,
                          training_rows, validate_prices)

CLASSICAL_MODELS = ("ets_additive", "theta")
CLASSICAL_COMBINATION_ID = "theta_ets_mean"


def _fit_forecast(model_id, history, steps):
    from statsmodels.tsa.forecasting.theta import ThetaModel
    from statsmodels.tsa.holtwinters import ExponentialSmoothing

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        if model_id == "ets_additive":
            fit = ExponentialSmoothing(history.to_numpy(), trend="add", seasonal="add", seasonal_periods=12,
                                       initialization_method="estimated").fit()
            return float(fit.forecast(steps)[-1])
        if model_id == "theta":
            series = pd.Series(history.to_numpy(), index=pd.PeriodIndex(history.index, freq="M").to_timestamp())
            return float(ThetaModel(series, period=12, deseasonalize=True, method="additive").fit()
                         .forecast(steps).iloc[-1])
    raise ValueError(f"Unknown classical model: {model_id}")


def classical_predictions(data, partitions, protocol, run_id="classical"):
    """Point forecasts for each classical model and their average, as prediction-export rows."""
    data = validate_prices(data, protocol)
    prices = data.set_index("period").price_cents_per_kwh
    records = []
    for partition in partitions:
        for target in partition_months(partition, protocol):
            month = pd.Period(target, freq="M")
            origin = (month - 1).to_timestamp("M").strftime("%Y-%m-%d")
            released = available_rows(data, origin, "electricity", protocol)
            history = released.set_index("period").price_cents_per_kwh
            steps = month.ordinal - pd.Period(history.index[-1], freq="M").ordinal
            labels = training_rows(data, origin, protocol)
            for model_id in CLASSICAL_MODELS:
                records.append(dict(utility_id=protocol["utility_id"], state=protocol["state"], origin=origin,
                                    target_month=target, horizon_months=protocol["horizon_months"],
                                    model_id=model_id, actual_price_cents_kwh=float(prices[target]),
                                    predicted_price_cents_kwh=_fit_forecast(model_id, history, steps),
                                    lower_bound=np.nan, upper_bound=np.nan,
                                    training_label_cutoff=labels.period.iloc[-1], training_rows=len(labels),
                                    run_id=f"{run_id}-{model_id}", protocol_sha256=protocol_hash(protocol)))
    members = pd.DataFrame(records, columns=PREDICTION_COLUMNS)
    combined = pd.concat([combine_forecasts(members.loc[members.target_month.isin(partition_months(p, protocol))],
                                            members=CLASSICAL_MODELS, model_id=CLASSICAL_COMBINATION_ID)
                          for p in partitions], ignore_index=True)
    return pd.concat([members, combined], ignore_index=True)


def with_calibrated_bands(predictions, data, protocol):
    """Add the protocol's fixed empirical band (from calibration errors) to every model's forecasts."""
    radii = calibration_radii(predictions, data, protocol, protocol["calibration_available_date"])
    banded = predictions.copy()
    radius = banded.model_id.map(radii)
    banded["lower_bound"] = banded.predicted_price_cents_kwh - radius
    banded["upper_bound"] = banded.predicted_price_cents_kwh + radius
    return banded

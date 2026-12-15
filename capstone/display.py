"""Readable views of results: small tables, a few plots, and plain-English explanations.

Every function returns a pandas DataFrame (or a matplotlib figure) and prints nothing, so in a
notebook the last line of a cell displays it directly.
"""

import numpy as np
import pandas as pd

from .forecasting import availability_dates, load_protocol, partition_months
from .ridge import _cpi_inflation, forecast_origin_for, study_series


PARTITION_PURPOSE = {
    "validation": "Choose the Ridge settings",
    "calibration": "Size the error band (after the procedure is frozen)",
    "test": "Final honest score (never used for choices)",
}


def protocol_timeline():
    """The fixed evaluation calendar: which months are used for what, and when their labels arrive."""
    protocol = load_protocol()
    rows = []
    for name in ("validation", "calibration", "test"):
        months = partition_months(name, protocol)
        released = availability_dates([months[-1]], "electricity", protocol)[0]
        rows.append({"partition": name, "purpose": PARTITION_PURPOSE[name], "first_target": months[0],
                     "last_target": months[-1], "months": len(months),
                     "last_label_released": released.strftime("%Y-%m-%d")})
    return pd.DataFrame(rows)


def release_delays():
    """How many months after month-end each source is assumed to be published."""
    delays = load_protocol()["release_delay_months"]
    return pd.DataFrame({"source": list(delays), "assumed_delay_months": list(delays.values())})


def explain_forecast_inputs(data, target, procedure=None):
    """Show released candidate inputs and, when supplied, membership in the frozen model.

    The last row is a deliberate example of a value that is NOT usable (the previous month's price).
    """
    protocol = load_protocol()
    target = pd.Period(target, freq="M")
    origin = pd.Timestamp(forecast_origin_for(target))
    series = study_series(data)
    inflation, cpi_month = (_cpi_inflation(series["cpi"], target, origin, protocol, with_period=True)
                            if "cpi" in series else (np.nan, None))
    selected_groups = set(procedure["feature_groups"]) if procedure is not None else None
    plan = [("Price a year earlier (seasonal anchor)", "electricity", "price", 12),
            ("Latest released price", "electricity", "price", 4),
            ("Price a year before the latest", "electricity", "price", 16),
            ("Natural gas, latest released", "gas", "gas", 2),
            ("Natural gas, a year before", "gas", "gas", 14),
            ("CPI-U, latest released", "cpi", "cpi", 2),
            ("CPI-U, a year before", "cpi", "cpi", 14),
            ("Previous month's price (cannot be used)", "electricity", "price", 1)]
    if cpi_month is not None and cpi_month != target - 2:
        plan += [("CPI-U, used after missing-value fallback", "cpi", "cpi", target.ordinal - cpi_month.ordinal),
                 ("CPI-U, fallback year earlier", "cpi", "cpi", target.ordinal - cpi_month.ordinal + 12)]
    rows = []
    for label, family, key, lag in plan:
        period = target - lag
        available = availability_dates([str(period)], family, protocol)[0]
        value = series[key].get(str(period), np.nan) if key in series else np.nan
        usable = bool(available <= origin and pd.notna(value) and np.isfinite(value))
        is_feature = lag != 1
        if key == "cpi":
            is_feature = cpi_month is not None and period in (cpi_month, cpi_month - 12)
        used = (usable and is_feature and (key == "price" or key in selected_groups)
                if selected_groups is not None else None)
        rows.append({"input": label, "month_used": str(period), "months_before_target": lag,
                     "released_on": available.strftime("%Y-%m-%d"), "usable_at_origin": usable,
                     "used_by_frozen_model": used,
                     "value": value})
    result = pd.DataFrame(rows)
    result.attrs["caption"] = f"Forecast for {target}, issued {origin:%Y-%m-%d}"
    result.attrs["cpi_inflation_12m"] = inflation
    return result


def quality_summary(quality):
    """Key facts from the study quality report, as a two-column table."""
    keys = ["months", "first_period", "last_period", "development_months", "missing_target_months",
            "missing_cpi_months", "station_months", "station_months_below_95_percent",
            "missing_weather_proxy_months", "pjm_context_years", "backtest_vintage"]
    rows = [{"check": key, "value": quality[key]} for key in keys if key in quality]
    return pd.DataFrame(rows).astype({"value": "string"})


def manifest_table(manifest):
    """The source manifest as a table: what was downloaded, its checksum prefix and provenance."""
    rows = [{"id": entry["id"], "kind": entry["kind"], "file": entry["filename"],
             "sha256_prefix": entry["sha256"][:12], "provenance": entry["provenance"],
             "retrieved_at_utc": entry["retrieved_at_utc"]} for entry in manifest["sources"]]
    return pd.DataFrame(rows)


def selection_table(grid, top=10):
    """The ranked Ridge candidates, with each one's improvement over seasonal naive."""
    columns = ["rank", "config_id", "validation_mae", "validation_rmse", "validation_mean_error"]
    table = grid.loc[:, columns].head(top).copy()
    reference = grid.seasonal_naive_mae_reference.iloc[0]
    table["mae_vs_seasonal_naive_pct"] = 100 * (table.validation_mae / reference - 1)
    return table.round(4).reset_index(drop=True)


def procedure_summary(procedure):
    """The frozen procedure in plain rows."""
    selection = procedure["selection"]
    rows = [("Target form", procedure["target_form"]),
            ("Feature groups added to price", ", ".join(procedure["feature_groups"]) or "none"),
            ("Features", ", ".join(procedure["features"])),
            ("Ridge penalty (alpha)", procedure["alpha"]),
            ("Candidates tried", selection["candidates"]),
            ("Validation MAE (cents/kWh)", round(selection["validation_mae"], 4)),
            ("Seasonal naive validation MAE", round(selection["seasonal_naive_validation_mae"], 4)),
            ("Frozen at (UTC)", procedure["frozen_at"]),
            ("Code fingerprint", procedure["code_sha256"][:12]),
            ("Protocol fingerprint", procedure["protocol_sha256"][:12])]
    return pd.DataFrame(rows, columns=["setting", "value"]).astype({"value": "string"})


def forecast_table(predictions):
    """Forecasts next to actuals, with errors and (when present) whether the actual fell inside the band."""
    table = predictions.sort_values(["model_id", "target_month"]).copy()
    table["error"] = table.predicted_price_cents_kwh - table.actual_price_cents_kwh
    table["abs_error"] = table.error.abs()
    columns = ["model_id", "target_month", "actual_price_cents_kwh", "predicted_price_cents_kwh", "error", "abs_error"]
    if table.lower_bound.notna().all():
        table["inside_band"] = table.actual_price_cents_kwh.between(table.lower_bound, table.upper_bound)
        columns += ["lower_bound", "upper_bound", "inside_band"]
    table = table.loc[:, columns].rename(columns={"actual_price_cents_kwh": "actual",
                                                  "predicted_price_cents_kwh": "predicted"})
    return table.round(4).reset_index(drop=True)


def scores_table(report):
    """One row per model: accuracy in cents/kWh, in dollars per 1,000 kWh, and interval coverage."""
    rows = []
    for model_id, result in report["models"].items():
        overall = result["overall"]
        row = {"model": model_id, "months": overall["months"], "MAE": overall["mae_cents_per_kwh"],
               "RMSE": overall["rmse_cents_per_kwh"], "mean_error": overall["mean_error_cents_per_kwh"],
               "MAE_$_per_1000kWh": overall["mae_dollars_at_1000_kwh"]}
        if "interval_coverage" in overall:
            row["inside_band"] = f"{overall['interval_covered_months']}/{overall['interval_total_months']}"
            row["band_width"] = overall["mean_interval_width_cents_per_kwh"]
        rows.append(row)
    table = pd.DataFrame(rows).sort_values("MAE").reset_index(drop=True)
    if "seasonal_naive" in table.model.values:
        reference = table.loc[table.model.eq("seasonal_naive"), "MAE"].iloc[0]
        table["MAE_vs_seasonal_naive_pct"] = 100 * (table.MAE / reference - 1)
    return table.round(4)


def scores_by_group(report, by="by_year", metric="mae_cents_per_kwh"):
    """MAE by year (``by="by_year"``) or by season (``by="by_season"``), one row per model."""
    rows = {model: {group: values[metric] for group, values in result[by].items()}
            for model, result in report["models"].items()}
    return pd.DataFrame(rows).T.round(4)


def paired_summary(report):
    """How often, and by how much, each model beats each baseline month by month."""
    paired = pd.DataFrame(report["paired_absolute_error_differences"])
    if paired.empty:
        return pd.DataFrame()
    column = "absolute_error_difference_cents_per_kwh"
    grouped = paired.groupby(["model_id", "baseline_id"])[column]
    table = pd.DataFrame({"months": grouped.size(),
                          "months_model_is_better": grouped.apply(lambda s: int((s < 0).sum())),
                          "mean_abs_error_difference": grouped.mean()}).reset_index()
    return table.round(4)


def coefficient_table(coefficients):
    """How the fitted Ridge coefficients moved across forecast origins (original units)."""
    columns = [column for column in coefficients.columns if column.startswith("coef_")]
    rows = [{"feature": column.removeprefix("coef_"), "first_origin": coefficients[column].iloc[0],
             "last_origin": coefficients[column].iloc[-1], "min": coefficients[column].min(),
             "max": coefficients[column].max()} for column in columns]
    return pd.DataFrame(rows).round(4)


def plot_forecasts(predictions, title="Forecasts vs. actual price"):
    """Plot actual prices and each model's forecasts; shade the error band when there is one."""
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(9, 4))
    actual = predictions.drop_duplicates("target_month").sort_values("target_month")
    ax.plot(pd.PeriodIndex(actual.target_month, freq="M").to_timestamp(), actual.actual_price_cents_kwh,
            color="black", linewidth=2, label="Actual")
    for model_id, part in predictions.groupby("model_id"):
        part = part.sort_values("target_month")
        x = pd.PeriodIndex(part.target_month, freq="M").to_timestamp()
        ax.plot(x, part.predicted_price_cents_kwh, marker="o", markersize=3, label=model_id)
        if part.lower_bound.notna().all():
            ax.fill_between(x, part.lower_bound, part.upper_bound, alpha=0.12)
    ax.set(title=title, ylabel="cents per kWh")
    ax.legend(frameon=False)
    fig.tight_layout()
    return fig

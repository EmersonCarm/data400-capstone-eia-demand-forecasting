"""Exploratory figures and summary tables from the development table (2017 to 2021 only).

Refuses any input that runs past the validation period, so 2022 to 2025 outcomes
stay unseen until the Ridge procedure is frozen.
"""

import argparse
import json
from pathlib import Path

import pandas as pd

from .forecasting import load_protocol
from .paths import EDA_DIR, MONTHLY_DIR


def check_development_only(data):
    """Raise unless the table stops at the end of the validation year."""
    last = load_protocol()["partitions"]["validation"][1]
    if data.period.max() > last:
        raise ValueError(f"Input runs past {last}; exploratory analysis uses study_development.csv only.")


def development_annual_table(data):
    """Annual price from summed revenue and sales; customers as the mean monthly count."""
    data = data.assign(year=data.period.str[:4])
    annual = data.groupby("year").agg(revenue_thousand_usd=("revenue_thousand_usd", "sum"),
                                      sales_mwh=("sales_mwh", "sum"), mean_customers=("customers", "mean"),
                                      mean_henry_hub=("henry_hub_usd_mmbtu", "mean"))
    annual["price_cents_per_kwh"] = 100 * annual.revenue_thousand_usd / annual.sales_mwh
    annual["kwh_per_customer"] = 1000 * annual.sales_mwh / annual.mean_customers
    annual["price_change_pct"] = 100 * annual.price_cents_per_kwh.pct_change()
    return annual.reset_index()


def lagged_relationships(data):
    """Correlations between forecastable inputs and the year-over-year price change.

    Inputs use the same lags as the forecast: prices through T-4, controls through T-2.
    Returns the correlation Series and the number of months that had every input.
    """
    frame = data.set_index(pd.PeriodIndex(data.period, freq="M"))
    price = frame.price_cents_per_kwh
    gas = frame.henry_hub_usd_mmbtu
    cpi = frame.cpi_u
    table = pd.DataFrame({
        "price_yoy_change_target": price - price.shift(12),
        "price_yoy_recent_lag4": price.shift(4) - price.shift(16),
        "gas_lag2": gas.shift(2),
        "gas_change_12m_lag2": gas.shift(2) - gas.shift(14),
        "cpi_inflation_12m_lag2": 100 * (cpi.shift(2) / cpi.shift(14) - 1),
    }).dropna()
    return table.corr().loc[:, "price_yoy_change_target"].drop("price_yoy_change_target"), len(table)


def make_exploration_figures(data, output_dir=EDA_DIR, keep_open=False):
    """Save four exploratory figures as PNGs; leave them open for notebook display if ``keep_open``."""
    import matplotlib.pyplot as plt

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    saved = {}

    def finish(fig, name):
        fig.tight_layout()
        fig.savefig(output_dir / f"{name}.png", dpi=150)
        saved[name] = output_dir / f"{name}.png"
        if not keep_open:
            plt.close(fig)

    dates = pd.PeriodIndex(data.period, freq="M").to_timestamp()
    fig, ax = plt.subplots(figsize=(8, 4))
    ax.plot(dates, data.price_cents_per_kwh, label="Nominal")
    ax.plot(dates, data.real_price_2017_cents_per_kwh, label="2017 dollars (CPI-U)", linestyle="--")
    ax.set(title="Dominion VA residential average price, 2017 to 2021", ylabel="cents per kWh")
    ax.legend(frameon=False)
    finish(fig, "price_trend")

    fig, ax = plt.subplots(figsize=(8, 4))
    for year, group in data.assign(year=data.period.str[:4], month=data.period.str[5:].astype(int)).groupby("year"):
        ax.plot(group.month, group.price_cents_per_kwh, marker="o", markersize=3, label=year)
    ax.set(title="Seasonal price pattern by year", xlabel="Month", ylabel="cents per kWh", xticks=range(1, 13))
    ax.legend(frameon=False, ncol=5, fontsize=8)
    finish(fig, "seasonal_profile")

    fig, ax = plt.subplots(figsize=(5.5, 4.5))
    ax.scatter(data.kwh_per_customer, data.price_cents_per_kwh, s=14)
    ax.set(title="Price vs. use per customer", xlabel="kWh per customer per month", ylabel="cents per kWh")
    finish(fig, "price_vs_usage")

    frame = data.set_index(pd.PeriodIndex(data.period, freq="M"))
    yoy = frame.price_cents_per_kwh - frame.price_cents_per_kwh.shift(12)
    fig, ax1 = plt.subplots(figsize=(8, 4))
    ax1.plot(yoy.index.to_timestamp(), yoy, label="Price change vs. same month last year")
    ax1.axhline(0, color="grey", linewidth=0.8)
    ax1.set_ylabel("cents per kWh")
    ax2 = ax1.twinx()
    ax2.plot(frame.index.to_timestamp(), frame.henry_hub_usd_mmbtu, color="tab:orange", alpha=0.7, label="Henry Hub")
    ax2.set_ylabel("Henry Hub, $ per MMBtu")
    ax1.set_title("Year-over-year price change and natural gas price")
    fig.legend(frameon=False, loc="upper left", bbox_to_anchor=(0.08, 0.92), fontsize=8)
    finish(fig, "yoy_change_vs_gas")
    return saved


def run_exploration(data_path=MONTHLY_DIR / "study_development.csv", output_dir=EDA_DIR, keep_open=False):
    """Run the whole exploratory analysis; save figures and tables, and return the tables."""
    output_dir = Path(output_dir)
    data = pd.read_csv(data_path, dtype={"period": "string"}).sort_values("period").reset_index(drop=True)
    check_development_only(data)
    figures = make_exploration_figures(data, output_dir, keep_open=keep_open)
    annual = development_annual_table(data)
    correlations, rows = lagged_relationships(data)
    month = data.period.str[5:].astype(int)
    summary = dict(months=len(data), first_period=data.period.iloc[0], last_period=data.period.iloc[-1],
                   monthly_price_cents_per_kwh=data.price_cents_per_kwh.describe().round(4).to_dict(),
                   mean_price_by_calendar_month=data.groupby(month).price_cents_per_kwh.mean().round(4).to_dict(),
                   price_usage_correlation=round(float(data.price_cents_per_kwh.corr(data.kwh_per_customer)), 4),
                   lagged_input_correlations_with_yoy_change=correlations.round(4).to_dict(),
                   lagged_correlation_rows=rows,
                   missing_values={col: int(n) for col, n in data.isna().sum().items() if n})
    annual.to_csv(output_dir / "annual_summary.csv", index=False)
    (output_dir / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return dict(data=data, annual=annual, correlations=correlations, correlation_rows=rows, summary=summary,
                figures=figures, output_dir=output_dir)


def cli_explore_development():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=MONTHLY_DIR / "study_development.csv")
    parser.add_argument("--output-dir", type=Path, default=EDA_DIR)
    args = parser.parse_args()
    import matplotlib
    matplotlib.use("Agg")
    try:
        result = run_exploration(args.data, args.output_dir)
    except (OSError, ValueError, KeyError) as error:
        parser.error(str(error))
    print(result["annual"].round(3).to_string(index=False))
    print("\nLagged input correlations with year-over-year price change:")
    print(result["correlations"].round(3).to_string())
    print(f"\nSaved figures and tables to {result['output_dir']}")

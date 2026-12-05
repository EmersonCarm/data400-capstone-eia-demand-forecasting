"""Retrospective price/use summaries and illustrative household cost scenarios.

Annual prices use summed revenue and sales. Full-year inflation-adjusted prices
remain missing if any CPI month is missing. Data-center context is descriptive.
"""

import numpy as np
import pandas as pd

from .forecasting import load_protocol, validate_prices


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

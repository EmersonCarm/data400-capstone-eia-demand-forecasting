"""Conditional facility-demand scenarios: stated capacity and utilization assumptions converted to energy.

Outputs answer "what follows if these assumptions hold". They are not measurements of a named facility,
forecasts of a facility's opening, or estimates of a household bill effect.
"""

import numpy as np
import pandas as pd

CAPACITY_BASES = ("facility", "it")


def facility_demand_scenario(capacity_mw, utilization, *, basis="facility", pue=None, start_month="2027-01",
                             ramp_months=0, months=24, status="assumed"):
    """Monthly average power and energy for an assumed facility.

    basis="it" means capacity is IT power and needs an explicit PUE to reach whole-facility power;
    basis="facility" already includes cooling and overhead, so PUE must not be applied again.
    A ramp of N months brings the facility online linearly, reaching full capacity in month N.
    """
    if basis not in CAPACITY_BASES:
        raise ValueError(f"basis must be one of {CAPACITY_BASES}.")
    if basis == "it" and (pue is None or not np.isfinite(pue) or pue < 1):
        raise ValueError("IT capacity needs an explicit PUE of at least 1.")
    if basis == "facility" and pue is not None:
        raise ValueError("Whole-facility capacity already includes overhead; do not apply PUE again.")
    if not np.isfinite(capacity_mw) or capacity_mw <= 0:
        raise ValueError("Capacity must be a positive, finite MW amount.")
    if not np.isfinite(utilization) or not 0 < utilization <= 1:
        raise ValueError("Utilization must be greater than 0 and at most 1.")
    if int(ramp_months) != ramp_months or ramp_months < 0 or int(months) != months or months < 1:
        raise ValueError("Use whole, nonnegative ramp months and at least one scenario month.")

    facility_mw = capacity_mw * (pue if basis == "it" else 1.0)
    periods = pd.period_range(pd.Period(start_month, freq="M"), periods=int(months), freq="M")
    step = np.arange(1, len(periods) + 1)
    online = np.minimum(1.0, step / ramp_months) if ramp_months else np.ones(len(periods))
    average_mw = facility_mw * utilization * online
    hours = periods.days_in_month.to_numpy() * 24
    return pd.DataFrame(dict(month=periods.astype(str), year=periods.year, online_share=online,
                             facility_capacity_mw=facility_mw, average_power_mw=average_mw, hours=hours,
                             energy_mwh=average_mw * hours, status=status))


def annual_energy(scenario):
    """Sum a monthly scenario to calendar years, flagging partial years."""
    out = scenario.groupby("year").agg(months=("month", "size"), energy_mwh=("energy_mwh", "sum"),
                                        mean_power_mw=("average_power_mw", "mean")).reset_index()
    out["complete_year"] = out.months.eq(12)
    return out


if __name__ == "__main__":
    # Project plan example: 100 MW whole-facility at 70% for a non-leap year is 70 MW and 613,200 MWh.
    example = facility_demand_scenario(100, 0.7, start_month="2027-01", months=12)
    assert np.isclose(example.average_power_mw.iloc[0], 70) and np.isclose(example.energy_mwh.sum(), 613_200)
    print(annual_energy(example).to_string(index=False))

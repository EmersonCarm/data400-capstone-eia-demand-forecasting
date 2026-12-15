"""Three-view project dashboard. Reads saved outputs only; it never downloads, refits or rescores.

Run with:  streamlit run dashboard.py
"""

import json
import matplotlib.pyplot as plt
import pandas as pd
import streamlit as st

from capstone.files import file_sha256
from capstone.history import household_cost_scenarios
from capstone.paths import MONTHLY_DIR, PROTOCOL_PATH
from capstone.scenarios import annual_energy, facility_demand_scenario

MODEL_NAMES = {"ridge": "Ridge (our model)", "seasonal_naive": "Same month last year",
               "last_released": "Latest published price"}
POPULATION = "Dominion (EIA utility 19876), Virginia residential customers"


@st.cache_data
def load_outputs():
    historical = MONTHLY_DIR / "historical"
    run = historical / json.loads((historical / "current.json").read_text())["directory"]
    manifest = json.loads((run / "run.json").read_text())
    # The frozen forecast run is the one whose test report the historical run verified.
    wanted = manifest["inputs"]["test_report"]
    reports = [p for p in sorted((MONTHLY_DIR / "ridge" / "frozen").glob("*/evaluation/test_metrics.json"))
               if file_sha256(p) == wanted]
    if len(reports) != 1:
        raise FileNotFoundError("Could not find the frozen test report verified by the historical run.")
    frozen = reports[0].parents[1]
    return dict(run_id=manifest["run_id"], frozen_id=frozen.name, frozen_at=manifest["frozen_at"],
                annual=pd.read_csv(run / "historical_annual.csv"),
                history=pd.read_csv(run / "data_center_history.csv"),
                monthly=pd.read_csv(MONTHLY_DIR / "study_monthly.csv", dtype={"period": "string"}),
                ridge=pd.read_csv(frozen / "ridge_test.csv", dtype={"target_month": "string"}),
                report=json.loads(reports[0].read_text()),
                protocol=json.loads(PROTOCOL_PATH.read_text()))


def dollars(value):
    return f"{'-' if value < 0 else '+'}${abs(value):,.2f}"


def label(text):
    st.caption(text)


def history_view(d):
    st.subheader("What happened, 2017–2025 (observed)")
    annual = d["annual"]
    fig, ax = plt.subplots(figsize=(8, 3.4))
    ax.plot(annual.year, annual.nominal_price_cents_per_kwh, marker="o", label="Nominal")
    ax.plot(annual.year, annual.real_price_2017_cents_per_kwh, marker="o", label="Real (2017 dollars)")
    ax.set_ylabel("¢/kWh"), ax.legend(frameon=False), ax.spines[["top", "right"]].set_visible(False)
    st.pyplot(fig)
    first, last = annual.iloc[0], annual.iloc[-1]
    real = annual.dropna(subset=["real_price_2017_cents_per_kwh"]).iloc[-1]
    c1, c2, c3 = st.columns(3)
    c1.metric("Nominal price change 2017–2025",
              f"{100 * (last.nominal_price_cents_per_kwh / first.nominal_price_cents_per_kwh - 1):+.1f}%")
    c2.metric(f"Real price change 2017–{int(real.year)}",
              f"{100 * (real.real_price_2017_cents_per_kwh / first.real_price_2017_cents_per_kwh - 1):+.1f}%")
    c3.metric("Use per customer 2017–2025",
              f"{100 * (last.mean_monthly_kwh_per_customer / first.mean_monthly_kwh_per_customer - 1):+.1f}%")
    label(f"Observed. {POPULATION}. Annual price = revenue ÷ sales (EIA-861M); real price uses BLS CPI-U. "
          "2025 has no full-year real price because October 2025 CPI was not published.")

    st.subheader("Data-center demand on Dominion's system (context only)")
    history = d["history"]
    fig, ax = plt.subplots(figsize=(8, 3))
    for measure, rows in history.groupby("measure"):
        ax.plot(rows.year, rows.value_mw, marker="o", label=measure.replace("_", " "))
    ax.set_ylabel("MW"), ax.legend(frameon=False), ax.spines[["top", "right"]].set_visible(False)
    st.pyplot(fig)
    source = history.iloc[0]
    label(f"Observed, provider-wide: {source.scope}, not only Virginia homes. Not a model input and not evidence "
          f"of cause. Source: {source.source_url} (p. {source.source_page}, published {source.publication_date}).")


def forecast_view(d):
    p, report = d["protocol"]["partitions"], d["report"]
    st.subheader("How the forecast was tested")
    st.markdown(f"- **Choose settings:** {p['validation'][0]} to {p['validation'][1]}\n"
                f"- **Set error band:** {p['calibration'][0]} to {p['calibration'][1]}\n"
                f"- **Final test, scored once:** {p['test'][0]} to {p['test'][1]}\n"
                f"- Settings frozen {d['frozen_at'][:10]}. Electricity data assumed to appear "
                f"{d['protocol']['release_delay_months']['electricity']} months late.")

    rows = []
    for model, groups in report["models"].items():
        for group, value in [("2024–25", groups["overall"]), *[(y, v) for y, v in groups["by_year"].items()],
                             *[(f"{s} months", v) for s, v in groups["by_season"].items()]]:
            rows.append(dict(model=MODEL_NAMES[model], period=group, mae=value["mae_cents_per_kwh"]))
    table = pd.DataFrame(rows).pivot(index="period", columns="model", values="mae")[list(MODEL_NAMES.values())]
    st.dataframe(table.style.format("{:.3f}").highlight_min(axis=1, color="#f3d6d2"))
    overall = report["models"]["ridge"]["overall"]
    label("Average absolute error in ¢/kWh on the same test months; lowest in each row highlighted. "
          f"Warm months are {d['protocol']['warm_season_months']}. Ridge band covered "
          f"{overall['interval_covered_months']} of {overall['interval_total_months']} months; "
          f"mean width {overall['mean_interval_width_cents_per_kwh']:.2f}¢; "
          f"bias {overall['mean_error_cents_per_kwh']:+.2f}¢.")

    ridge = d["ridge"].sort_values("target_month")
    months = pd.PeriodIndex(ridge.target_month, freq="M").to_timestamp()
    errors = pd.DataFrame(report["forecast_errors"])
    actual = ridge.set_index("target_month").actual_price_cents_kwh
    fig, ax = plt.subplots(figsize=(8, 3.6))
    ax.fill_between(months, ridge.lower_bound, ridge.upper_bound, color="#dde3ea", label="Ridge error band")
    ax.plot(months, ridge.actual_price_cents_kwh, color="black", lw=2, label="Actual")
    ax.plot(months, ridge.predicted_price_cents_kwh, color="#1F3A5F", ls="--", label=MODEL_NAMES["ridge"])
    for model in ("seasonal_naive", "last_released"):
        e = errors[errors.model_id.eq(model)].set_index("target_month").error_cents_per_kwh
        ax.plot(months, (actual + e.reindex(actual.index)).to_numpy(), lw=1, alpha=0.7, label=MODEL_NAMES[model])
    ax.set_ylabel("¢/kWh"), ax.legend(frameon=False, fontsize=8, ncol=2), ax.spines[["top", "right"]].set_visible(False)
    st.pyplot(fig)
    label(f"Actual is observed; forecasts are predicted from saved frozen run {d['frozen_id']}. {POPULATION}.")


def scenario_view():
    st.subheader("Price scenario (assumed)")
    c1, c2 = st.columns(2)
    usage = c1.number_input("Monthly use (kWh)", 0, 5000, 1000, step=50)
    change = c2.number_input("Assumed price change (¢/kWh)", -10.0, 10.0, 1.0, step=0.1)
    one = household_cost_scenarios([usage], [change]).iloc[0]
    c1.metric("Monthly bill change", dollars(one.monthly_change_usd))
    c2.metric("Yearly bill change", dollars(one.annual_change_usd))
    label("Assumed: kWh × price change ÷ 100, same every month. Not a forecast; excludes fixed charges, taxes "
          "and changes in use, and estimates no data-center effect.")

    st.subheader("Facility demand scenario (assumed)")
    c1, c2, c3 = st.columns(3)
    capacity = c1.number_input("Capacity (MW)", 1.0, 5000.0, 100.0, step=10.0)
    basis = c2.radio("Capacity measures", ["facility", "it"],
                     format_func=lambda b: "Whole facility" if b == "facility" else "IT equipment only")
    pue = c3.number_input("PUE (IT only)", 1.0, 3.0, 1.3, step=0.05, disabled=basis == "facility")
    c1, c2, c3 = st.columns(3)
    utilization = c1.slider("Utilization", 0.05, 1.0, 0.7, step=0.05)
    start = c2.text_input("First operating month", "2027-01")
    ramp = c3.number_input("Ramp-up months", 0, 60, 12)
    try:
        scenario = facility_demand_scenario(capacity, utilization, basis=basis,
                                            pue=pue if basis == "it" else None, start_month=start,
                                            ramp_months=int(ramp), months=36)
    except ValueError as error:
        st.error(str(error))
        return
    st.bar_chart(scenario.set_index("month").energy_mwh, y_label="MWh per month")
    years = annual_energy(scenario).rename(columns=dict(energy_mwh="energy (MWh)", mean_power_mw="mean power (MW)"))
    st.dataframe(years.style.format({"energy (MWh)": "{:,.0f}", "mean power (MW)": "{:.1f}"}), hide_index=True)
    label("Assumed inputs, not a named facility. Planned capacity can be delayed, cancelled, phased or supplied "
          "behind the meter. Energy is not converted to a household bill: that would need utility cost filings.")


def main():
    st.set_page_config(page_title="Data centers and residential electricity costs", layout="centered")
    st.title("Data-center growth and residential electricity costs")
    st.write(POPULATION + ", January 2017 to December 2025.")
    d = load_outputs()
    history, forecast, scenarios = st.tabs(["History", "Forecast", "Scenarios"])
    with history:
        history_view(d)
    with forecast:
        forecast_view(d)
    with scenarios:
        scenario_view()
    st.caption(f"Saved outputs: historical run {d['run_id']}, frozen forecast run {d['frozen_id']}. "
               "No API keys or private settings are read.")


if __name__ == "__main__":
    main()

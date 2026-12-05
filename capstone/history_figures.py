"""Export historical figures with separate calendars, units and service populations."""

from pathlib import Path

def make_historical_figures(monthly, annual, history, pjm, scenarios, output_dir, keep_open=False):
    """Save four publication-sized PNGs; CPI gaps and provider scope stay visible."""
    import matplotlib.pyplot as plt
    from matplotlib.ticker import StrMethodFormatter

    directory = Path(output_dir)
    directory.mkdir(parents=True, exist_ok=True)
    saved = {}

    def finish(fig, name, note):
        fig.text(0.02, 0.015, note, fontsize=8, color="#465467", va="bottom")
        fig.tight_layout(rect=(0, 0.10, 1, 1))
        path = directory / f"{name}.png"
        fig.savefig(path, dpi=240, metadata={"Software": "DATA 400 capstone"})
        saved[name] = path
        if not keep_open:
            plt.close(fig)

    with plt.rc_context({"font.size": 11, "axes.spines.top": False, "axes.spines.right": False,
                         "axes.titleweight": "bold", "axes.titlesize": 14}):
        fig, ax = plt.subplots(figsize=(9, 4.7))
        ax.plot(annual.year, annual.nominal_price_cents_per_kwh, "o-", color="#183f66", label="Nominal")
        ax.plot(annual.year, annual.real_price_2017_cents_per_kwh, "s--", color="#267d76", label="2017 dollars")
        ax.set(title="Dominion Virginia residential annual price", ylabel="Average price (cents/kWh)",
               xticks=annual.year, ylim=(0, float(annual.nominal_price_cents_per_kwh.max()) * 1.2))
        ax.grid(axis="y", alpha=0.18)
        ax.legend(frameon=False)
        missing = int(monthly.cpi_u.isna().sum())
        finish(fig, "annual_prices", "Source: EIA-861M; CPI-U. Annual prices use total revenue / total sales.\n"
               f"{missing} missing CPI month: October 2025. The full-year 2025 real price is not estimated.")

        fig, ax = plt.subplots(figsize=(9, 4.7))
        ax.bar(annual.year, annual.mean_monthly_kwh_per_customer, color="#447ba0", width=0.65)
        ax.set(title="Residential electricity use per customer-month", ylabel="kWh per customer-month",
               xticks=annual.year, ylim=(0, float(annual.mean_monthly_kwh_per_customer.max()) * 1.2))
        ax.grid(axis="y", alpha=0.18)
        ax.set_axisbelow(True)
        finish(fig, "residential_usage", "Source: EIA-861M. Annual sales divided by customer-month exposure.\n"
               "This is an aggregate average, not repeated observations of the same households.")

        fig, axes = plt.subplots(2, 1, figsize=(9, 7.4))
        for measure, label, color, marker in [("billing_demand", "Billing demand", "#183f66", "o"),
                                              ("coincident_demand", "Coincident demand", "#c77934", "s")]:
            frame = history.loc[history.measure.eq(measure)].sort_values("year")
            axes[0].plot(frame.year, frame.value_mw, marker=marker, label=label, color=color)
        axes[0].set(title="Dominion Energy service-territory data-center demand", ylabel="Demand (MW)",
                    xticks=sorted(history.year.unique()), ylim=(0, float(history.value_mw.max()) * 1.18))
        axes[0].legend(frameon=False, fontsize=10)
        axes[1].plot(pjm.year, pjm.historical_july_peak_mw, "o-", color="#606b78")
        axes[1].set(title="Separate PJM context: Dominion Energy provider", ylabel="Historical July peak (MW)",
                    xticks=pjm.year, ylim=(0, float(pjm.historical_july_peak_mw.max()) * 1.18))
        for ax in axes:
            ax.grid(axis="y", alpha=0.18)
            ax.yaxis.set_major_formatter(StrMethodFormatter("{x:,.0f}"))
        finish(fig, "data_center_context", "Sources: Dominion presentation, 29 Sep 2026, p. 3; PJM 2026 accuracy workbook. 2026F excluded.\n"
               "Metrics remain separate. Provider-to-VA residential mapping is unverified; no causal effect is estimated.")

        matrix = scenarios.pivot(index="usage_kwh", columns="price_change_cents_per_kwh", values="monthly_change_usd")
        fig, ax = plt.subplots(figsize=(9, 4.7))
        ax.axis("off")
        ax.set_title("Illustrative monthly electricity expenditure changes", pad=25)
        cells = [[f"{'-' if value < 0 else '+'}${abs(value):,.2f}" for value in row] for row in matrix.to_numpy()]
        table = ax.table(cellText=cells, rowLabels=[f"{value:,.0f} kWh" for value in matrix.index],
                         colLabels=[f"{value:+g} cents/kWh" for value in matrix.columns],
                         cellLoc="center", rowLoc="center", bbox=(0.13, 0.20, 0.85, 0.70))
        table.auto_set_font_size(False)
        table.set_fontsize(11)
        for (row, col), cell in table.get_celld().items():
            cell.set_edgecolor("#d7dfe5")
            if row == 0:
                cell.set_facecolor("#183f66")
                cell.set_text_props(color="white", weight="bold")
            elif col == -1:
                cell.set_facecolor("#e8eff3")
            else:
                cell.set_facecolor("#f3f7f8" if row % 2 else "white")
        finish(fig, "household_scenarios", "Change = fixed monthly kWh x specified cents/kWh change / 100.\n"
               "Scenarios are not forecasts of data-center effects or total bills; fixed charges, taxes and usage changes are excluded.")
    return saved

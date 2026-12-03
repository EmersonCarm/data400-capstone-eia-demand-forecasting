# DATA 400 Capstone: Data Center Growth and Residential Electricity Costs

**Team Members:** Emerson Carmine and Niloy Saha  
**Course:** DATA 400 – Fall 2026  
**Institution:** Dickinson College

## Project Overview

How have residential electricity prices in Virginia changed alongside data-center growth,
and how accurately can we forecast monthly prices? The primary dataset follows Dominion's
Virginia residential customers from 2017 through 2025. The historical case study examines
price and usage trends alongside documented large-load growth. The forecast targets overall
residential prices. The project uses 2024–2025 as the final forecast test period.

The main walkthrough is [notebooks/capstone_walkthrough.ipynb](notebooks/capstone_walkthrough.ipynb),
originally added by Emerson and integrated with the verified data and forecast pipeline.
The notebook calls functions in `capstone/`. The `scripts/` files call the same functions
from the terminal, so both ways of running the project share one implementation.

## Getting Started

### 1. Clone the repository

```bash
git clone https://github.com/EmersonCarm/data400-capstone-eia-demand-forecasting.git
cd data400-capstone-eia-demand-forecasting
```

### 2. Create a Conda environment

```bash
conda create -n data400-eia python=3.11 -y
conda activate data400-eia
```

For later sessions, activate the existing environment with `conda activate data400-eia`.

### 3. Install dependencies

```bash
python -m pip install -r requirements.txt
```

### 4. Build the monthly study data

```bash
python scripts/pull_monthly_sources.py
python scripts/build_monthly_study.py
```

The collector downloads public EIA, NOAA, BLS, and PJM sources without an API key.
It reuses a complete, checksum-verified source manifest on subsequent runs.
Use `--refresh` to capture current source revisions. The offline builder writes
`data/processed/monthly/study_monthly.csv` with 108 Dominion Virginia residential
months, weather and economic controls, and assumed availability dates. Separate
files hold station weather coverage, annual PJM context, and quality checks.
Raw data and generated outputs are ignored by Git.

Initial exploration and model development use
`data/processed/monthly/study_development.csv`, containing the 60 months through
December 2021. The model procedure is now frozen; full-window historical analysis
can proceed without changing the selected forecasting procedure.

For the recorded forecast results, use the captured source cache under
`data/raw/monthly_sources/`. A newer download may contain source revisions. If
the rebuilt study fails the frozen snapshot check, obtain the captured sources
or tables from Niloy rather than changing the freeze record to bypass the check.

### 5. Replay and score the frozen model

```bash
python scripts/ridge_model.py forecast
python scripts/run_price_baselines.py --partitions validation calibration test
```

Each command prints its run directory. Substitute the baseline directory for
`BASELINE_RUN` and the Ridge directory for `RIDGE_RUN`:

```bash
python scripts/evaluate_price_forecasts.py \
  --predictions BASELINE_RUN/baseline_test.csv RIDGE_RUN/ridge_test.csv \
  --partition test --output data/processed/monthly/test_metrics.json
```

The fixed protocol is in `config/monthly_evaluation.json`. The two baselines repeat
the last released electricity price and the same month one year earlier, respectively.
Availability dates implement declared reporting-delay assumptions for a final-vintage backtest.
The notebook runs these comparisons for validation, calibration and test and
saves the reports beside the Ridge forecasts.

## Study data and evaluation rules

The monthly outcome is EIA utility `19876`, state `VA`, residential service.
One row represents one utility-state-month. The main outputs are:

| File | Contents |
| --- | --- |
| `data/processed/monthly/study_monthly.csv` | 108 months, January 2017–December 2025 |
| `data/processed/monthly/study_development.csv` | 60 months, through December 2021 |
| `data/processed/monthly/weather_station_monthly.csv` | 324 station-month summaries and coverage checks |
| `data/processed/monthly/pjm_large_load_context.csv` | Nine annual historical July peaks, labeled separately from the residential population |
| `data/processed/monthly/quality.json` | Source metadata, coverage and output checksums |
| `data/reference/dominion_data_center_history_2026_09_29.csv` | 19 historical billing/coincident-demand labels transcribed from the source chart, with companion metadata |

Revenue is in thousands of dollars and sales in MWh. Average nominal price in
cents/kWh is `100 * revenue_thousand_usd / sales_mwh`; use per customer is
`1000 * sales_mwh / customers`. Annual prices use annual revenue divided by annual
sales, rather than averaging monthly prices. Monthly customer counts are stocks;
summing them does not count unique annual customers.

Controls include Dulles, Richmond and Norfolk weather, national all-items CPI-U,
and Henry Hub natural gas prices. Weather summaries require valid temperature
pairs on at least 95% of days at each station. October 2025 CPI remains missing
with its BLS source explanation. The frozen model uses the latest available
complete year-over-year CPI pair; it does not interpolate the missing month.

| Period | Role |
| --- | --- |
| 2017 | Source history and lag warmup |
| 2018–2020 | Initial release-eligible model fitting |
| 2021 | Twelve validation targets for model selection |
| October 2022–September 2023 | Twelve calibration targets for the fixed error band |
| 2024–2025 | Twenty-four final test targets |

Each forecast is issued at month-end for the following month. Electricity data
is assumed available after three calendar months; controls after one month.
Historical publication vintages have not been reconstructed: this is a lagged
final-vintage backtest. Availability is checked at each forecast origin, and
scaling uses only its eligible training rows.

The frozen Ridge model predicts year-over-year price change using the latest
released year-over-year price change and CPI inflation, with `alpha=30`. Its
settings were chosen among 24 candidates using only the 2021 validation MAE.
The last-released-price and seasonal-naive baselines use the same scoring months.
The error-band radius is the largest of the 12 absolute calibration errors,
held fixed for all test forecasts using the protocol's December 31, 2023 cutoff.
Bounds are not clipped.

The full protocol is in [config/monthly_evaluation.json](config/monthly_evaluation.json),
and the freeze record is in [config/ridge_procedure.json](config/ridge_procedure.json).
Forecast columns and validation rules are defined in
[capstone/forecasting.py](capstone/forecasting.py). Saved runs record input and
implementation checksums, runtime details and the Git revision. Replays verify
the approved source snapshot and original validation forecasts. Do not run
model selection again or overwrite the frozen procedure to reproduce results.

PJM and Dominion data-center demand series remain separate descriptive context.
Their geography is not verified as the VA-only residential utility population.
The annual audit also retains an unresolved 2017 monthly-versus-annual revenue
discrepancy of about 1.369%. These limitations must remain visible in interpretation.

## Earlier hourly grid-demand work

The earlier EIA-930 pipeline covers PJM, ERCO (Texas), CISO (California) and ISNE
(New England). It is optional grid context; the monthly price model does not use
the hourly table. New hourly downloads require `EIA_API_KEY` in a local `.env`
file or environment variable. A matching complete cache works without a key.

```bash
for region_code in PJM ERCO CISO ISNE; do
  python scripts/pull_eia_sample.py --ba "$region_code" \
    --start 2019-01-01T00 --end 2025-12-31T23 || break
done
python scripts/build_shared_dataset.py
```

The output `data/processed/demand_hourly.parquet` has one row per region and UTC
hour-ending timestamp: `ts_utc`, `ba`, `demand_mwh`, `forecast_mwh`, `is_imputed`.
Measurements are MWh, missing values remain missing and `is_imputed` is False.
The four-region 2019–2025 table has 245,472 rows; source revisions can change
measurements and missing-value counts.
The collector caches requests under `.cache/eia/`; `--refresh` downloads source
revisions. Quality reports are generated locally under `docs/`. The small
September 2025 PJM CSV sample and its regression-test quality fixture remain in Git.

## Run checks

Run the offline data pipeline checks:

```bash
python -m unittest discover -s tests -v
```

## Use it from a notebook

The notebook imports the `capstone` package. Terminal scripts are thin wrappers
around that same package, and are useful for running one step or automating a run:

| Terminal entry point | Purpose |
| --- | --- |
| `scripts/pull_monthly_sources.py` | Download or verify the source cache |
| `scripts/build_monthly_study.py` | Build the monthly study tables |
| `scripts/explore_development.py` | Create development-period figures and tables |
| `scripts/ridge_model.py forecast` | Replay the frozen Ridge procedure |
| `scripts/run_price_baselines.py` | Export the two baseline forecasts |
| `scripts/evaluate_price_forecasts.py` | Score saved forecasts on the same calendar |
| `scripts/pull_annual_sources.py`, `scripts/build_annual_audit.py` | Collect annual sources and reconcile them with the monthly data |

Install `requirements.txt` in `data400-eia`, then register its Jupyter kernel once:

```bash
python -m ipykernel install --user --name data400-eia --display-name "Python (data400-eia)"
```

In VS Code or Jupyter, select that kernel and run the notebook from top to bottom.

```python
import capstone as cap

cap.protocol_timeline()                       # which months are used for what
dev = cap.load_study_table("development")     # 2017 to 2021 only
cap.run_exploration()                         # figures and tables
procedure = cap.load_frozen_procedure(cap.PROCEDURE_PATH, cap.load_protocol())
ridge = cap.run_frozen_forecasts()            # replay validation, calibration and test forecasts
```

Open [notebooks/capstone_walkthrough.ipynb](notebooks/capstone_walkthrough.ipynb) for the full sequence with
readable tables and figures after each step. Modules: `sources` (downloads), `parsers`, `prices`, `study`
(monthly tables), `annual` and `audit` (annual reconciliation), `forecasting` (release-date rules, baselines),
`baselines`, `evaluation` (scoring), `explore`, `ridge`, `hourly` (grid demand) and `display` (readable output).

The model is already frozen. Replaying it requires the approved study snapshot;
a source mismatch stops execution. Ask Niloy for the captured sources or tables
if a fresh download differs. Do not reselect settings or overwrite the procedure
to bypass a check. Generated figures live under
`data/processed/monthly/exploration/`; versioned forecasts and JSON metrics stay
under `data/processed/monthly/`. These outputs are Git ignored, so notebook runs
preserve a clean working tree.

## Project Structure

```text
data400-capstone/
├── data/
│   ├── raw/             # Original downloaded data
│   ├── processed/       # Cleaned and formatted data
│   └── reference/       # Source chart transcription and metadata
├── capstone/            # The code: one importable package (see below)
├── scripts/             # Thin command-line wrappers around capstone/
├── notebooks/           # capstone_walkthrough.ipynb: every step, with readable output
├── config/              # Evaluation protocol and frozen model record
├── tests/               # Offline pipeline tests and fixtures
├── .cache/eia/          # Local download caches (not committed)
├── .env                 # Private API key (not committed)
├── .env.example         # Placeholder configuration
├── .gitignore
├── requirements.txt
└── README.md
```

## Analysis

- Examine monthly prices and residential electricity use alongside documented large-load trends.
- Compare Ridge regression with the last published price and the price from the same month a year earlier.
- Evaluate forecasts in time order, accounting for reporting delays. Report MAE and RMSE on the reserved test months.

## Project Status

Niloy's monthly data pipeline, release rules, two baselines, and independent scoring
tools are implemented. The study has 108 months, 324 station-month weather summaries,
and nine years of separately labeled PJM context. The current BLS snapshot has a
missing October 2025 CPI value with its source footnote preserved.

The Ridge stage is implemented in `capstone/ridge.py`, with exploratory figures from
`capstone/explore.py` (run through `scripts/ridge_model.py` and `scripts/explore_development.py`).
The procedure was selected on 2021 validation and evaluated on all 24 months in
2024–2025 using the captured historical snapshot and declared reporting delays.
Final MAE is 0.693997 cents/kWh for Ridge, 0.852899 for seasonal naive and 0.907011
for the last-released-price baseline. Package migration preserves the original
selection, freeze date and forecasts; its provenance is recorded in
`config/ridge_procedure.json`. The notebook saves validation, calibration and test
reports alongside the immutable forecast run.

Historical data-center analysis, household cost scenarios, and final report,
presentation and poster interpretation remain team work. Data-center geography
is unverified for a VA-only comparison, and associations do not establish a
causal household surcharge. The earlier hourly pipeline remains grid context.

## References

- [EIA monthly utility sales and revenue data](https://www.eia.gov/electricity/data/eia861m/)
- [EIA annual utility data](https://www.eia.gov/electricity/data/eia861/)
- [NOAA daily weather data API](https://www.ncei.noaa.gov/support/access-data-service-api-user-documentation)
- [BLS CPI API](https://www.bls.gov/developers/api_signature_v2.htm)
- [BLS explanation of the October 2025 CPI gap](https://www.bls.gov/cpi/additional-resources/2025-federal-government-shutdown-impact-cpi-faq.htm)
- [EIA Henry Hub natural gas prices](https://www.eia.gov/dnav/ng/hist/rngwhhdm.htm)
- [PJM 2026 load forecast accuracy workbook](https://www.pjm.com/-/media/DotCom/planning/res-adeq/load-forecast/2026-accuracy-report.xlsx)
- [EIA Hourly Electric Grid Monitor](https://www.eia.gov/electricity/gridmonitor/about)
- [Virginia JLARC study of data centers](https://jlarc.virginia.gov/landing-2024-data-centers-in-virginia.asp)
- Hong, T., & Fan, S. (2016). *Probabilistic electric load forecasting: A tutorial review.* International Journal of Forecasting.

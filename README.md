# DATA 400 Capstone: Data Center Growth and Residential Electricity Costs

**Team:** Emerson Carmine, Duc Anh Vu and Niloy Saha

**Course:** DATA 400, Fall 2026, Dickinson College

## About the project

We are studying how residential electricity prices in Virginia have changed
alongside data-center growth, and how well we can predict monthly prices.
Our main dataset covers Dominion's Virginia residential customers from 2017
through 2025: 108 monthly observations.

The project combines a historical case study with a price-forecasting model.
Data-center demand is used as background context. The current analysis does
not establish that data centers caused a particular change in household bills.

## Data

- [EIA monthly utility data](https://www.eia.gov/electricity/data/eia861m/): residential revenue, electricity sales and customer counts for Dominion Virginia.
- [EIA annual utility data](https://www.eia.gov/electricity/data/eia861/): checks against the monthly totals.
- [NOAA weather data](https://www.ncei.noaa.gov/support/access-data-service-api-user-documentation): temperature records from Dulles, Richmond and Norfolk.
- [BLS CPI](https://www.bls.gov/developers/api_signature_v2.htm): inflation.
- [EIA Henry Hub prices](https://www.eia.gov/dnav/ng/hist/rngwhhdm.htm): natural gas prices.
- [PJM large-load data](https://www.pjm.com/-/media/DotCom/planning/res-adeq/load-forecast/2026-accuracy-report.xlsx) and [Dominion source notes](data/reference/dominion_data_center_history_2026_09_29.json): separate historical demand context.

Average electricity prices are calculated from residential revenue and sales,
and reported in cents per kWh. The main output is
`data/processed/monthly/study_monthly.csv`. A development table through 2021 is
saved separately as `study_development.csv`.

## Setup

```bash
git clone https://github.com/EmersonCarm/data400-capstone-eia-demand-forecasting.git
cd data400-capstone-eia-demand-forecasting
conda create -n data400-eia python=3.11 -y
conda activate data400-eia
python -m pip install -r requirements.txt
```

For later sessions, activate the existing environment with
`conda activate data400-eia`. No random seeds are needed: Ridge is solved in
closed form and the baselines and ETS/Theta fits are deterministic.

[DATA_AND_README_GUIDE.md](DATA_AND_README_GUIDE.md) is our full Data and ReadMe Guide:
sources and permissions, cleaning steps, every variable and unit, missing
values, and the exact order of steps to reproduce the results.

Final documents are in [`docs/`](docs/):

- [Report](docs/DATA400_Report.pdf)
- [Poster](docs/DATA400_Poster.pdf)
- [Data and ReadMe Guide](docs/DATA400_Data_and_ReadMe_Guide.pdf)
- [Team contributions](docs/DATA400_Team_Contributions.pdf)
- [AI-use disclosure](docs/DATA400_AI_Use_Disclosure.pdf)
- [Literature review](docs/DATA400_Literature_Review.pdf): summaries of 10 studies
  that compare utilities, states, counties or ZIP codes with and without data
  centers. Our one-utility data cannot make that comparison, so we rely on these
  studies for the question of whether data centers raise household prices.

## Run the project

Open [notebooks/capstone_walkthrough.ipynb](notebooks/capstone_walkthrough.ipynb)
in VS Code or Jupyter. Register the environment as a kernel once:

```bash
python -m ipykernel install --user --name data400-eia --display-name "Python (data400-eia)"
```

Select **Python (data400-eia)** and run the notebook from top to bottom. It
prepares the data, shows development-period charts, runs the fixed model and
compares its forecasts with the baselines. The source files we used are
included in the repository under `data/raw/monthly_sources/` and
`data/raw/annual_context/`, with a checksum manifest, so the pipeline runs
offline and reproduces our recorded results exactly. No API key is needed.
Do not use `--refresh`: EIA and BLS revise past values, so a new download can
differ from the files we used and fail the frozen-model checks.

You can also run individual steps from the terminal:

```bash
python scripts/pull_monthly_sources.py
python scripts/build_monthly_study.py
python scripts/ridge_model.py forecast
python scripts/run_price_baselines.py --partitions validation calibration test
```

The notebook and scripts both use the code in `capstone/`. The scripts are useful
when running one step without opening the notebook. The notebook also scores
the forecasts and saves charts, predictions and comparison reports under
`data/processed/monthly/`. Downloaded data and generated outputs stay local.

The notebook also builds the historical case study and household scenarios.
It saves annual tables, four figures, editable report text, a report PDF and an
early 36 x 24-inch poster draft under `data/processed/monthly/historical/`. Our
final poster and report are separate files in the course submission. For a terminal
run after scoring the model:

```bash
python scripts/pull_annual_sources.py
python scripts/build_historical_case_study.py --test-report SCORES_DIR/test_metrics.json
```

Replace `SCORES_DIR` with the directory printed after **Saved reports:** in the notebook. Generated
materials stay local; the code to reproduce them is included in the repository.

## Model and evaluation

The Ridge regression model uses recent released price changes and inflation to
predict the following month's average electricity price. We compare it with
two simple baselines: the latest available price and the same month a year earlier.

| Period | Use |
| --- | --- |
| 2021 | Model selection and validation |
| October 2022–September 2023 | Calibration of the forecast error band |
| 2024–2025 | Final test: 24 months |

Earlier years provide training data and lag history. The model settings are
fixed, while coefficients are refitted each month using eligible observations.
The calendar and selected settings are saved in
[config/monthly_evaluation.json](config/monthly_evaluation.json) and
[config/ridge_procedure.json](config/ridge_procedure.json).

The recorded test results are:

| Method | MAE (cents/kWh) |
| --- | ---: |
| Ridge regression | 0.694 |
| Same month one year earlier | 0.853 |
| Latest available price | 0.907 |

MAE is the average absolute difference between the predicted and observed price.
All three methods are scored on the same 24 test months.

## Limitations

- Data-center demand coverage is not yet verified to match the Virginia residential service area, so it remains separate context.
- Reporting delays are assumed to be three months for electricity and one month for controls. The backtest uses revised historical data rather than original release snapshots.
- October 2025 CPI is missing in the source. The model uses the latest available complete inflation pair without interpolating it.
- The annual data audit retains an unresolved difference of about 1.37% between the 2017 monthly and annual revenue totals.

## Repository layout

```text
notebooks/       Main walkthrough, tables and charts
capstone/        Shared data, modeling and evaluation code
scripts/         Terminal commands for individual steps
config/          Evaluation calendar and frozen model settings
data/reference/  Data-center chart values and source notes
tests/           Pipeline and forecasting tests
```

The earlier hourly EIA demand scripts remain available for optional grid context.
New hourly downloads require an EIA API key in a local `.env` file; they are
separate from the monthly price model.

## Current progress

The data pipeline, notebook, Ridge model, baselines and forecast evaluation are
implemented. The historical case study and household scenarios now produce tables,
figures, report text and a poster draft. In the captured data, nominal annual price
rose about 30% from 2017 to 2025; the last complete real-price comparison fell
about 5.7% from 2017 to 2024. These are different comparison periods. The separate
annual EIA source gives about 31.9% nominal growth, with the source discrepancy retained.

A small dashboard reads the saved outputs (it never downloads, refits or
rescores) and has three views: history, the frozen forecast test, and
assumption-based price and facility-demand scenarios. After running the
notebook once:

```bash
streamlit run dashboard.py
```

Facility-demand scenarios (`capstone/scenarios.py`) convert an assumed capacity,
utilization, PUE and ramp-up into monthly energy. They are conditional
calculations, not measurements of a named facility or household bill effects.

### Extra forecasts tried after the test (the frozen result is unchanged)

After we scored the 2024–25 test, we tried more forecasters on months published before 2024,
using the same release delays. None of these replace the frozen Ridge result.

- **ETS and Theta** (`capstone/classical.py`, notebook section 11). Exponential smoothing with
  additive trend and seasonality (ETS) and the Theta method are fitted only on prices released at
  each origin and forecast four months ahead. Their average had the lowest error in both pre-test
  partitions. Its error band, set with the same calibration rule, is narrower than Ridge's.
- **Ridge averaged with the latest published price** (`capstone/combination.py`, notebook
  section 10). This also helped, but less than ETS and Theta.
- **No improvement** from adding weather, usage, gas or price-spike inputs, changing the Ridge
  penalty, a rolling training window, bias correction, or weights learned from recent errors.

| MAE (cents/kWh) | Ridge (frozen) | Theta + ETS average | Ridge + latest-price average | Latest price | Same month |
|---|---|---|---|---|---|
| Validation 2021 | 0.457 | **0.310** | 0.628 | 0.947 | 0.523 |
| Calibration Oct 2022–Sep 2023 | 1.277 | **0.697** | 0.861 | 0.760 | 1.694 |
| Test 2024–25 (scored after the fact for the new methods) | 0.694 | **0.628** | 0.644 | 0.907 | 0.853 |
| Test band coverage and width | 24/24, 4.64 | 22/24, 3.10 | none | 19/24, 3.00 | 24/24, 5.19 |

We tried about 30 variants and the test has only 24 months, so we treat Theta + ETS as a
promising candidate rather than a proven improvement. A fair test would name it in advance and
score it on months after 2025.

Run the tests with:

```bash
python -m unittest discover -s tests
```

# Data and ReadMe Guide

DATA 400 Capstone, Fall 2026, Dickinson College
Emerson Carmine, Duc Anh Vu and Niloy Saha

This guide explains where our data comes from, what we did to it, what every
variable means, and the exact steps to rebuild our results. The README gives a
shorter overview of the project.

## 1. Project in one paragraph

We built a monthly dataset for Dominion Energy's Virginia residential customers
from January 2017 to December 2025 (108 months). We used it to describe how
household electricity prices changed while data-center demand grew, and to test
whether a Ridge regression forecasts next month's average price better than two
simple baselines. The data-center series is background context only. Nothing in
this project estimates a causal effect of data centers on prices.

## 2. Data sources and permissions

| Source | What we took | Access | Permissions |
|---|---|---|---|
| EIA-861M monthly sales to ultimate customers | Residential revenue, sales and customers for utility 19876 (Dominion), Virginia | Public Excel workbooks, no key | U.S. federal government data; EIA states its data is public and free to reuse with citation |
| EIA-861 annual | Annual revenue and sales, used only to check the monthly totals | Public workbooks | Same as above |
| BLS CPI-U, series CUUR0000SA0 | National all-items CPI, not seasonally adjusted | BLS public API v2, no key | U.S. federal government data, public |
| NOAA GHCN daily | Daily max and min temperature at Dulles (USW00093738), Richmond (USW00013740) and Norfolk (USW00013737) | NOAA access data service, no key | U.S. federal government data, public |
| EIA Henry Hub spot price | Monthly natural gas price, dollars per million Btu | Public EIA page | U.S. federal government data, public |
| PJM 2026 load forecast accuracy workbook | Dominion "Historical July Peak" large-load rows | Public download from pjm.com | Publicly posted by PJM; we store a few derived annual values and cite the source |
| PJM Large Load Additions presentation (Sept. 29, 2026) | Dominion data-center billing demand by year, read from labeled chart values | Public PDF from pjm.com | Same as above; the page, URL and file checksum are saved in `data/reference/` |

No data in this project describes individual people. Customer counts are
utility totals. No personally identifiable information, licensed files or
credentials are stored in the repository. The EIA API key used by the older
hourly scripts lives only in a local `.env` file, which Git ignores. The monthly
pipeline does not need a key at all.

## 3. How the data is collected

`scripts/pull_monthly_sources.py` downloads all 15 monthly sources. Each file is
saved under `data/raw/monthly_sources/` with its SHA-256 checksum as its name,
and `manifest.json` records the request, original filename, checksum and
download time. Later runs read the saved files and check every checksum, so the
build works offline and fails loudly if a file changed.

`--refresh` downloads everything again and only replaces the manifest after
every download succeeds. Because EIA and BLS revise past values, a fresh
download can differ from ours. The files we used are included
in the repository under `data/raw/monthly_sources/` and `data/raw/annual_context/`,
so reproducing our numbers needs no download.

## 4. Cleaning and transformation

All steps are in the `capstone/` package and run in this order.

1. **Select the utility.** Keep only EIA utility 19876 in Virginia, residential
   sector. The key is (`utility_id`, `state`, `period`). The build stops if a month
   is duplicated or missing.
2. **Compute price and use.** Price in cents per kWh is
   `100 * revenue_thousand_usd / sales_mwh`. Use per customer in kWh is
   `1000 * sales_mwh / customers`.
3. **Weather.** Daily readings are kept only when the NOAA quality flag is empty,
   both temperatures are between -100 and 70 C and the maximum is at least the
   minimum. A station-month counts only when at least 95% of its days pass. The
   monthly value is the equal-weight average of the three stations, and only when
   all three pass. Degree days use a base of 18.33 C (65 F).
4. **CPI.** Monthly values M01 to M12 are kept and the M13 annual average is dropped.
5. **Inflation adjustment.** The real price is the nominal price multiplied by
   the 2017 average CPI divided by that month's CPI, so it is in 2017 dollars.
6. **Annual prices.** Annual prices are total revenue divided by total sales for
   the year, not an average of the monthly prices. For the real annual price,
   each month's revenue is deflated first, and a year is reported only when all
   twelve CPI months exist.
7. **Release dates.** Each row gets the date its value would have been public:
   three months after the month ends for electricity, and one month for weather,
   CPI and gas. Forecasts can only use rows that were public on the forecast date.
8. **Data-center context.** PJM and Dominion values stay in their own annual
   tables. They are never joined to the monthly price data or used as model inputs,
   because their geography (Dominion's whole service area) does not match the
   Virginia residential customers.

Nothing is smoothed, interpolated or dropped as an outlier.

## 5. Variables and units

Main file: `data/processed/monthly/study_monthly.csv`, 108 rows, one per month.
`study_development.csv` holds the same columns for the 60 months through
December 2021, which is all we looked at while building the model.

| Column | Unit | Meaning |
|---|---|---|
| `period` | YYYY-MM | Calendar month |
| `utility_id`, `utility_name`, `state` | none | EIA reporting identity, always 19876 / VA |
| `data_status`, `source_file` | none | EIA status flag and the workbook the row came from |
| `ownership` | none | EIA ownership class |
| `revenue_thousand_usd` | thousand nominal dollars | Residential revenue |
| `sales_mwh` | MWh | Residential electricity sales |
| `customers` | count | Residential customers that month |
| `price_cents_per_kwh` | cents per kWh, nominal | Average price, the forecast target |
| `kwh_per_customer` | kWh per customer-month | Average monthly use |
| `weather_stations_valid` | count (0 to 3) | Stations meeting the 95% coverage rule |
| `weather_tmean_c` | degrees C | Average monthly mean temperature |
| `weather_hdd_c_days`, `weather_cdd_c_days` | degree-days (C) | Heating and cooling degree days, base 18.33 C |
| `cpi_u` | index, 1982-84 = 100 | CPI-U, not seasonally adjusted |
| `cpi_note` | text | BLS footnote, filled only for October 2025 |
| `henry_hub_usd_mmbtu` | dollars per million Btu | Natural gas spot price |
| `real_price_2017_cents_per_kwh` | cents per kWh, 2017 dollars | Inflation-adjusted price, descriptive only |
| `electricity_available_date` | date | Month end plus three months |
| `controls_available_date` | date | Month end plus one month |

Other outputs:

| File | Contents |
|---|---|
| `data/processed/monthly/weather_station_monthly.csv` | 324 station-months with valid-day counts |
| `data/processed/monthly/pjm_large_load_context.csv` | Nine annual Dominion July large-load peaks (MW) |
| `data/processed/monthly/quality.json` | Coverage counts, source details and output checksums |
| `data/reference/dominion_data_center_history_2026_09_29.json` | Data-center billing demand by year (MW) with source page and checksum |
| `config/monthly_evaluation.json` | Release delays and the evaluation calendar |
| `config/ridge_procedure.json` | The frozen Ridge settings and their fingerprints |

## 6. Missing values

- In `study_monthly.csv` the only missing value is **October 2025 CPI**. BLS did
  not collect or publish it because of the 2025 federal government shutdown. We
  keep it blank, store the BLS footnote in `cpi_note`, and leave
  `real_price_2017_cents_per_kwh` blank for that month. We do not fill it in.
- Because of that gap, there is no full-year real price for 2025. Real-price
  comparisons stop at 2024.
- When a forecast needs 12-month inflation, the model uses the latest released
  month that has both values present. This rule was fixed before testing.
- Weather months failing the coverage rule would be blank rather than estimated.
  No month in the study failed it.
- Blank means missing. A blank is never turned into zero.

Known data issues we could not fix: the 2017 monthly and annual EIA revenue
totals differ by about 1.37%, and we report both. Our backtest uses today's
revised data, not the values as first published.

## 7. Repository layout

```text
capstone/        Shared code: sources, cleaning, forecasting, evaluation, history
scripts/         One terminal command per step (thin wrappers around capstone/)
notebooks/       capstone_walkthrough.ipynb, the main end-to-end walkthrough
config/          Evaluation calendar and frozen Ridge settings
data/reference/  Data-center source values and notes (tracked)
data/raw/        Downloaded sources (local only, not in Git)
data/processed/  Built tables, forecasts, scores and figures (local only, not in Git)
tests/           135 automated tests
dashboard.py     Read-only Streamlit dashboard over saved outputs
```

## 8. Setup

```bash
git clone https://github.com/EmersonCarm/data400-capstone-eia-demand-forecasting.git
cd data400-capstone-eia-demand-forecasting
conda create -n data400-eia python=3.11 -y
conda activate data400-eia
python -m pip install -r requirements.txt
```

Package versions are bounded in `requirements.txt`, and every scoring run saves
the exact Python and package versions it used. No random seeds are needed:
Ridge is solved in closed form, the baselines and the ETS/Theta fits are
deterministic, and nothing in the pipeline samples randomly.

## 9. Reproduce the results, step by step

Run from the repository root with the environment active. The source files
we used are already in `data/raw/monthly_sources/` and `data/raw/annual_context/`,
so step 1 only verifies their checksums and nothing is downloaded.

| Step | Command | Output |
|---|---|---|
| 1. Get sources | `python scripts/pull_monthly_sources.py` | `data/raw/monthly_sources/` and its manifest |
| 2. Build the study table | `python scripts/build_monthly_study.py` | `study_monthly.csv`, `study_development.csv`, `quality.json` |
| 3. Frozen Ridge forecasts | `python scripts/ridge_model.py forecast` | Validation, calibration and test forecasts under `ridge/frozen/` |
| 4. Baseline forecasts | `python scripts/run_price_baselines.py --partitions validation calibration test` | Baseline forecasts and error bands under `baselines/` |
| 5. Score the test | `python scripts/evaluate_price_forecasts.py --predictions BASELINE_DIR/baseline_test.csv RIDGE_DIR/ridge_test.csv --partition test --output RIDGE_DIR/evaluation/test_metrics.json` | MAE, RMSE, bias, band coverage, by year and season |
| 5b. Win counts and sign test | `python scripts/paired_sign_test.py RIDGE_DIR/evaluation/test_metrics.json` | Months Ridge beat each baseline, with sign-test p-values |
| 6. History and scenarios | `python scripts/pull_annual_sources.py` then `python scripts/build_historical_case_study.py --test-report RIDGE_DIR/evaluation/test_metrics.json` | Annual tables, figures and scenarios under `historical/` |
| 7. Check everything | `python -m unittest discover -s tests` | 135 tests should pass. Tests that compare against our recorded results run only after steps 1 to 6, so run them last |

Replace `BASELINE_DIR` and `RIDGE_DIR` with the folders printed by steps 3 and
4. All of these folders are under `data/processed/monthly/`.

The easier route is to open `notebooks/capstone_walkthrough.ipynb`, choose the
`data400-eia` kernel and run all cells. It does steps 2 to 6 in order and saves
the same files. Then `streamlit run dashboard.py` opens the dashboard.

What you should see: Ridge test MAE 0.694 cents per kWh, against 0.853 for the
same month last year and 0.907 for the latest published price, with all 24
actual test prices inside Ridge's +/- 2.32 cent band.

## 10. Rules that protect the results

- The Ridge settings in `config/ridge_procedure.json` were chosen on 2021 only
  and frozen on December 2, 2026, before the 2024 to 2025 test was scored. Tests
  fail if the settings or the code they point to change.
- If a source file's checksum does not match the manifest, the build stops
  instead of silently using different data.
- The ETS and Theta forecasts in the README were tried after the test and are
  reported separately. They do not replace the frozen result.

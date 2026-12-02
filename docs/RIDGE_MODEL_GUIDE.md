# Ridge model: features, selection, and frozen procedure

This covers the modeling half of the monthly price study: exploratory analysis,
the Ridge feature set, validation-only selection, and the calibration and test
forecasts that `evaluate_price_forecasts.py` scores. It follows the timing rules
in `config/monthly_evaluation.json` and the export format in
[MONTHLY_DATA_GUIDE.md](MONTHLY_DATA_GUIDE.md).

## Commands

Build the study data first (`pull_monthly_sources.py`, then `build_monthly_study.py`).

```bash
# 1. Exploratory figures and tables from 2017 to 2021 only
python scripts/explore_development.py

# 2. Replay the already frozen procedure; do not repeat model selection
python scripts/ridge_model.py forecast

# 3. Score against the baselines on identical months
python scripts/run_price_baselines.py --partitions validation calibration test
python scripts/evaluate_price_forecasts.py \
  --predictions BASELINE_RUN/baseline_validation.csv \
                data/processed/monthly/ridge/frozen/FROZEN_RUN/ridge_validation.csv \
  --partition validation --output data/processed/monthly/ridge/validation_metrics.json
python scripts/evaluate_price_forecasts.py \
  --predictions BASELINE_RUN/baseline_test.csv \
                data/processed/monthly/ridge/frozen/FROZEN_RUN/ridge_test.csv \
  --partition test --output data/processed/monthly/ridge/test_metrics.json
```

Each command prints the run directory to substitute for the capitalized names.

## What each stage is allowed to see

`explore_development.py` and `ridge_model.py select` reject any input that runs
past December 2021. Both default to `study_development.csv`. No 2022 to 2025
outcome enters exploration or model choice.

`ridge_model.py forecast` reads `study_monthly.csv`, but first checks that
the model, shared forecasting rules and file helpers match the recorded fingerprint
(line endings are ignored), the evaluation protocol is unchanged, and the approved
full study snapshot matches its LF-normalized checksum. It then rebuilds the validation forecasts
from the full table and requires them to match the frozen selection export byte
for byte, including when no selection CSV exists locally. A mismatch may indicate
changed source values, numerical software or predictive logic; it is not by itself
proof of leakage. Restore the approved snapshot and implementation before proceeding.

The package migration is recorded separately from the original selection and
freeze timestamp. It verifies all 48 original forecasts without rerunning model
selection. Runtime metadata participates in forecast run identity, so another
Git revision or environment gets a separate immutable run rather than overwriting
the earlier manifest. The shared notebook saves all three evaluation reports.

## Forecast features

At the month-end origin before target month T, the declared delays release prices
through T-4 and controls through T-2. Every feature value is checked with
`require_available` at the origin of the row it belongs to. Historical training
rows are built exactly as their own forecasts would have been.

| Feature | Definition | Group |
| --- | --- | --- |
| `price_yoy_recent` | price(T-4) minus price(T-16): the latest known year-over-year change | price (always) |
| `price_lag12` | price(T-12), the seasonal anchor | price, level form only |
| `price_lag4` | price(T-4), the latest released price | price, level form only |
| `gas_lag2` | Henry Hub at T-2 | gas |
| `gas_change_12m` | Henry Hub at T-2 minus T-14 | gas |
| `cpi_inflation_12m` | 12-month CPI-U inflation (%) at T-2 | cpi |

Target forms:

- `yoy_change`: Ridge predicts price(T) minus price(T-12), and the forecast adds
  back price(T-12). Heavy shrinkage collapses this to seasonal naive plus the
  average training drift, so the baseline is the fallback the penalty pulls toward.
- `level`: Ridge predicts price(T) directly from the lags above.

Target-month weather is not a feature: it is unknown at the origin. Weather enters
indirectly through the seasonal anchor. PJM large-load data is annual, has nine
historical values, and covers a different population, so it is kept out of the
forecast as the data guide specifies.

**Missing CPI (October 2025).** Inflation comes from the latest released month
where both that month and the month a year earlier are present. When October 2025
is missing, the December 2025 forecast uses September 2025 inflation. Nothing is
interpolated, and no later observation is used.

## Selection grid

Declared in `ridge_model.py` before any study data was opened:

- Target form: `yoy_change`, `level`
- Feature groups added to price: none, gas, CPI, gas and CPI
- Ridge penalty `alpha`: 0.3, 3, 30 (features z-scored, unpenalized intercept)

That gives 24 candidates scored by validation MAE over January to December 2021.
Ties go to fewer features, then the larger penalty. With 24 candidates and 12
scoring months, the winner's validation MAE is optimistic; the calibration and
test periods give the honest numbers. `validation_grid.csv` records every
candidate's score, so the report can show the full comparison, not just the winner.

## Fitting and intervals

- **Refit:** at every monthly origin, on every release-eligible label from January
  2018. Labels without 16 months of earlier price history (through April 2018) are
  dropped, so the first validation origin fits on 29 rows. Each export row records
  its actual `training_rows` and `training_label_cutoff`.
- **Scaling:** mean and standard deviation from that origin's training rows only.
- **Interval:** the protocol's order statistic of the 12 absolute calibration
  errors (the largest one, for 12 observations), fixed as of December 31, 2023.
  Test bounds are forecast plus or minus that radius.
- **Negative values:** none expected at these price levels; none are clipped.

## Outputs

| Path under `data/processed/monthly/ridge/` | Contents |
| --- | --- |
| `selection/RUN/validation_grid.csv` | Every candidate's validation MAE, RMSE, and bias, with the seasonal-naive reference |
| `selection/RUN/ridge_validation.csv` | The chosen model's 12 validation forecasts in export format |
| `selection/RUN/validation_coefficients.csv` | Coefficients (original units) at each validation origin |
| `frozen/RUN/ridge_calibration.csv`, `ridge_test.csv` | 12 calibration and 24 test forecasts; test rows carry bounds |
| `frozen/RUN/ridge_validation.csv` | Verified replay of the original twelve selected validation forecasts |
| `frozen/RUN/evaluation/*_metrics.json` | Notebook validation, calibration and test comparisons with both baselines |
| `frozen/RUN/coefficients.csv` | Coefficients at each calibration and test origin |
| `frozen/RUN/calibration_radii.json`, `procedure.json`, `run.json` | Interval radius, frozen procedure copy, checksums and runtime |

`config/ridge_procedure.json` is the freeze record and should be committed.
Re-running `select` refuses to overwrite it without `--overwrite-procedure`.
Any re-freeze after test results are seen must be reported as a later exploratory
procedure, not as the original test.

## Tests

`tests/test_ridge_model.py` uses an invented price series (not research data) to check:
feature lags; that changing prices, gas, and CPI after the origin leaves a forecast
unchanged; the CPI fallback; that heavy shrinkage reproduces seasonal naive plus
drift; the Ridge solver against least squares; that selection refuses post-2021
data; and a full select, freeze, and forecast run accepted by the evaluator.

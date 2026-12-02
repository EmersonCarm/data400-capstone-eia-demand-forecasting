# AI assistance disclosure

## Tool and purpose

OpenAI Codex assisted with repository inspection, interpreting the team's proposed
task split, and implementing the first historical EIA downloader task. The requests
covered configurable region/date inputs, pagination, caching with explicit refresh,
offline tests, and setup documentation. Codex also helped explain the changes.

## Verification recorded so far

- Niloy ran the collector against EIA for the original September 2025 PJM sample,
  a two-day subset, and the full 2025 PJM year, and shared the resulting reports.
- Automated checks exercise the script with controlled API responses and temporary
  output directories. Run them with `python -m unittest discover -s tests -v`.
- Some test fixtures relabel regions or shift timestamps from the public sample.
  These are software-test fixtures, not research observations or model results.
- The full-year downloaded files were inspected for counts, duplicates, and missing
  forecasts. No model performance or causal conclusions have been established.
- Codex ran an isolated two-day live download followed by a cache hit with HTTP
  disabled and no API key. The derived output checksums matched, and the saved
  cache contained neither the key nor its request field. An independent agent
  reviewed the downloader and identified a missing-series edge case that was fixed
  with a failing-then-passing regression test.

This disclosure does not claim that the team has completed its final human code,
source, or scientific-method review. The team remains responsible for that review
and for updating this record as subsequent work is performed.

## Shared dataset follow-up

After the team selected PJM, ERCO, CISO, and ISNE, Codex used the collector to obtain
2019–2025 records, checked source and processed values, and generated local coverage
summaries and missing-measurement logs. Codex then assisted with the offline shared
Parquet builder, behavioral tests, data dictionary, and partner handoff guide.
No missing values were filled. Definitions were checked against EIA documentation;
Parquet setup was checked against official pandas and Apache Arrow documentation.
All 18 offline tests passed, and the full Parquet data was reconciled against the
four source CSVs, including null positions and source/output checksums. An
independent agent review found no blocking issues in the shared-data changes.

## Ridge model and exploratory analysis

On November 30, 2026, Claude (Anthropic) wrote the modeling stage at Charles's
request: `scripts/ridge_model.py`, `scripts/explore_development.py`,
`tests/test_ridge_model.py`, and `docs/RIDGE_MODEL_GUIDE.md`. This work was
assigned to Emerson in the proposal. The candidate features and the 24-setting
selection grid were written before any study data was opened, because the source
sites were unreachable from Claude's workspace.

Verification so far: the 59 offline tests pass (51 existing, 8 new). The new tests
use an invented price series, not research data. They check release-date handling,
invariance to post-origin values, the CPI fallback, the Ridge solver, the refusal
of post-2021 data during selection, and a full select, freeze, and forecast run
accepted by the existing evaluator. No result on the real study data is reported
here. The team remains responsible for reviewing the code and the feature choices
before running `select`, and for recording who ran each stage and when.

## Package restructure and notebook

On December 2, 2026, Claude (Anthropic) moved the code from `scripts/` into the importable `capstone/` package at
Charles's request, so every function can be called from a notebook. Public names were made unique across modules
(for example `source_requests` became `monthly_source_requests` and `annual_source_requests`, and each `main`
became a `cli_*` function). The files in `scripts/` now only forward to the package. A new `capstone/display.py`
returns readable tables and plots, `notebooks/capstone_walkthrough.ipynb` calls everything in order, and the
frozen-procedure fingerprint now ignores line endings (it hashed raw bytes before, which a Windows checkout would break).

Verification: all pre-existing tests pass with only their import lines and renamed-function calls changed; the
new `tests/test_capstone_package.py` checks that no public name is defined twice, that the script wrappers contain
no logic, and runs the select, freeze, forecast and score sequence on an invented series. The notebook was
executed end to end on that invented series (no errors). It has not been run on the downloaded study data, and
the network download and annual-audit cells could not be exercised from Claude's workspace. Niloy's modules were
renamed and moved, not rewritten; he should review the diff before it is merged.

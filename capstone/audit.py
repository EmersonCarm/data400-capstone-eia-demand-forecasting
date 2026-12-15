"""Reconcile the monthly study with annual EIA records and export verified data-center context."""

import argparse
import hashlib
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import BadZipFile

import numpy as np
import pandas as pd

from .annual import REFERENCE_METADATA, read_annual_sales, read_data_center_history
from .files import atomic_write
from .forecasting import load_protocol, protocol_hash, runtime_metadata, validate_prices
from .paths import ANNUAL_AUDIT_DIR, ANNUAL_SOURCES_DIR, MONTHLY_DIR
from .sources import annual_source_requests, read_manifest_snapshot


def reconcile_annual(monthly, annual):
    """Compare complete monthly-source totals with the separately reported annual observations."""
    protocol = load_protocol()
    monthly = validate_prices(monthly, protocol)
    annual = annual.copy()
    required = {"year", "utility_id", "state", "service_type", "observation_status",
                "revenue_thousand_usd", "sales_mwh", "customers"}
    if not required.issubset(annual):
        raise ValueError("Missing required annual source columns.")
    expected_years = list(range(2017, 2026))
    if (sorted(annual.year.tolist()) != expected_years
            or not annual.utility_id.eq(protocol["utility_id"]).all()
            or not annual.state.eq(protocol["state"]).all()
            or not annual.service_type.eq("Bundled").all()
            or not annual.observation_status.eq("O").all()):
        raise ValueError("Annual sources must contain one observed bundled VA utility record per study year.")
    for frame in (monthly, annual):
        for field in ("revenue_thousand_usd", "sales_mwh", "customers"):
            if field not in frame:
                raise ValueError(f"Missing source field: {field}.")
            values = pd.to_numeric(frame[field], errors="raise")
            if not (np.isfinite(values) & values.gt(0)).all():
                raise ValueError(f"Expected positive finite source values for {field}.")
            frame[field] = values
    expected_prices = 100 * monthly.revenue_thousand_usd / monthly.sales_mwh
    if not np.allclose(monthly.price_cents_per_kwh, expected_prices, rtol=1e-10, atol=1e-12):
        raise ValueError("Monthly price does not reconcile with its revenue and sales.")
    monthly["year"] = monthly.period.str[:4].astype(int)
    totals = monthly.groupby("year", as_index=False).agg(
        monthly_months=("period", "count"), monthly_revenue_thousand_usd=("revenue_thousand_usd", "sum"),
        monthly_sales_mwh=("sales_mwh", "sum"))
    if not totals.monthly_months.eq(12).all():
        raise ValueError("Expected twelve source months in every annual comparison.")
    reported = annual[["year", "utility_id", "state", "revenue_thousand_usd", "sales_mwh", "customers"]].rename(
        columns={"revenue_thousand_usd": "annual_revenue_thousand_usd", "sales_mwh": "annual_sales_mwh",
                 "customers": "annual_customer_count"})
    result = totals.merge(reported, on="year", validate="one_to_one").sort_values("year").reset_index(drop=True)
    result["revenue_difference_thousand_usd"] = result.monthly_revenue_thousand_usd - result.annual_revenue_thousand_usd
    result["revenue_difference_pct"] = 100 * result.revenue_difference_thousand_usd / result.annual_revenue_thousand_usd
    result["sales_difference_mwh"] = result.monthly_sales_mwh - result.annual_sales_mwh
    result["sales_difference_pct"] = 100 * result.sales_difference_mwh / result.annual_sales_mwh
    result["monthly_weighted_price_cents_per_kwh"] = (100 * result.monthly_revenue_thousand_usd
                                                      / result.monthly_sales_mwh)
    result["annual_price_cents_per_kwh"] = 100 * result.annual_revenue_thousand_usd / result.annual_sales_mwh
    result["price_difference_cents_per_kwh"] = (result.monthly_weighted_price_cents_per_kwh
                                                - result.annual_price_cents_per_kwh)
    return result


def build_annual_audit(monthly_path, source_dir):
    monthly_path, source_dir = Path(monthly_path), Path(source_dir)
    manifest, manifest_sha256 = read_manifest_snapshot(source_dir)
    entries = {entry["id"]: entry for entry in manifest["sources"]}
    specs = {spec["id"]: spec for spec in annual_source_requests()}
    if set(entries) != set(specs) or any(any(entries[key][field] != value for field, value in spec.items())
                                        for key, spec in specs.items()):
        raise ValueError("Annual manifest requests differ from the configured study sources.")
    annual = pd.DataFrame([read_annual_sales(source_dir / entries[f"annual_{year}"]["path"], year)
                           for year in range(2017, 2026)])
    monthly_bytes = monthly_path.read_bytes()
    reconciliation = reconcile_annual(pd.read_csv(BytesIO(monthly_bytes)), annual)
    history = read_data_center_history(source_dir / entries["dominion_data_centers"]["path"])
    report = dict(utility_id=19876, state="VA", compared_years=len(reconciliation),
                  monthly_source_sha256=hashlib.sha256(monthly_bytes).hexdigest(),
                  annual_manifest_sha256=manifest_sha256,
                  reference_metadata_sha256=hashlib.sha256(REFERENCE_METADATA.read_bytes()).hexdigest(),
                  sources=manifest["sources"], protocol_sha256=protocol_hash(load_protocol()),
                  runtime=runtime_metadata(),
                  data_center_rows=len(history), data_center_scope="Dominion Energy Service Territory",
                  data_center_mapping="provider_wide_va_allocation_unverified",
                  data_center_extraction="manual_verified_chart_labels",
                  maximum_absolute_revenue_difference_pct=float(reconciliation.revenue_difference_pct.abs().max()),
                  maximum_absolute_sales_difference_pct=float(reconciliation.sales_difference_pct.abs().max()),
                  revenue_difference_years=reconciliation.loc[
                      reconciliation.revenue_difference_thousand_usd.abs().gt(1e-6), "year"].tolist(),
                  sales_difference_years=reconciliation.loc[
                      reconciliation.sales_difference_mwh.abs().gt(1e-6), "year"].tolist(),
                  interpretation="Source differences are recorded without replacing monthly observations. "
                                 "Their causes remain unverified.")
    return annual, reconciliation, history, report


def publish_annual_audit(annual, reconciliation, history, report, output_dir):
    """Publish an immutable complete generation, then switch a single current receipt."""
    output_dir = Path(output_dir)
    outputs = {"eia_annual_residential.csv": annual.to_csv(index=False).encode(),
               "eia_monthly_annual_reconciliation.csv": reconciliation.to_csv(index=False).encode(),
               "dominion_data_center_history.csv": history.to_csv(index=False).encode()}
    report = dict(report, output_sha256={name: hashlib.sha256(content).hexdigest()
                                         for name, content in outputs.items()})
    report_bytes = (json.dumps(report, indent=2, allow_nan=False) + "\n").encode()
    outputs["audit.json"] = report_bytes
    digest = hashlib.sha256(report_bytes).hexdigest()
    generations = output_dir / "generations"
    generations.mkdir(parents=True, exist_ok=True)
    destination = generations / digest
    with TemporaryDirectory(prefix=".staging-", dir=generations) as directory:
        staging = Path(directory)
        for name, content in outputs.items():
            (staging / name).write_bytes(content)
        try:
            staging.rename(destination)
        except OSError:
            if not destination.is_dir():
                raise
            for name, content in outputs.items():
                if (destination / name).read_bytes() != content:
                    raise ValueError(f"Existing audit generation differs: {destination}") from None
    receipt = dict(schema_version=1, generation=f"generations/{digest}", audit_sha256=digest)
    atomic_write(output_dir / "current.json", (json.dumps(receipt, indent=2) + "\n").encode())
    return destination


def cli_build_annual_audit():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--monthly-data", type=Path, default=MONTHLY_DIR / "study_monthly.csv")
    parser.add_argument("--source-dir", type=Path, default=ANNUAL_SOURCES_DIR)
    parser.add_argument("--output-dir", type=Path, default=ANNUAL_AUDIT_DIR)
    args = parser.parse_args()
    try:
        annual, reconciliation, history, report = build_annual_audit(args.monthly_data, args.source_dir)
        generation = publish_annual_audit(annual, reconciliation, history, report, args.output_dir)
    except (OSError, ValueError, KeyError, BadZipFile) as error:
        parser.error(str(error))
    print(f"Saved {len(reconciliation)} annual comparisons and {len(history)} data-center context rows to {generation}")
    print(f"Current generation receipt: {args.output_dir / 'current.json'}")
    print(f"Maximum absolute revenue difference: {report['maximum_absolute_revenue_difference_pct']:.6f}%")
    print(f"Maximum absolute sales difference: {report['maximum_absolute_sales_difference_pct']:.6f}%")


if __name__ == "__main__":
    cli_build_annual_audit()

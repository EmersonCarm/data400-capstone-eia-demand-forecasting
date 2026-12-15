"""Normalize cached study sources, retaining weather coverage and source provenance."""

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

from .files import atomic_write
from .forecasting import availability_dates, load_protocol, protocol_hash, validate_prices
from .parsers import check_months, normalize_cpi, normalize_gas, normalize_pjm, normalize_weather
from .paths import MONTHLY_DIR, MONTHLY_SOURCES_DIR
from .prices import MONTHLY_FIELDS, read_monthly_year
from .sources import STATIONS, monthly_source_requests, read_manifest_snapshot


def development_table(data):
    """Expose source history and validation outcomes for initial model development."""
    return data.loc[data.period.le(load_protocol()["partitions"]["validation"][1])].copy()


def build_study(directory):
    directory = Path(directory)
    manifest, manifest_sha256 = read_manifest_snapshot(directory)
    entries = {entry["id"]: entry for entry in manifest["sources"]}
    specs = {spec["id"]: spec for spec in monthly_source_requests()}
    if set(entries) != set(specs) or any(any(entries[key][field] != value for field, value in spec.items())
                                        for key, spec in specs.items()):
        raise ValueError("Manifest requests do not match this study's source definitions.")
    price_rows = []
    for year in range(2017, 2026):
        entry = entries[f"electricity_{year}"]
        price_rows.extend([(*row[:-1], entry["filename"])
                           for row in read_monthly_year(directory / entry["path"], year)])
    prices = check_months(pd.DataFrame(price_rows, columns=MONTHLY_FIELDS))
    station_months = pd.concat([
        normalize_weather(json.loads((directory / entries[f"weather_{station}"]["path"]).read_bytes()), station)
        for station in STATIONS], ignore_index=True)
    weather = station_months.groupby("period").agg(
        weather_stations_valid=("meets_coverage", "sum"), weather_tmean_c=("tmean_c", "mean"),
        weather_hdd_c_days=("hdd_c_days", "mean"), weather_cdd_c_days=("cdd_c_days", "mean"))
    weather.loc[weather.weather_stations_valid.ne(3),
                ["weather_tmean_c", "weather_hdd_c_days", "weather_cdd_c_days"]] = np.nan
    cpi = normalize_cpi(json.loads((directory / entries["cpi"]["path"]).read_bytes()))
    gas = normalize_gas((directory / entries["gas"]["path"]).read_text(encoding="utf-8-sig"))
    data = prices.merge(weather, on="period", validate="one_to_one").merge(
        cpi, on="period", validate="one_to_one").merge(gas, on="period", validate="one_to_one")
    base_cpi = cpi.loc[cpi.period.str.startswith("2017-"), "cpi_u"].mean()
    data["real_price_2017_cents_per_kwh"] = data.price_cents_per_kwh * base_cpi / data.cpi_u
    protocol = load_protocol()
    data["electricity_available_date"] = availability_dates(data.period, "electricity", protocol).strftime("%Y-%m-%d")
    data["controls_available_date"] = availability_dates(data.period, "weather", protocol).strftime("%Y-%m-%d")
    pjm = normalize_pjm(directory / entries["pjm"]["path"])
    quality = dict(months=len(data), first_period=data.period.iloc[0], last_period=data.period.iloc[-1],
                   utility_id=19876, state="VA", missing_target_months=int(data.price_cents_per_kwh.isna().sum()),
                   station_months=len(station_months),
                   station_months_below_95_percent=int((~station_months.meets_coverage).sum()),
                   missing_weather_proxy_months=int(data.weather_tmean_c.isna().sum()), pjm_context_years=len(pjm),
                   missing_cpi_months=data.loc[data.cpi_u.isna(), "period"].tolist(),
                   source_manifest_sha256=manifest_sha256,
                   sources=manifest["sources"], release_delays_are_assumptions=True,
                   protocol_sha256=protocol_hash(protocol),
                   backtest_vintage="lagged_final_vintage", cpi_base="2017 annual mean",
                   weather_proxy="Equal weight across all three qualifying station-months; "
                                 "missing when any station fails.")
    return data, station_months, pjm, quality


def build_monthly_tables(input_dir=MONTHLY_SOURCES_DIR, output_dir=MONTHLY_DIR):
    """Build and save the study tables; return them (plus the quality report) as a dict of DataFrames."""
    data, weather, pjm, report = build_study(input_dir)
    development = development_table(data)
    report["development_months"] = len(development)
    outputs = {"study_monthly.csv": data.to_csv(index=False).encode(),
               "study_development.csv": development.to_csv(index=False).encode(),
               "weather_station_monthly.csv": weather.to_csv(index=False).encode(),
               "pjm_large_load_context.csv": pjm.to_csv(index=False).encode()}
    report["output_sha256"] = {name: hashlib.sha256(content).hexdigest() for name, content in outputs.items()}
    for name, content in outputs.items():
        atomic_write(Path(output_dir) / name, content)
    atomic_write(Path(output_dir) / "quality.json", (json.dumps(report, indent=2, allow_nan=False) + "\n").encode())
    return dict(study=data, development=development, station_weather=weather, pjm=pjm, quality=report,
                output_dir=Path(output_dir))


def cli_build_monthly_study():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", type=Path, default=MONTHLY_SOURCES_DIR)
    parser.add_argument("--output-dir", type=Path, default=MONTHLY_DIR)
    args = parser.parse_args()
    try:
        result = build_monthly_tables(args.input_dir, args.output_dir)
    except (OSError, ValueError, KeyError) as error:
        parser.error(str(error))
    print(f"Saved {len(result['study'])} study months, {len(result['station_weather'])} station-months "
          f"and {len(result['pjm'])} PJM context years.")
    print(f"Weather station-months below coverage threshold: {result['quality']['station_months_below_95_percent']}")


def load_study_table(which="full", directory=MONTHLY_DIR):
    """Read a saved study table: ``"full"`` (108 months) or ``"development"`` (2017 to 2021 only)."""
    names = {"full": "study_monthly.csv", "development": "study_development.csv"}
    if which not in names:
        raise ValueError(f"which must be one of {sorted(names)}")
    path = Path(directory) / names[which]
    if not path.exists():
        raise FileNotFoundError(f"{path} not found. Build it first with build_monthly_tables().")
    data = pd.read_csv(path, dtype={"period": "string"})
    protocol = load_protocol()
    if which == "development":
        from .ridge import check_development_data
        return check_development_data(data, protocol)
    return validate_prices(data, protocol)

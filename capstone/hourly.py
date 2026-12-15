"""Hourly grid-demand data (EIA-930): download one balancing authority, then build the shared dataset.

``pull_hourly_demand`` needs EIA_API_KEY (environment or the repository-root .env file) unless a
matching cache exists. ``build_hourly_dataset`` is offline: it stacks the downloaded regional CSVs.
"""

import argparse
from datetime import datetime, timezone
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import tempfile

import pandas as pd
import requests

from .paths import PROCESSED_DIR, ROOT


HOUR_FORMAT = "%Y-%m-%dT%H"
EIA_REGION_DATA_URL = "https://api.eia.gov/v2/electricity/rto/region-data/data/"
DEFAULT_REGIONS = ("PJM", "ERCO", "CISO", "ISNE")
SOURCE_COLUMNS = {"timestamp_utc", "respondent", "demand_mwh", "forecast_mwh"}
OUTPUT_COLUMNS = ["ts_utc", "ba", "demand_mwh", "forecast_mwh", "is_imputed"]


def read_hourly_cache(cache_path, request):
    """Read a complete download for exactly this public request identity."""
    try:
        cached = json.loads(cache_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError):
        raise SystemExit("Could not read the cached download. Run with --refresh to replace it.") from None
    if (
        not isinstance(cached, dict)
        or cached.get("version") != 1
        or cached.get("request") != request
        or type(cached.get("total")) is not int
        or not isinstance(cached.get("records"), list)
        or cached["total"] <= 0
        or len(cached["records"]) != cached["total"]
        or any(not isinstance(row, dict) for row in cached["records"])
    ):
        raise SystemExit("Cached download is incomplete or does not match this request. Run with --refresh.")
    return cached["records"]


def write_hourly_cache(cache_path, request, records):
    """Atomically publish validated records, without the API request envelope."""
    cached = {
        "version": 1,
        "request": request,
        "total": len(records),
        "downloaded_at_utc": datetime.now(timezone.utc).isoformat(),
        "records": records,
    }
    temporary_path = None
    try:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=cache_path.parent, suffix=".tmp", delete=False
        ) as temporary:
            temporary_path = Path(temporary.name)
            json.dump(cached, temporary, allow_nan=False)
            temporary.write("\n")
        temporary_path.replace(cache_path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def validate_hourly_request(ba, start, end):
    """Check a region code and UTC hour range; return them normalized. Raises ValueError with the message to show."""
    ba = str(ba).upper()
    if not ba.isascii() or not ba.isalnum():
        raise ValueError("--ba must contain only letters and digits.")
    try:
        start_utc = datetime.strptime(start, HOUR_FORMAT).replace(tzinfo=timezone.utc)
        end_utc = datetime.strptime(end, HOUR_FORMAT).replace(tzinfo=timezone.utc)
    except ValueError:
        raise ValueError("--start and --end must be valid UTC hours in YYYY-MM-DDTHH format.") from None
    if start_utc > end_utc:
        raise ValueError("--start must be earlier than or equal to --end.")
    return ba, start_utc, end_utc


def pull_hourly_demand(ba="PJM", start="2025-09-01T00", end="2025-09-30T23", refresh=False,
                       root=ROOT, verbose=True):
    """Download (or re-read the cache of) hourly demand and forecasts, then write the raw CSV,
    hourly CSV and quality report under ``root``. Returns a dict with the tables and file paths."""
    from dotenv import load_dotenv

    ba, start_utc, end_utc = validate_hourly_request(ba, start, end)
    start, end = start_utc.strftime(HOUR_FORMAT), end_utc.strftime(HOUR_FORMAT)
    root = Path(root)
    load_dotenv(root / ".env")
    api_key = os.getenv("EIA_API_KEY")

    raw_folder = root / "data" / "raw"
    processed_folder = root / "data" / "processed"
    docs_folder = root / "docs"
    # Keep the committed sample's filenames for the original default request.
    is_original_sample = ba == "PJM" and start == "2025-09-01T00" and end == "2025-09-30T23"
    prefix = "pjm_2025_09" if is_original_sample else f"{ba.lower()}_{start_utc:%Y%m%dT%H}_{end_utc:%Y%m%dT%H}"
    raw_path = raw_folder / f"{prefix}_eia_long.csv"
    processed_path = processed_folder / f"{prefix}_hourly.csv"
    quality_path = docs_folder / ("sample_quality.json" if is_original_sample else f"{prefix}_quality.json")
    cache_path = root / ".cache" / "eia" / f"{prefix}.json"

    url = EIA_REGION_DATA_URL
    cache_request = {"endpoint": url, "frequency": "hourly", "respondent": ba, "types": ["D", "DF"],
                     "start": start, "end": end}
    params = {
        "api_key": api_key,
        "frequency": "hourly",        # UTC hours
        "data[0]": "value",
        "facets[respondent][]": ba,
        "facets[type][]": ["D", "DF"],  # actual demand and forecast
        "start": start,
        "end": end,
        "sort[0][column]": "period",
        "sort[0][direction]": "asc",
        "sort[1][column]": "type",
        "sort[1][direction]": "asc",
        "offset": 0,
        "length": 5000,
    }

    cache_hit = cache_path.exists() and not refresh
    if cache_hit:
        records = read_hourly_cache(cache_path, cache_request)
        if verbose:
            print(f"Using cached download: {cache_path.relative_to(root)} ({len(records)} records).")
    else:
        if not api_key:
            raise SystemExit("Missing EIA_API_KEY. Put EIA_API_KEY=... in a .env file in the repository root.")
        records = []
        total = None
        while total is None or len(records) < total:
            page_params = {**params, "offset": len(records)}
            try:
                response = requests.get(url, params=page_params, timeout=60)
            except requests.RequestException:
                raise SystemExit("Could not reach the EIA API. Check your connection and try again.") from None

            # Do not print request URLs: an EIA API key appears in their query parameters.
            if response.status_code != 200:
                raise SystemExit(f"EIA request returned HTTP {response.status_code}. "
                                 "Check the key, filters, or API availability.")

            try:
                payload = response.json().get("response", {})
            except (ValueError, AttributeError):
                raise SystemExit("EIA returned an invalid JSON response. Retry the request.") from None
            if not isinstance(payload, dict):
                raise SystemExit("EIA returned an invalid data response. Retry the request.")
            page = payload.get("data", [])
            if not isinstance(page, list) or any(not isinstance(row, dict) for row in page):
                raise SystemExit("EIA returned invalid data rows. Retry the request.")
            try:
                page_total = int(payload["total"])
                if page_total < 0:
                    raise ValueError
            except (KeyError, TypeError, ValueError):
                raise SystemExit("EIA response did not include a valid total row count.") from None
            if total is None:
                total = page_total
            elif page_total != total:
                raise SystemExit(f"EIA's total changed from {total} to {page_total} during download. "
                                 "Retry the request.")

            if not page:
                if not records:
                    raise SystemExit("The EIA API returned zero data rows. "
                                     "Check the respondent, dates, and type facets.")
                raise SystemExit(f"EIA stopped returning rows after {len(records)} of {total} records. "
                                 "No files were saved.")
            if len(records) + len(page) > total:
                raise SystemExit("EIA returned more rows than its reported total. Retry the request.")
            records.extend(page)
            if verbose:
                print(f"Downloaded {len(records)} of {total} records.")

    raw = pd.DataFrame(records)
    required = {"period", "respondent", "type", "value"}
    missing_fields = required - set(raw.columns)
    if missing_fields:
        raise SystemExit(f"Missing EIA columns: {sorted(missing_fields)}")
    if not raw["respondent"].eq(ba).all():
        raise SystemExit("EIA records include an unexpected balancing authority. Check the data or use --refresh.")
    if not raw["type"].isin(["D", "DF"]).all():
        raise SystemExit("EIA records include an unexpected measurement type. Check the data or use --refresh.")

    raw["value"] = pd.to_numeric(raw["value"], errors="coerce")
    raw["timestamp_utc"] = pd.to_datetime(raw["period"], format=HOUR_FORMAT, utc=True, errors="coerce")
    if raw["timestamp_utc"].isna().any():
        raise SystemExit("At least one hourly timestamp could not be interpreted. Inspect the EIA date format.")
    if ((raw["timestamp_utc"] < start_utc) | (raw["timestamp_utc"] > end_utc)).any():
        raise SystemExit("EIA records include hours outside the requested range. Check the data or use --refresh.")

    repeated = int(raw.duplicated(subset=["period", "respondent", "type"]).sum())
    if repeated:
        raise SystemExit(f"Found {repeated} duplicate hour/authority/type records. Investigate before pivoting.")

    for folder in (raw_folder, processed_folder, docs_folder):
        folder.mkdir(parents=True, exist_ok=True)

    raw.to_csv(raw_path, index=False)

    wide = raw.pivot(index="timestamp_utc", columns="type", values="value")
    wide = wide.reindex(columns=["D", "DF"])
    wide = wide.rename(columns={"D": "demand_mwh", "DF": "forecast_mwh"})
    expected = pd.date_range(start_utc, end_utc, freq="h")
    wide = wide.reindex(expected).rename_axis("timestamp_utc").reset_index()
    wide.insert(1, "respondent", ba)
    wide = wide[["timestamp_utc", "respondent", "demand_mwh", "forecast_mwh"]]
    wide.to_csv(processed_path, index=False)

    quality = {
        "source": "EIA Open Data v2: electricity/rto/region-data (Form EIA-930)",
        "respondent": ba,
        "start_utc": start,
        "end_utc": end,
        "hourly_rows_expected": len(expected),
        "records_received_long_format": len(raw),
        "actual_demand_rows": int((raw["type"] == "D").sum()),
        "forecast_rows": int((raw["type"] == "DF").sum()),
        "missing_actual_demand_hours": int(wide["demand_mwh"].isna().sum()),
        "missing_forecast_hours": int(wide["forecast_mwh"].isna().sum()),
        "duplicate_hour_type_rows": repeated,
    }
    quality_path.write_text(json.dumps(quality, indent=2) + "\n")
    if not cache_hit:
        write_hourly_cache(cache_path, cache_request, records)
    return dict(hourly=wide, raw=raw, quality=quality, cache_hit=cache_hit, root=root,
                files=dict(raw=raw_path, hourly=processed_path, quality=quality_path))


def cli_pull_hourly_demand(argv=None, root=ROOT):
    parser = argparse.ArgumentParser(
        description="Download hourly electricity demand and forecasts from EIA."
    )
    parser.add_argument("--ba", default="PJM", type=str.upper, help="Balancing authority code")
    parser.add_argument("--start", default="2025-09-01T00", help="Inclusive start UTC hour (YYYY-MM-DDTHH)")
    parser.add_argument("--end", default="2025-09-30T23", help="Inclusive end UTC hour (YYYY-MM-DDTHH)")
    parser.add_argument("--refresh", action="store_true", help="Download again and replace the matching cache")
    args = parser.parse_args(argv)
    try:
        validate_hourly_request(args.ba, args.start, args.end)
    except ValueError as error:
        parser.error(str(error))
    result = pull_hourly_demand(args.ba, args.start, args.end, args.refresh, root=root)
    print("\nEIA sample saved successfully.")
    print(json.dumps(result["quality"], indent=2))
    print("\nProcessed sample preview:")
    print(result["hourly"].head().to_string(index=False))
    print("\nFiles written:")
    for output_path in result["files"].values():
        print(f"  {output_path.relative_to(Path(root))}")


def parse_hour(value):
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H").replace(tzinfo=timezone.utc)
    except ValueError:
        raise argparse.ArgumentTypeError("Use a valid UTC hour in YYYY-MM-DDTHH format.") from None


def build_hourly_dataset(input_dir, regions, start, end):
    """Validate and stack CSV snapshots without filling or dropping measurements."""
    start, end = pd.Timestamp(start), pd.Timestamp(end)
    if pd.isna(start) or pd.isna(end) or start.tzinfo is None or end.tzinfo is None:
        raise ValueError("Start and end must be timezone-aware hours.")
    start, end = start.tz_convert("UTC"), end.tz_convert("UTC")
    if start > end or start != start.floor("h") or end != end.floor("h"):
        raise ValueError("Use an ordered start/end range aligned to complete UTC hours.")
    regions = [region.upper() for region in regions]
    if not regions or len(set(regions)) != len(regions):
        raise ValueError("Provide at least one region and no duplicate region codes.")
    if any(not region.isascii() or not region.isalnum() for region in regions):
        raise ValueError("Region codes must contain only letters and digits.")
    expected = pd.date_range(start, end, freq="h")
    frames, sources = [], []

    for region in regions:
        if (region == "PJM" and start == pd.Timestamp("2025-09-01T00:00:00Z")
                and end == pd.Timestamp("2025-09-30T23:00:00Z")):
            filename = "pjm_2025_09_hourly.csv"
        else:
            filename = f"{region.lower()}_{start:%Y%m%dT%H}_{end:%Y%m%dT%H}_hourly.csv"
        source_bytes = (Path(input_dir) / filename).read_bytes()
        try:
            frame = pd.read_csv(BytesIO(source_bytes), dtype=str, keep_default_na=False)
        except (ValueError, UnicodeError) as error:
            raise ValueError(f"{region}: could not read the regional CSV: {error}") from None
        if set(frame.columns) != SOURCE_COLUMNS:
            raise ValueError(f"{region}: expected exactly these source columns: {sorted(SOURCE_COLUMNS)}")
        if not frame["respondent"].eq(region).all():
            raise ValueError(f"{region}: the source contains a different or missing region code.")
        if not frame["timestamp_utc"].str.contains(r"(?:Z|[+-]\d{2}:?\d{2})$", regex=True).all():
            raise ValueError(f"{region}: source timestamps must include an explicit timezone.")
        try:
            frame["timestamp_utc"] = pd.to_datetime(frame["timestamp_utc"], format="ISO8601", utc=True)
            for column in ("demand_mwh", "forecast_mwh"):
                values = frame[column].mask(frame[column].eq(""), float("nan"))
                frame[column] = pd.to_numeric(values, errors="raise").astype("float64")
                if frame[column].isin([float("inf"), -float("inf")]).any():
                    raise ValueError(f"{column} contains infinite values")
        except (ValueError, TypeError) as error:
            raise ValueError(f"{region}: invalid timestamp or measurement: {error}") from None
        if frame["timestamp_utc"].duplicated().any():
            raise ValueError(f"{region}: duplicate hourly timestamps.")
        frame = frame.sort_values("timestamp_utc").reset_index(drop=True)
        if not pd.DatetimeIndex(frame["timestamp_utc"]).equals(expected):
            raise ValueError(f"{region}: source must contain exactly the requested complete hourly grid.")
        frame = frame.rename(columns={"timestamp_utc": "ts_utc", "respondent": "ba"})
        frame["ba"] = frame["ba"].astype("string")
        frame["is_imputed"] = False
        frames.append(frame[OUTPUT_COLUMNS])
        sources.append({"region": region, "file": filename,
                        "sha256": hashlib.sha256(source_bytes).hexdigest()})

    data = pd.concat(frames, ignore_index=True).sort_values(["ba", "ts_utc"]).reset_index(drop=True)
    missing = pd.concat([
        data.loc[data[column].isna(), ["ts_utc", "ba"]].assign(measurement=column)
        for column in ("demand_mwh", "forecast_mwh")
    ], ignore_index=True).sort_values(["ba", "ts_utc", "measurement"]).reset_index(drop=True)
    quality = {
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "start_utc": start.strftime("%Y-%m-%dT%H"),
        "end_utc": end.strftime("%Y-%m-%dT%H"),
        "rows_total": len(data),
        "hours_per_region": len(expected),
        "missing_demand_hours": int(data["demand_mwh"].isna().sum()),
        "missing_forecast_hours": int(data["forecast_mwh"].isna().sum()),
        "missing_measurement_entries": len(missing),
        "imputed_rows": 0,
        "regions": {
            region: {"rows": len(portion),
                     "missing_demand_hours": int(portion["demand_mwh"].isna().sum()),
                     "missing_forecast_hours": int(portion["forecast_mwh"].isna().sum())}
            for region, portion in data.groupby("ba", sort=True)
        },
        "sources": sources,
        "schema": {column: str(data[column].dtype) for column in OUTPUT_COLUMNS},
    }
    return data, missing, quality


def write_hourly_outputs(data, missing, quality, output_dir):
    """Stage all serializations, then atomically replace individual output files."""
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".shared-dataset-", dir=output_dir) as directory:
        staging = Path(directory)
        data.to_parquet(staging / "demand_hourly.parquet", engine="pyarrow", compression="zstd", index=False)
        missing.to_csv(staging / "demand_hourly_missing_hours.csv", index=False)
        report = dict(quality, output_sha256={
            filename: hashlib.sha256((staging / filename).read_bytes()).hexdigest()
            for filename in ("demand_hourly.parquet", "demand_hourly_missing_hours.csv")
        })
        (staging / "demand_hourly_quality.json").write_text(
            json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8"
        )
        for filename in ("demand_hourly.parquet", "demand_hourly_missing_hours.csv", "demand_hourly_quality.json"):
            (staging / filename).replace(output_dir / filename)


def cli_build_hourly_dataset():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--regions", nargs="+", default=DEFAULT_REGIONS, type=str.upper)
    parser.add_argument("--start", type=parse_hour, default="2019-01-01T00")
    parser.add_argument("--end", type=parse_hour, default="2025-12-31T23")
    parser.add_argument("--input-dir", type=Path, default=PROCESSED_DIR)
    parser.add_argument("--output-dir", type=Path, default=PROCESSED_DIR)
    args = parser.parse_args()
    try:
        data, missing, quality = build_hourly_dataset(args.input_dir, args.regions, args.start, args.end)
        write_hourly_outputs(data, missing, quality, args.output_dir)
    except FileNotFoundError as error:
        parser.error(f"Missing regional input: {error.filename}. Download the same region and date range first.")
    except (ValueError, OSError, ImportError) as error:
        parser.error(str(error))
    print(f"Shared dataset saved: {args.output_dir / 'demand_hourly.parquet'}")
    print(f"Rows: {quality['rows_total']}; regions: {', '.join(sorted(quality['regions']))}")
    print(f"Missing demand hours: {quality['missing_demand_hours']}; "
          f"missing forecast hours: {quality['missing_forecast_hours']}")
    print("No values were imputed. Missing-hour log and quality report saved beside the dataset.")

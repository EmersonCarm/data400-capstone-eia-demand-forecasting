"""Cache the public study sources (monthly and annual) and publish checksum manifests."""

import argparse
from datetime import datetime, timezone
import hashlib
from io import BytesIO
import json
from pathlib import Path
from urllib.parse import urlencode
from zipfile import BadZipFile, ZipFile, is_zipfile

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from .files import atomic_write
from .parsers import normalize_cpi, normalize_gas, normalize_pjm, normalize_weather
from .paths import ANNUAL_SOURCES_DIR, LEGACY_EIA861M_DIR, MONTHLY_SOURCES_DIR
from .annual import REFERENCE_METADATA, read_annual_sales, read_data_center_history
from .prices import read_monthly_year


STATIONS = ("USW00093738", "USW00013740", "USW00013737")


def monthly_source_requests():
    specs = []
    for year in range(2017, 2026):
        stem = "retail_sales" if year <= 2020 else "sales_ult_cust"
        filename = f"{stem}_{year}.xlsx"
        specs.append(dict(id=f"electricity_{year}", method="GET", body=None,
                          url=f"https://www.eia.gov/electricity/data/eia861m/archive/xls/{filename}",
                          filename=filename, kind="xlsx"))
    for station in STATIONS:
        params = dict(dataset="daily-summaries", stations=station, startDate="2017-01-01",
                      endDate="2025-12-31", dataTypes="TMAX,TMIN", units="metric", format="json",
                      includeAttributes="true", includeStationName="true")
        specs.append(dict(id=f"weather_{station}", method="GET", body=None,
                          url="https://www.ncei.noaa.gov/access/services/data/v1?" + urlencode(params),
                          filename=f"{station}.json", kind="json"))
    specs.extend([
        dict(id="cpi", method="POST", url="https://api.bls.gov/publicAPI/v2/timeseries/data/",
             body=dict(seriesid=["CUUR0000SA0"], startyear="2017", endyear="2025"),
             filename="cpi.json", kind="json"),
        dict(id="gas", method="GET", body=None,
             url="https://www.eia.gov/dnav/ng/hist/rngwhhdm.htm", filename="henry_hub.html", kind="html"),
        dict(id="pjm", method="GET", body=None,
             url="https://www.pjm.com/-/media/DotCom/planning/res-adeq/load-forecast/2026-accuracy-report.xlsx",
             filename="2026-accuracy-report.xlsx", kind="xlsx"),
    ])
    return specs


def read_manifest_snapshot(directory):
    """Read only the exact immutable bytes referenced by a completed manifest."""
    directory = Path(directory)
    content = (directory / "manifest.json").read_bytes()
    manifest = json.loads(content)
    if manifest.get("schema_version") != 1:
        raise ValueError("Unsupported source manifest schema.")
    ids = [entry["id"] for entry in manifest["sources"]]
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate source IDs in the manifest.")
    for entry in manifest["sources"]:
        path = (directory / entry["path"]).resolve()
        if not path.is_relative_to(directory.resolve()):
            raise ValueError("Source path escapes the manifest directory.")
        if hashlib.sha256(path.read_bytes()).hexdigest() != entry["sha256"]:
            raise ValueError(f"Source checksum mismatch for {entry['id']}.")
    return manifest, hashlib.sha256(content).hexdigest()


def read_manifest(directory):
    return read_manifest_snapshot(directory)[0]


def validate_monthly_snapshot(spec, path):
    """Use the offline builder's parsers before promoting a new source manifest."""
    try:
        if spec["id"].startswith("electricity_"):
            read_monthly_year(path, int(spec["id"].split("_")[-1]))
        elif spec["id"].startswith("weather_"):
            normalize_weather(json.loads(path.read_bytes()), spec["id"].removeprefix("weather_"))
        elif spec["id"] == "cpi":
            normalize_cpi(json.loads(path.read_bytes()))
        elif spec["id"] == "gas":
            normalize_gas(path.read_text(encoding="utf-8-sig"))
        elif spec["id"] == "pjm":
            normalize_pjm(path)
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError(f"Invalid source contents for {spec['id']}: {error}") from error


def collect_sources(directory, specs, session, *, legacy_dir=None, refresh=False, validator=validate_monthly_snapshot):
    directory = Path(directory)
    if (directory / "manifest.json").exists() and not refresh:
        manifest = read_manifest(directory)
        saved = [{key: entry[key] for key in spec} for entry, spec in zip(manifest["sources"], specs, strict=False)]
        if len(manifest["sources"]) != len(specs) or saved != specs:
            raise ValueError("Cached requests differ from this study. Use --refresh.")
        for entry in manifest["sources"]:
            validator(entry, directory / entry["path"])
        return manifest

    entries = []
    for spec in specs:
        legacy = Path(legacy_dir) / spec["filename"] if legacy_dir else None
        if not refresh and spec["id"].startswith("electricity_") and legacy and legacy.exists():
            content = legacy.read_bytes()
            retrieved = None
            provenance = "imported_local_retrieval_time_unknown"
        else:
            response = session.request(spec["method"], spec["url"], json=spec["body"], timeout=(15, 90))
            response.raise_for_status()
            content = response.content
            retrieved = datetime.now(timezone.utc).isoformat()
            provenance = "downloaded"
        if spec["kind"] in ("xlsx", "zip"):
            if not is_zipfile(BytesIO(content)):
                raise ValueError(f"Invalid archive for {spec['id']}.")
            with ZipFile(BytesIO(content)) as archive:
                if (spec["kind"] == "xlsx" and "xl/workbook.xml" not in archive.namelist()) or archive.testzip():
                    raise ValueError(f"Invalid workbook for {spec['id']}.")
        elif spec["kind"] == "json":
            payload = json.loads(content)
            if spec["id"] == "cpi" and payload.get("status") != "REQUEST_SUCCEEDED":
                raise ValueError(f"BLS request failed: {payload.get('message')}")
        elif spec["kind"] == "pdf":
            if not content.startswith(b"%PDF-"):
                raise ValueError(f"Invalid PDF for {spec['id']}.")
        elif spec["kind"] == "html":
            if b"Henry Hub Natural Gas Spot Price" not in content:
                raise ValueError("Unexpected EIA gas response.")
        else:
            raise ValueError(f"Unsupported source format: {spec['kind']}.")
        digest = hashlib.sha256(content).hexdigest()
        filename = f"{digest}{Path(spec['filename']).suffix}"
        atomic_write(directory / filename, content)
        validator(spec, directory / filename)
        entries.append(dict(spec, path=filename, sha256=digest, retrieved_at_utc=retrieved,
                            provenance=provenance))
        print(f"Cached {spec['id']}", flush=True)

    manifest = dict(schema_version=1, sources=entries)
    atomic_write(directory / "manifest.json", (json.dumps(manifest, indent=2) + "\n").encode())
    return manifest


def collect_monthly_sources(output_dir=MONTHLY_SOURCES_DIR, refresh=False):
    """Download (or verify the cached copy of) the 15 monthly-study sources and return the manifest."""
    with requests.Session() as session:
        retries = Retry(total=3, backoff_factor=1, status_forcelist=(429, 500, 502, 503, 504),
                        allowed_methods=("GET", "POST"))
        session.mount("https://", HTTPAdapter(max_retries=retries))
        return collect_sources(output_dir, monthly_source_requests(), session,
                               legacy_dir=LEGACY_EIA861M_DIR, refresh=refresh)


def cli_pull_monthly_sources():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=MONTHLY_SOURCES_DIR)
    parser.add_argument("--refresh", action="store_true")
    args = parser.parse_args()
    try:
        manifest = collect_monthly_sources(args.output_dir, args.refresh)
    except (OSError, ValueError, BadZipFile, requests.RequestException) as error:
        parser.error(str(error))
    print(f"Verified {len(manifest['sources'])} sources in {args.output_dir / 'manifest.json'}")


def annual_source_requests():
    specs = []
    for year in range(2017, 2026):
        archive = "archive/" if year < 2025 else ""
        specs.append(dict(id=f"annual_{year}", method="GET", body=None, kind="zip",
                          filename=f"f861{year}.zip",
                          url=f"https://www.eia.gov/electricity/data/eia861/{archive}zip/f861{year}.zip"))
    metadata = json.loads(REFERENCE_METADATA.read_text(encoding="utf-8"))
    specs.append(dict(id="dominion_data_centers", method="GET", body=None, kind="pdf",
                      filename="dominion_2026_09_29.pdf", url=metadata["source_url"]))
    return specs


def validate_annual_snapshot(spec, path):
    if spec["id"].startswith("annual_"):
        read_annual_sales(path, int(spec["id"].split("_")[-1]))
    elif spec["id"] == "dominion_data_centers":
        read_data_center_history(path)
    else:
        raise ValueError(f"Unexpected annual source: {spec['id']}.")


def collect_annual_sources(output_dir=ANNUAL_SOURCES_DIR, refresh=False):
    """Download (or verify the cached copy of) the annual EIA-861 archives and the Dominion data-center PDF."""
    with requests.Session() as session:
        retries = Retry(total=3, backoff_factor=1, status_forcelist=(429, 500, 502, 503, 504))
        session.mount("https://", HTTPAdapter(max_retries=retries))
        return collect_sources(output_dir, annual_source_requests(), session,
                               refresh=refresh, validator=validate_annual_snapshot)


def cli_pull_annual_sources():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=ANNUAL_SOURCES_DIR)
    parser.add_argument("--refresh", action="store_true")
    args = parser.parse_args()
    try:
        manifest = collect_annual_sources(args.output_dir, args.refresh)
    except (OSError, ValueError, KeyError, BadZipFile, requests.RequestException) as error:
        parser.error(str(error))
    print(f"Verified {len(manifest['sources'])} annual/context sources in {args.output_dir / 'manifest.json'}")

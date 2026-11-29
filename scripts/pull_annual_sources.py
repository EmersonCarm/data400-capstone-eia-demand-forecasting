"""Cache annual EIA survey sources and the verified Dominion data-center presentation."""

import argparse
import json
from pathlib import Path
from zipfile import BadZipFile

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from annual_context import REFERENCE_METADATA, read_annual_sales, read_data_center_history
from pull_monthly_sources import ROOT, collect_sources


DEFAULT_DIRECTORY = ROOT / "data" / "raw" / "annual_context"


def source_requests():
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


def validate_snapshot(spec, path):
    if spec["id"].startswith("annual_"):
        read_annual_sales(path, int(spec["id"].split("_")[-1]))
    elif spec["id"] == "dominion_data_centers":
        read_data_center_history(path)
    else:
        raise ValueError(f"Unexpected annual source: {spec['id']}.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_DIRECTORY)
    parser.add_argument("--refresh", action="store_true")
    args = parser.parse_args()
    try:
        with requests.Session() as session:
            retries = Retry(total=3, backoff_factor=1, status_forcelist=(429, 500, 502, 503, 504))
            session.mount("https://", HTTPAdapter(max_retries=retries))
            manifest = collect_sources(args.output_dir, source_requests(), session,
                                       refresh=args.refresh, validator=validate_snapshot)
    except (OSError, ValueError, KeyError, BadZipFile, requests.RequestException) as error:
        parser.error(str(error))
    print(f"Verified {len(manifest['sources'])} annual/context sources in {args.output_dir / 'manifest.json'}")


if __name__ == "__main__":
    main()

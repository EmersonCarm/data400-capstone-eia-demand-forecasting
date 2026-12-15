"""Read annual utility records and the verified Dominion chart transcription."""

import hashlib
from io import BytesIO
import json
from math import isfinite
from pathlib import Path, PurePosixPath
from zipfile import ZipFile

from openpyxl import load_workbook
import numpy as np
import pandas as pd

from .paths import ROOT
from .prices import STATE, UTILITY_ID


REFERENCE_METADATA = ROOT / "data" / "reference" / "dominion_data_center_history_2026_09_29.json"


def read_annual_sales(path, year):
    filename = f"Sales_Ult_Cust_{year}.xlsx"
    with ZipFile(path) as archive:
        matches = [name for name in archive.namelist() if PurePosixPath(name).name == filename]
        if len(matches) != 1:
            raise ValueError(f"Expected one {filename} in the annual archive.")
        workbook = load_workbook(BytesIO(archive.read(matches[0])), read_only=True, data_only=True)
    try:
        rows = workbook["States"].iter_rows(max_col=13, values_only=True)
        sector, measure, units = (next(rows, ()) for _ in range(3))
        offset = 10 if units[9:10] == ("Short Form",) else 9
        if (sector[offset:offset + 1] != ("RESIDENTIAL",)
                or measure[offset:offset + 3] != ("Revenues", "Sales", "Customers")
                or units[:5] != ("Data Year", "Utility Number", "Utility Name", "Part", "Service Type")
                or units[6:9] != ("State", "Ownership", "BA Code")
                or units[offset:offset + 3] != ("Thousand Dollars", "Megawatthours", "Count")):
            raise ValueError(f"{filename}: unexpected residential headers or units.")
        matches = [row for row in rows if (row[1], row[6], row[4]) == (UTILITY_ID, STATE, "Bundled")]
    finally:
        workbook.close()
    if len(matches) != 1:
        raise ValueError(f"{filename}: expected one bundled utility-19876 VA record.")
    row = matches[0]
    if row[0] != year or row[3] != "A" or row[5] != "O":
        raise ValueError(f"{filename}: expected the observed bundled-service record for {year}.")
    revenue, sales, customers = row[offset:offset + 3]
    for value in (revenue, sales, customers):
        if type(value) not in (int, float) or not isfinite(value) or value <= 0:
            raise ValueError(f"{filename}: residential measurements must be positive numeric values.")
    if customers != int(customers):
        raise ValueError(f"{filename}: customer count must be a whole number.")
    return dict(year=year, utility_id=UTILITY_ID, state=STATE, utility_name=row[2], ownership=row[7],
                service_type=row[4], observation_status=row[5], balancing_authority=row[8],
                revenue_thousand_usd=revenue, sales_mwh=sales, customers=int(customers),
                price_cents_per_kwh=100 * revenue / sales, source_file=filename)


def read_data_center_history(source_path, *, metadata=None):
    metadata = dict(metadata or json.loads(REFERENCE_METADATA.read_text(encoding="utf-8")))
    if hashlib.sha256(Path(source_path).read_bytes()).hexdigest() != metadata["source_sha256"]:
        raise ValueError("Dominion source checksum changed. Review the chart transcription against the new edition.")
    reference = REFERENCE_METADATA.parent / metadata["transcription_file"]
    content = reference.read_bytes()
    if hashlib.sha256(content).hexdigest() != metadata["transcription_sha256"]:
        raise ValueError("Dominion transcription checksum does not match its metadata.")
    frame = pd.read_csv(BytesIO(content))
    if frame.columns.tolist() != ["year", "measure", "value_mw"]:
        raise ValueError("Unexpected data-center transcription columns.")
    expected = {(year, "billing_demand") for year in range(2013, 2026)}
    expected.update((year, "coincident_demand") for year in range(2020, 2026))
    if (frame.duplicated(["year", "measure"]).any()
            or set(zip(frame.year, frame.measure, strict=False)) != expected):
        raise ValueError("Expected the exact published historical calendar for each data-center measure.")
    if not (np.isfinite(frame.value_mw) & frame.value_mw.gt(0)).all():
        raise ValueError("Data-center measurements must be positive finite MW values.")
    if metadata["forecast_feature_eligible"] is not False:
        raise ValueError("This reference is retrospective context with an unverified VA allocation.")
    for field in ("provider", "scope", "geographic_mapping", "extraction_method", "observed_status",
                  "publication_date", "source_url", "source_page", "source_sha256", "forecast_feature_eligible"):
        frame[field] = metadata[field]
    return frame.sort_values(["measure", "year"]).reset_index(drop=True)

from io import BytesIO
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

from openpyxl import Workbook
import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from capstone import annual
from capstone import sources as collector
from capstone import sources as source_cache
from capstone.sources import collect_sources


class AnnualContextTests(unittest.TestCase):
    def archive(self, directory, *, duplicate=False, unit="Thousand Dollars", service="Bundled", short_form=False):
        book = Workbook()
        sheet = book.active
        sheet.title = "States"
        sheet.append(["Utility Characteristics"] + [None] * 8 + ["RESIDENTIAL"])
        sheet.append([None] * 9 + ["Revenues", "Sales", "Customers"])
        sheet.append(["Data Year", "Utility Number", "Utility Name", "Part", "Service Type",
                      "Data Type\nO = Observed\nI = Imputed", "State", "Ownership", "BA Code",
                      unit, "Megawatthours", "Count"])
        row = [2023, 19876, "Virginia Electric & Power Co", "A", service, "O", "VA",
               "Investor Owned", "PJM", 1200, 10000, 1000]
        sheet.append(row)
        sheet.append([2023, 19876, "Virginia Electric & Power Co", "A", "Bundled", "O", "NC",
                      "Investor Owned", "PJM", 100, 1000, 100])
        sheet.append([2023, 19876, "Virginia Electric & Power Co", "C", "Delivery", "O", "VA",
                      "Investor Owned", "PJM", 0, 0, 0])
        if duplicate:
            sheet.append(row)
        if short_form:
            sheet.insert_cols(10)
            sheet.cell(3, 10, "Short Form")
            for row_index in range(4, sheet.max_row + 1):
                sheet.cell(row_index, 10, "N")
        stream = BytesIO()
        book.save(stream)
        path = directory / "annual.zip"
        with ZipFile(path, "w") as archive:
            archive.writestr("Sales_Ult_Cust_2023.xlsx", stream.getvalue())
        return path

    def test_annual_parser_selects_the_bundled_virginia_observation(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = self.archive(Path(temporary))
            row = annual.read_annual_sales(path, 2023)
            self.assertEqual(row["utility_id"], 19876)
            self.assertEqual(row["state"], "VA")
            self.assertEqual(row["sales_mwh"], 10000)
            self.assertEqual(row["price_cents_per_kwh"], 12)
            self.assertEqual(row["service_type"], "Bundled")

    def test_wrong_units_duplicate_population_and_absent_bundled_service_fail(self):
        for options in [dict(unit="Dollars"), dict(duplicate=True), dict(service="Delivery")]:
            with self.subTest(options=options), tempfile.TemporaryDirectory() as temporary:
                path = self.archive(Path(temporary), **options)
                with self.assertRaises(ValueError):
                    annual.read_annual_sales(path, 2023)

    def test_annual_parser_supports_the_published_short_form_header(self):
        with tempfile.TemporaryDirectory() as temporary:
            row = annual.read_annual_sales(self.archive(Path(temporary), short_form=True), 2023)
            self.assertEqual(row["revenue_thousand_usd"], 1200)
            self.assertEqual(row["sales_mwh"], 10000)
            self.assertEqual(row["customers"], 1000)

    def test_reference_preserves_observed_years_and_measurement_definitions(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "source.pdf"
            path.write_bytes(b"%PDF-1.7\nfixture")
            metadata = json.loads(annual.REFERENCE_METADATA.read_text())
            metadata["source_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
            result = annual.read_data_center_history(path, metadata=metadata)
            self.assertEqual(len(result), 19)
            last = result.loc[result.year.eq(2025)].set_index("measure")
            self.assertEqual(last.loc["billing_demand", "value_mw"], 4237)
            self.assertEqual(last.loc["coincident_demand", "value_mw"], 3999)
            self.assertFalse(result.forecast_feature_eligible.any())
            self.assertEqual(set(result.geographic_mapping), {"provider_wide_va_allocation_unverified"})
            path.write_bytes(b"%PDF-1.7\nchanged source")
            with self.assertRaisesRegex(ValueError, "checksum"):
                annual.read_data_center_history(path, metadata=metadata)

    def test_invalid_zip_refresh_keeps_prior_manifest_readable(self):
        spec = next(item for item in collector.annual_source_requests() if item["id"] == "annual_2023")
        session = Mock()
        response = requests.Response()
        response.status_code = 200
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            response._content = self.archive(directory).read_bytes()
            session.request.return_value = response
            first = collect_sources(directory, [spec], session, validator=collector.validate_annual_snapshot)
            response._content = b"<html>maintenance</html>"
            with self.assertRaises(ValueError):
                collect_sources(directory, [spec], session, refresh=True, validator=collector.validate_annual_snapshot)
            session.request.side_effect = AssertionError("Cache replay must be offline")
            replay = collect_sources(directory, [spec], session, validator=collector.validate_annual_snapshot)
            self.assertEqual(replay, first)

    def test_cached_collection_rechecks_the_current_chart_transcription(self):
        spec = next(item for item in collector.annual_source_requests() if item["id"] == "dominion_data_centers")
        response = requests.Response()
        response.status_code = 200
        response._content = b"%PDF-1.7\nfixture"
        session = Mock()
        session.request.return_value = response
        original = annual.REFERENCE_METADATA
        metadata = json.loads(original.read_text())
        metadata["source_sha256"] = hashlib.sha256(response.content).hexdigest()
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            transcription = metadata["transcription_file"]
            (directory / transcription).write_bytes((original.parent / transcription).read_bytes())
            metadata_path = directory / "reference.json"
            metadata_path.write_text(json.dumps(metadata))
            with patch.object(annual, "REFERENCE_METADATA", metadata_path):
                collect_sources(directory, [spec], session, validator=collector.validate_annual_snapshot)
                metadata["transcription_sha256"] = "0" * 64
                metadata_path.write_text(json.dumps(metadata))
                session.request.side_effect = AssertionError("Cache replay must remain offline")
                with self.assertRaisesRegex(ValueError, "transcription checksum"):
                    collect_sources(directory, [spec], session, validator=collector.validate_annual_snapshot)

    def test_manifest_data_and_hash_come_from_the_same_snapshot(self):
        first = b'{"schema_version":1,"sources":[],"edition":"first"}'
        second = b'{"schema_version":1,"sources":[],"edition":"second"}'
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            manifest_path = directory / "manifest.json"
            manifest_path.write_bytes(first)
            original_read = Path.read_bytes
            reads = []

            def read_bytes(path):
                if path == manifest_path:
                    reads.append(path)
                    return first if len(reads) == 1 else second
                return original_read(path)

            with patch.object(Path, "read_bytes", read_bytes):
                manifest, checksum = source_cache.read_manifest_snapshot(directory)
            self.assertEqual(manifest["edition"], "first")
            self.assertEqual(checksum, hashlib.sha256(first).hexdigest())


if __name__ == "__main__":
    unittest.main()

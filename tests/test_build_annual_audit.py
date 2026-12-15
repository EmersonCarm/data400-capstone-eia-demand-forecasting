from pathlib import Path
import hashlib
import json
import sys
import tempfile
import unittest
from unittest.mock import patch

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from capstone import audit


class AnnualAuditTests(unittest.TestCase):
    def setUp(self):
        self.monthly = pd.DataFrame([
            dict(period=f"{year}-{month:02d}", utility_id=19876, state="VA", customers=1000,
                 revenue_thousand_usd=100, sales_mwh=1000 if month == 1 else 2000,
                 price_cents_per_kwh=10 if month == 1 else 5)
            for year in range(2017, 2026) for month in range(1, 13)])
        self.annual = pd.DataFrame([
            dict(year=year, utility_id=19876, state="VA", service_type="Bundled", observation_status="O",
                 revenue_thousand_usd=1201, sales_mwh=23000, customers=1100)
            for year in range(2017, 2026)])

    def test_weighted_prices_and_signed_differences_preserve_both_sources(self):
        original = self.monthly.copy(deep=True)
        result = audit.reconcile_annual(self.monthly, self.annual)
        row = result.iloc[0]
        self.assertEqual(len(result), 9)
        self.assertEqual(row.monthly_months, 12)
        self.assertEqual(row.monthly_revenue_thousand_usd, 1200)
        self.assertEqual(row.annual_revenue_thousand_usd, 1201)
        self.assertEqual(row.revenue_difference_thousand_usd, -1)
        self.assertAlmostEqual(row.revenue_difference_pct, -0.0832639467110741)
        self.assertAlmostEqual(row.monthly_weighted_price_cents_per_kwh, 5.217391304347826)
        self.assertEqual(row.sales_difference_mwh, 0)
        self.assertEqual(row.annual_customer_count, 1100)
        pd.testing.assert_frame_equal(self.monthly, original)

    def test_incomplete_duplicate_and_mixed_monthly_calendars_are_rejected(self):
        duplicate = self.monthly.copy()
        duplicate.loc[0, "period"] = duplicate.loc[1, "period"]
        mixed = self.monthly.copy()
        mixed.loc[0, "state"] = "NC"
        for invalid in [self.monthly.iloc[:-1], duplicate, mixed]:
            with self.subTest(rows=len(invalid)), self.assertRaises(ValueError):
                audit.reconcile_annual(invalid, self.annual)

    def test_monthly_price_must_reconcile_with_its_revenue_and_sales(self):
        self.monthly.loc[0, "price_cents_per_kwh"] = 999
        with self.assertRaisesRegex(ValueError, "price"):
            audit.reconcile_annual(self.monthly, self.annual)

    def test_annual_population_and_unique_year_coverage_are_checked(self):
        mixed = self.annual.copy()
        mixed.loc[0, "service_type"] = "Delivery"
        for invalid in [self.annual.iloc[:-1], pd.concat([self.annual, self.annual.iloc[:1]]), mixed]:
            with self.subTest(rows=len(invalid)), self.assertRaises(ValueError):
                audit.reconcile_annual(self.monthly, invalid)

    def test_failed_publication_preserves_the_previous_complete_generation(self):
        annual = self.annual.copy()
        reconciliation = audit.reconcile_annual(self.monthly, annual)
        history = pd.DataFrame({"year": [2025], "value_mw": [4237]})
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            generation = audit.publish_annual_audit(annual, reconciliation, history, {}, directory)
            previous_receipt = (directory / "current.json").read_bytes()
            previous_csv = (generation / "eia_monthly_annual_reconciliation.csv").read_bytes()
            changed = reconciliation.copy()
            changed.loc[0, "monthly_revenue_thousand_usd"] += 1
            original_write = Path.write_bytes

            def write_bytes(path, content):
                if path.name == "dominion_data_center_history.csv":
                    raise OSError("injected interrupted output write")
                return original_write(path, content)

            with patch.object(Path, "write_bytes", write_bytes), self.assertRaises(OSError):
                audit.publish_annual_audit(annual, changed, history, {}, directory)
            self.assertEqual((directory / "current.json").read_bytes(), previous_receipt)
            self.assertEqual((generation / "eia_monthly_annual_reconciliation.csv").read_bytes(), previous_csv)
            report = json.loads((generation / "audit.json").read_text())
            self.assertEqual(report["output_sha256"]["eia_monthly_annual_reconciliation.csv"],
                             hashlib.sha256(previous_csv).hexdigest())


if __name__ == "__main__":
    unittest.main()

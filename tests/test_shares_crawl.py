from datetime import date
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import pandas as pd

from src.shares_crawl import crawl_candidates, extract_candidates, load_filing_dates, quarter_end


class ShareCrawlTests(unittest.TestCase):
    def test_quarter_labels(self):
        self.assertEqual(quarter_end("2020Q1"), date(2020, 3, 31))
        self.assertEqual(quarter_end("Q4/2025"), date(2025, 12, 31))
        self.assertIsNone(quarter_end("2025"))
        self.assertIsNone(quarter_end("unknown"))

    def test_estimates_are_staged_without_publication_dates(self):
        frame = pd.DataFrame([
            ["2020Q1", "BS_CHARTER_CAPITAL", "VND", 1_000_000],
            ["2020Q2", "BS_CHARTER_CAPITAL", "unknown", 100],
            ["2026Q1", "BS_CHARTER_CAPITAL", "VND", 2_000_000],
            ["2020Q1", "BS_OTHER", "VND", 100],
        ], columns=["report_period", "item_id", "item_unit", "item_value"])
        rows, unparsed = extract_candidates(frame, "AAA", "test", date(2019, 1, 1), date(2026, 1, 7), 10000)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["estimated_issued_shares"], 100)
        self.assertEqual(rows[0]["available_date"], "")
        self.assertIsNone(rows[1]["estimated_issued_shares"])
        self.assertEqual(unparsed, 0)

    def test_fetch_failure_is_reported_without_exception_text(self):
        class FakeClient:
            def equity(self, symbol):
                raise RuntimeError("secret-token")

        frame, results = crawl_candidates(["AAA"], FakeClient(), "test", date(2019, 1, 1),
                                          date(2026, 1, 7), 10000, lambda: None)
        self.assertTrue(frame.empty)
        self.assertEqual(results["AAA"]["error_type"], "RuntimeError")
        self.assertNotIn("secret-token", str(results))

    def test_filing_date_and_explicit_lag_are_distinguished(self):
        frame = pd.DataFrame([
            ["2020Q1", "BS_CHARTER_CAPITAL", "VND", 1_000_000, "2020-04-22"],
            ["2020Q2", "BS_CHARTER_CAPITAL", "VND", 2_000_000, None],
        ], columns=["report_period", "item_id", "item_unit", "item_value", "filing_date"])
        args = (frame, "AAA", "test", date(2019, 1, 1), date(2021, 1, 1), 10000)
        rows, _ = extract_candidates(*args)
        self.assertEqual(rows[0]["available_date"], "2020-04-22")
        self.assertEqual(rows[0]["availability_basis"], "filing_date")
        self.assertEqual(rows[1]["availability_basis"], "missing")
        rows, _ = extract_candidates(*args, assumed_lag_days=60)
        self.assertEqual(rows[1]["available_date"], "2020-08-29")
        self.assertEqual(rows[1]["filing_date"], "")
        self.assertEqual(rows[1]["availability_basis"], "estimated_lag")

    def test_reviewed_dates_and_invalid_dates(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "filings.csv"
            path.write_text("symbol,report_period_end,filing_date,source\nAAA,2020-03-31,2020-04-25,filing-1\n", encoding="utf-8")
            dates = load_filing_dates(path)
        frame = pd.DataFrame([["2020Q1", "BS_CHARTER_CAPITAL", "VND", 10000]],
                             columns=["report_period", "item_id", "item_unit", "item_value"])
        args = (frame, "AAA", "test", date(2019, 1, 1), date(2021, 1, 1), 10000)
        rows, _ = extract_candidates(*args, filing_dates=dates)
        self.assertEqual(rows[0]["filing_date_source"], "filing-1")
        frame["filing_date"] = "2020-03-01"
        with self.assertRaisesRegex(ValueError, "precedes"):
            extract_candidates(*args)
        frame["filing_date"] = "2020-04-22"
        with self.assertRaisesRegex(ValueError, "disagree"):
            extract_candidates(*args, filing_dates=dates)

    def test_exact_charter_label_and_diagnostics(self):
        frame = pd.DataFrame([
            ["2020-Q1", "BS_OTHER", "Vốn điều lệ", "VND", 10000],
            ["2020-Q1", "BS_EQUITY", "Vốn chủ sở hữu", "VND", 20000],
        ], columns=["report_period", "item_id", "item_name", "item_unit", "item_value"])
        rows, _ = extract_candidates(frame, "AAA", "test", date(2019, 1, 1), date(2021, 1, 1), 10000)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["capital_item_id"], "BS_OTHER")

        class FakeClient:
            def equity(self, symbol):
                return self

            def balance_sheet(self, **kwargs):
                return frame.iloc[[1]]

        _, results = crawl_candidates(["AAA"], FakeClient(), "test", date(2019, 1, 1),
                                       date(2021, 1, 1), 10000, lambda: None)
        self.assertEqual(results["AAA"]["diagnostics"]["capital_labels"][0]["item_id"], "BS_EQUITY")

    def test_combined_bank_capital_is_not_charter_capital(self):
        frame = pd.DataFrame([["2020-Q1", "BS_CHARTER_CAPITAL_AND_FUNDS", "Vốn của tổ chức tín dụng", "VND", 10000]],
                             columns=["report_period", "item_id", "item_name", "item_unit", "item_value"])

        class FakeClient:
            def equity(self, symbol):
                return self

            def balance_sheet(self, **kwargs):
                return frame

        rows, results = crawl_candidates(["ACB"], FakeClient(), "test", date(2019, 1, 1),
                                         date(2021, 1, 1), 10000, lambda: None)
        self.assertTrue(rows.empty)
        self.assertEqual(results["ACB"]["status"], "charter_capital_not_separately_reported")


if __name__ == "__main__":
    unittest.main()

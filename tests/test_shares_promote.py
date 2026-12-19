import unittest

import pandas as pd

from src.shares_history import share_records_as_of
from src.shares_promote import promote_ratio_candidates


class PromoteSharesTests(unittest.TestCase):
    def test_lag_and_filing_dates_are_applied_before_rebalance(self):
        candidates = pd.DataFrame([
            ["AAA", "2020-03-31", 100, "needs_filing_review", "ratio", None],
            ["AAA", "2020-06-30", 120, "needs_filing_review", "ratio", "2020-08-10"],
            ["BBB", "2020-03-31", 0, "invalid_ratio_value", "ratio", None],
            ["CCC", "2020-03-31", 200, "needs_filing_review", "ratio", None],
        ], columns=["symbol", "report_period_end", "estimated_outstanding_shares", "status", "source", "filing_date"])
        history = promote_ratio_candidates(candidates, {"AAA", "BBB"}, 60)
        self.assertEqual(len(history), 2)
        self.assertIn("estimated_lag_60d", history.iloc[0].source)
        self.assertIn("availability=filing_date", history.iloc[1].source)
        self.assertTrue(share_records_as_of(history, "2020-05-30").empty)
        self.assertEqual(share_records_as_of(history, "2020-08-11").loc["AAA", "outstanding_shares"], 120)

    def test_rejects_publication_before_period_end(self):
        candidates = pd.DataFrame([{"symbol": "AAA", "report_period_end": "2020-03-31",
                                    "estimated_outstanding_shares": 100, "status": "needs_filing_review",
                                    "source": "ratio", "filing_date": "2020-03-01"}])
        with self.assertRaisesRegex(ValueError, "precedes"):
            promote_ratio_candidates(candidates, {"AAA"}, 60)


if __name__ == "__main__":
    unittest.main()

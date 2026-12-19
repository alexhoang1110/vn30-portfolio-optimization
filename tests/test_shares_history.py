from __future__ import annotations

import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

from src.backtest_engine import audit_universe, compute_weights_at_date, run_backtest
from src.shares_history import build_share_panel, derive_share_history, share_records_as_of, validate_share_history


def sample_history() -> pd.DataFrame:
    return validate_share_history(pd.DataFrame([
        ["AAA", "2020-01-01", "2020-01-03", 100, "filing A"],
        ["AAA", "2020-12-01", "2021-01-02", 200, "filing B"],
        ["AAA", "2020-12-01", "2021-03-01", 220, "revision B"],
        ["AAA", "2022-01-01", "2021-06-01", 300, "future issue"],
        ["BBB", "2020-01-01", "2020-01-02", 100, "filing C"],
    ], columns=["symbol", "effective_date", "available_date", "outstanding_shares", "source"]))


class ShareHistoryTests(unittest.TestCase):
    def test_derives_counts_without_using_late_events_early(self) -> None:
        events = pd.DataFrame([
            ["AAA", "2020-01-01", "2020-01-03", "SET", "100", "base"],
            ["AAA", "2021-01-01", "2021-03-01", "MULTIPLY", "1.5", "split"],
            ["AAA", "2021-02-01", "2021-02-02", "ADD", "20", "issuance"],
        ], columns=["symbol", "effective_date", "available_date", "action", "value", "source"])
        history = derive_share_history(events)
        self.assertEqual(history["outstanding_shares"].tolist(), [100, 150, 170])
        self.assertEqual(share_records_as_of(history, "2021-02-15").loc["AAA", "outstanding_shares"], 100)
        self.assertEqual(share_records_as_of(history, "2021-03-02").loc["AAA", "outstanding_shares"], 170)
        self.assertIn("split", history.iloc[-1]["source"])
        with self.assertRaisesRegex(ValueError, "same symbol and effective date"):
            derive_share_history(pd.concat([events, events.iloc[[0]]]))

    def test_uses_only_effective_and_published_records_before_rebalance(self) -> None:
        history = sample_history()
        self.assertEqual(share_records_as_of(history, "2021-01-02").loc["AAA", "outstanding_shares"], 100)
        self.assertEqual(share_records_as_of(history, "2021-01-03").loc["AAA", "outstanding_shares"], 200)
        self.assertEqual(share_records_as_of(history, "2021-03-02").loc["AAA", "outstanding_shares"], 220)
        self.assertEqual(share_records_as_of(history, "2021-07-01").loc["AAA", "outstanding_shares"], 220)
        self.assertTrue(share_records_as_of(history, "2020-01-01").empty)

    def test_rejects_invalid_and_duplicate_records(self) -> None:
        history = sample_history()
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            validate_share_history(pd.concat([history, history.iloc[[0]]]))
        history.loc[0, "outstanding_shares"] = -1
        with self.assertRaisesRegex(ValueError, "positive whole"):
            validate_share_history(history)

    def test_panel_and_audit_expose_missing_history(self) -> None:
        history = sample_history()
        date = pd.Timestamp("2021-01-01")
        panel = build_share_panel(history, pd.DatetimeIndex([date]), {date: ["AAA", "CCC"]}).set_index("symbol")
        self.assertEqual(panel.loc["AAA", "outstanding_shares"], 100)
        self.assertEqual(panel.loc["CCC", "coverage_status"], "missing")
        prices = pd.DataFrame({"AAA": [10.0] * 130, "CCC": [20.0] * 130},
                              index=pd.bdate_range(end="2020-12-31", periods=130))
        audit = audit_universe(date, prices, {date: ["AAA", "CCC"]}, history).set_index("symbol")
        self.assertEqual(audit.loc["CCC", "eligibility"], "missing_shares")

    def test_market_cap_uses_rebalance_specific_shares(self) -> None:
        dates = pd.bdate_range(end="2020-12-31", periods=160)
        rng = np.random.default_rng(42)
        prices = pd.DataFrame(10 * np.exp(rng.normal(0, 0.01, (160, 2)).cumsum(axis=0)),
                              index=dates, columns=["AAA", "BBB"])
        date = pd.Timestamp("2021-01-01")
        index = prices["AAA"]
        equal = pd.Series({"AAA": 0.5, "BBB": 0.5})
        with patch("src.backtest_engine._max_sharpe_or_min_volatility", return_value=equal), \
             patch("src.backtest_engine.black_litterman.market_implied_risk_aversion", return_value=2.5):
            weights = compute_weights_at_date(date, prices, {date: ["AAA", "BBB"]}, sample_history(), index, min_eligible=2)
        expected = prices.iloc[-1] / prices.iloc[-1].sum()
        pd.testing.assert_series_equal(weights["market_cap"].sort_index(), expected.sort_index(), check_names=False)

    def test_backtest_stops_when_history_is_unavailable(self) -> None:
        dates = pd.to_datetime(["2019-01-01", "2019-04-01"])
        prices = pd.DataFrame({"AAA": [10.0, 11.0]}, index=dates)
        with self.assertRaisesRegex(ValueError, "Insufficient point-in-time inputs"):
            run_backtest(dates, prices, {dates[0]: ["AAA"]}, sample_history(), prices["AAA"])


if __name__ == "__main__":
    unittest.main()

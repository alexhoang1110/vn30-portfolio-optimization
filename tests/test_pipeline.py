from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from types import ModuleType
from unittest.mock import patch

import pandas as pd

from src.allocation_baseline import compute_equal_weights
from src.backtest_engine import (
    audit_universe,
    compute_momentum_views,
    compute_transaction_cost,
    get_estimation_data,
    quarterly_rebalance_schedule,
    run_backtest,
)
from src.data_pipeline import (
    build_point_in_time_membership,
    clean_price_history,
    normalise_trading_dates,
    process_raw_data,
)
from src.data_loader import download_vnstock_data, research_end_date, validate_research_window
from src.metrics import (
    bootstrap_sharpe_ci,
    compute_drawdown_series,
    compute_extended_metrics,
    compute_full_metrics,
    compute_hhi,
    compute_turnover_series,
)


class DataPipelineTests(unittest.TestCase):
    def test_research_window_respects_saved_coverage(self) -> None:
        dates = pd.to_datetime(["2020-01-01", "2020-02-01"])
        data = {"prices_pivot": pd.DataFrame(index=dates), "vn30_index": pd.Series(index=dates, dtype=float),
                "pit_membership": {dates[0]: ["A"]},
                "coverage": {"price_start": "2020-01-01", "price_end": "2020-02-01",
                             "index_end": "2020-02-01", "membership_reviewed_through": "2020-01-15"}}
        validate_research_window(data, "2020-01-01", "2020-01-15")
        with self.assertRaisesRegex(ValueError, "outside saved, reviewed coverage"):
            validate_research_window(data, "2020-01-01", "2020-02-01")

    def test_study_cutoff_applies_even_with_later_data(self) -> None:
        dates = pd.to_datetime(["2020-01-01", "2026-09-01"])
        data = {"prices_pivot": pd.DataFrame(index=dates), "vn30_index": pd.Series(index=dates, dtype=float),
                "pit_membership": {dates[0]: ["A"]},
                "coverage": {"price_start": "2020-01-01", "price_end": "2026-09-01",
                             "index_end": "2026-09-01", "membership_reviewed_through": "2026-09-01"}}
        self.assertEqual(research_end_date(data), pd.Timestamp("2026-07-01"))
        with self.assertRaisesRegex(ValueError, "outside saved, reviewed coverage"):
            validate_research_window(data, "2020-01-01", "2026-08-03")

    def test_daily_dates_support_mixed_local_and_offset_timestamps(self) -> None:
        values = pd.Series([
            "2022-06-10 07:00:00+07:00",
            "2022-06-10 23:30:00",
            "2022-06-10 18:30:00+00:00",
            "2022-06-12",
        ])
        self.assertEqual(
            normalise_trading_dates(values).tolist(),
            list(pd.to_datetime(["2022-06-10", "2022-06-10", "2022-06-11", "2022-06-12"])),
        )

    def test_membership_reverses_events_from_current_anchor(self) -> None:
        changes = pd.DataFrame(
            [
                {"effective_date": "2020-01-02", "action": "ADD", "symbol": "B"},
                {"effective_date": "2020-01-02", "action": "REMOVE", "symbol": "A"},
                {"effective_date": "2021-01-02", "action": "ADD", "symbol": "C"},
                {"effective_date": "2021-01-02", "action": "REMOVE", "symbol": "B"},
            ]
        )
        history = build_point_in_time_membership(["C", "D"], changes, "2022-01-01", expected_members=2)
        self.assertEqual(history[pd.Timestamp("2021-01-02")], ["C", "D"])
        self.assertEqual(history[pd.Timestamp("2020-01-02")], ["B", "D"])
        self.assertEqual(history[pd.Timestamp("2022-01-01")], ["C", "D"])

    def test_membership_rejects_an_inconsistent_anchor(self) -> None:
        changes = pd.DataFrame([{"effective_date": "2020-01-02", "action": "ADD", "symbol": "B"}])
        with self.assertRaisesRegex(ValueError, "absent from the later basket"):
            build_point_in_time_membership(["A"], changes, "2020-02-01", expected_members=1)

    def test_membership_rejects_a_snapshot_with_the_wrong_constituent_count(self) -> None:
        with self.assertRaisesRegex(ValueError, "expected 30"):
            build_point_in_time_membership(["AAA", "BBB"], pd.DataFrame(
                columns=["effective_date", "action", "symbol"]
            ), "2026-07-01")

    def test_price_cleaning_fills_only_short_gaps_and_calculates_returns(self) -> None:
        raw = pd.DataFrame(
            [
                {"time": "2020-01-01", "symbol": "AAA", "close": 10},
                {"time": "2020-01-02", "symbol": "AAA", "close": None},
                {"time": "2020-01-03", "symbol": "AAA", "close": 12},
            ]
        )
        prices, returns = clean_price_history(raw, ffill_limit=1)
        self.assertEqual(prices["AAA"].tolist(), [10.0, 10.0, 12.0])
        self.assertAlmostEqual(returns.iloc[-1]["AAA"], __import__("math").log(1.2))

    def test_offline_processing_writes_all_expected_artifacts(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            raw_dir = root / "raw"
            processed_dir = root / "processed"
            raw_dir.mkdir()
            pd.DataFrame(
                [
                    {"time": "2020-01-01", "symbol": "A", "close": 10},
                    {"time": "2020-01-01", "symbol": "B", "close": 20},
                    {"time": "2020-01-02", "symbol": "A", "close": 11},
                    {"time": "2020-01-02", "symbol": "B", "close": 21},
                ]
            ).to_csv(raw_dir / "vn30_all_prices_raw.csv", index=False)
            pd.DataFrame(
                [{"time": "2020-01-01", "close": 100}, {"time": "2020-01-02", "close": 101}]
            ).to_csv(raw_dir / "vn30_index_raw.csv", index=False)
            pd.DataFrame(
                [{"effective_date": "2020-01-02", "action": "ADD", "symbol": "B"},
                 {"effective_date": "2020-01-02", "action": "REMOVE", "symbol": "A"}]
            ).to_csv(raw_dir / "vn30_membership_changes.csv", index=False)
            pd.DataFrame(
                [
                    {"snapshot_date": "2020-01-03", "membership_reviewed_through": "2020-01-03", "symbol": "B"}
                ]
            ).to_csv(raw_dir / "vn30_current_members.csv", index=False)

            summary = process_raw_data(raw_dir, processed_dir, expected_members=1)
            self.assertEqual(summary["membership_snapshots"], 2)
            membership = json.loads((processed_dir / "vn30_membership_point_in_time.json").read_text())
            self.assertEqual(membership["2020-01-02"], ["B"])
            self.assertTrue((processed_dir / "vn30_prices_processed.csv").exists())
            self.assertTrue((processed_dir / "vn30_log_returns_processed.csv").exists())
            self.assertTrue((processed_dir / "vn30_index_processed.csv").exists())

    def test_repository_raw_data_reproduces_committed_market_panels(self) -> None:
        root = Path(__file__).resolve().parents[1]
        processed = root / "data" / "processed"
        with tempfile.TemporaryDirectory() as temp_dir:
            process_raw_data(root / "data" / "raw", Path(temp_dir))
            for name in (
                "vn30_prices_processed.csv",
                "vn30_log_returns_processed.csv",
                "vn30_index_processed.csv",
            ):
                generated = pd.read_csv(Path(temp_dir) / name, index_col=0)
                committed = pd.read_csv(processed / name, index_col=0)
                self.assertTrue(generated.equals(committed), name)

            generated_membership = json.loads(
                (Path(temp_dir) / "vn30_membership_point_in_time.json").read_text(encoding="utf-8")
            )
            committed_membership = json.loads(
                (processed / "vn30_membership_point_in_time.json").read_text(encoding="utf-8")
            )
            for date, symbols in committed_membership.items():
                self.assertEqual(set(generated_membership[date]), set(symbols), date)

    def test_latest_download_requires_a_manually_reviewed_anchor(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            raw_dir = Path(temp_dir)
            pd.DataFrame([
                {"snapshot_date": "2020-01-01", "membership_reviewed_through": "2020-01-01", "symbol": "AAA"}
            ]).to_csv(raw_dir / "vn30_current_members.csv", index=False)
            with patch.dict("sys.modules", {"vnstock": ModuleType("vnstock")}):
                with self.assertRaisesRegex(ValueError, "Update the local VN30 members"):
                    download_vnstock_data(raw_dir=raw_dir, update_latest=True)

    def test_download_identifies_rejected_symbol_and_ignores_no_change_rows(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            raw_dir = Path(temp_dir)
            pd.DataFrame([
                {"snapshot_date": "2024-01-01", "membership_reviewed_through": "2024-01-01", "symbol": "AAA"}
            ]).to_csv(raw_dir / "vn30_current_members.csv", index=False)
            pd.DataFrame([
                {"effective_date": "2023-01-01", "action": "NO_CHANGE", "symbol": "BAD"},
                {"effective_date": "2023-01-01", "action": "REMOVE", "symbol": "BBB"},
            ]).to_csv(raw_dir / "vn30_membership_changes.csv", index=False)
            requested = []

            class FakeInstrument:
                def __init__(self, symbol: str) -> None:
                    self.symbol = symbol

                def ohlcv(self, **kwargs: object) -> pd.DataFrame:
                    if self.symbol == "BBB":
                        raise ValueError("invalid symbol")
                    return pd.DataFrame({"time": ["2023-01-01"], "close": [10]})

            class FakeMarket:
                def __init__(self, source: str) -> None:
                    pass

                def equity(self, symbol: str) -> FakeInstrument:
                    requested.append(symbol)
                    return FakeInstrument(symbol)

            fake_vnstock = ModuleType("vnstock")
            fake_vnstock.Market = FakeMarket
            fake_vnstock.Reference = object
            with patch.dict("sys.modules", {"vnstock": fake_vnstock}):
                with self.assertRaisesRegex(RuntimeError, "dnse equity BBB: invalid symbol"):
                    download_vnstock_data(raw_dir=raw_dir)
            self.assertEqual(requested, ["AAA", "BBB"])
            self.assertFalse((raw_dir / "vn30_all_prices_raw.csv").exists())

    def test_mocked_download_writes_inputs_and_provenance_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            raw_dir = Path(temp_dir)
            pd.DataFrame(
                [
                    {"snapshot_date": "2024-01-01", "membership_reviewed_through": "2024-01-01", "symbol": "AAA"},
                    {"snapshot_date": "2024-01-01", "membership_reviewed_through": "2024-01-01", "symbol": "BBB"},
                ]
            ).to_csv(raw_dir / "vn30_current_members.csv", index=False)
            pd.DataFrame(
                [
                    {"effective_date": "2023-07-01", "action": "ADD", "symbol": "BBB"},
                    {"effective_date": "2023-07-01", "action": "REMOVE", "symbol": "CCC"},
                ]
            ).to_csv(raw_dir / "vn30_membership_changes.csv", index=False)
            price_calls: list[dict[str, object]] = []
            market_sources: list[str] = []
            reference_sources: list[str] = []
            equity_calls: list[str] = []

            class FakeInstrument:
                def ohlcv(self, start: str, end: str, interval: str) -> pd.DataFrame:
                    price_calls.append({"start": start, "end": end, "interval": interval})
                    return pd.DataFrame({"time": ["2023-12-29"], "close": [100.0]})

            class FakeMarket:
                def __init__(self, source: str) -> None:
                    self.source = source
                    market_sources.append(source)

                def equity(self, symbol: str) -> FakeInstrument:
                    equity_calls.append(symbol)
                    return FakeInstrument()

                def index(self, symbol: str) -> FakeInstrument:
                    return FakeInstrument()

            class FakeCompany:
                def listing(self) -> pd.DataFrame:
                    return pd.DataFrame({"outstanding_shares": [1_000_000]})

            class FakeReference:
                def __init__(self, source: str) -> None:
                    self.source = source
                    reference_sources.append(source)

                def company(self, symbol: str) -> FakeCompany:
                    return FakeCompany()

            fake_vnstock = ModuleType("vnstock")
            fake_vnstock.Market = FakeMarket
            fake_vnstock.Reference = FakeReference
            with patch.dict("sys.modules", {"vnstock": fake_vnstock}):
                summary = download_vnstock_data(raw_dir=raw_dir)

            manifest = json.loads((raw_dir / "vn30_download_manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(summary["symbols_requested"], 3)
            self.assertEqual(manifest["market_source"], "dnse")
            self.assertEqual(manifest["membership_source"], "local reviewed snapshot")
            self.assertEqual(market_sources, ["dnse"])
            self.assertEqual(reference_sources, ["fhsc"])
            self.assertEqual(manifest["shares_source"], "fhsc")
            self.assertEqual(manifest["membership_snapshot_date"], "2024-01-01")
            self.assertEqual(manifest["price_end_date"], "2024-01-01")
            self.assertEqual(manifest["price_rows"], 3)
            self.assertEqual(manifest["index_rows"], 1)
            self.assertEqual(manifest["share_rows"], 3)
            self.assertEqual(len(price_calls), 4)
            self.assertTrue(all(call["end"] == "2024-01-01" for call in price_calls))

            shares_path = raw_dir / "vn30_outstanding_shares.csv"
            members_path = raw_dir / "vn30_current_members.csv"
            saved_shares = shares_path.read_bytes()
            saved_members = members_path.read_bytes()
            with patch.dict("sys.modules", {"vnstock": fake_vnstock}):
                preserved = download_vnstock_data(raw_dir=raw_dir, keep_shares=True)
            manifest = json.loads((raw_dir / "vn30_download_manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(reference_sources, ["fhsc"])
            self.assertEqual(shares_path.read_bytes(), saved_shares)
            self.assertEqual(members_path.read_bytes(), saved_members)
            self.assertTrue(manifest["shares_snapshot_preserved"])
            self.assertEqual(manifest["shares_source"], "fhsc")
            self.assertEqual(preserved["snapshot_date"], manifest["shares_snapshot_date"])

            equity_calls.clear()
            with patch.dict("sys.modules", {"vnstock": fake_vnstock}):
                fallback = download_vnstock_data(raw_dir=raw_dir, keep_shares=True, use_saved_prices_for=["CCC"])
            manifest = json.loads((raw_dir / "vn30_download_manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(equity_calls, ["AAA", "BBB"])
            self.assertEqual(manifest["saved_price_fallbacks"]["CCC"]["rows"], 1)
            self.assertEqual(fallback["saved_price_fallbacks"], manifest["saved_price_fallbacks"])


class PortfolioSanityTests(unittest.TestCase):
    def test_universe_audit_uses_only_prices_before_rebalance(self) -> None:
        dates = pd.date_range("2020-01-01", periods=8, freq="B")
        prices = pd.DataFrame({
            "AAA": [10.0] * 8,
            "ROS": [float("nan")] * 7 + [20.0],
            "STALE": [10.0] + [float("nan")] * 7,
            "NOSHARES": [10.0] * 8,
        }, index=dates)
        members = {dates[0]: ["AAA", "ROS", "STALE", "NOSHARES", "ABSENT"]}
        shares = pd.Series({"AAA": 10, "ROS": 10, "STALE": 10, "ABSENT": 10})
        audit = audit_universe(dates[-1], prices, members, shares, min_observations=3).set_index("symbol")
        self.assertEqual(audit.loc["AAA", "eligibility"], "price_eligible")
        self.assertEqual(audit.loc["ROS", "eligibility"], "no_price_history")
        self.assertEqual(audit.loc["STALE", "eligibility"], "stale_price")
        self.assertEqual(audit.loc["NOSHARES", "eligibility"], "missing_shares")
        self.assertEqual(audit.loc["ABSENT", "eligibility"], "no_price_history")
        _, symbols = get_estimation_data(dates[-1], prices, members, min_estimation_days=3)
        self.assertNotIn("ROS", symbols)
        self.assertNotIn("STALE", symbols)

    def test_backtest_rejects_missing_held_returns(self) -> None:
        dates = pd.date_range("2020-01-01", periods=3, freq="B")
        prices = pd.DataFrame({"AAA": [10.0, 11.0, float("nan")]}, index=dates)
        weights = {name: pd.Series({"AAA": 1.0}) for name in
                   ("equal", "market_cap", "markowitz", "black_litterman")}
        with patch("src.backtest_engine.compute_weights_at_date", return_value=weights):
            with self.assertRaisesRegex(ValueError, "Missing holding-period prices.*AAA"):
                run_backtest([dates[0], dates[-1]], prices, {dates[0]: ["AAA"]}, pd.Series({"AAA": 1}), prices["AAA"])

    def test_quarterly_schedule_includes_final_partial_period_endpoint(self) -> None:
        dates = quarterly_rebalance_schedule("2021-01-01", "2021-11-15 07:00:00")
        self.assertEqual(
            list(dates),
            [
                pd.Timestamp("2021-01-01"),
                pd.Timestamp("2021-04-01"),
                pd.Timestamp("2021-07-01"),
                pd.Timestamp("2021-10-01"),
                pd.Timestamp("2021-11-15"),
            ],
        )

    def test_rebalance_estimation_excludes_rebalance_day(self) -> None:
        dates = pd.date_range("2020-01-01", periods=8, freq="B")
        prices = pd.DataFrame({"AAA": [10, 11, 12, 13, 14, 15, 16, 1000]}, index=dates)
        membership = {dates[0]: ["AAA"]}
        window, symbols = get_estimation_data(dates[-1], prices, membership, min_estimation_days=3)
        self.assertEqual(symbols, ["AAA"])
        self.assertLess(window.index.max(), dates[-1])
        self.assertNotIn(1000, window["AAA"].values)

    def test_126_day_estimation_does_not_require_253_day_momentum_history(self) -> None:
        dates = pd.date_range("2020-01-01", periods=220, freq="B")
        symbols = ["AAA", "BBB", "CCC", "DDD", "EEE"]
        prices = pd.DataFrame(
            {symbol: [100 + i * (offset + 1) for i in range(len(dates))]
             for offset, symbol in enumerate(symbols)},
            index=dates,
        )
        membership = {dates[0]: symbols}

        estimation, eligible = get_estimation_data(
            dates[-1] + pd.Timedelta(days=1), prices, membership
        )
        self.assertEqual(eligible, symbols)
        self.assertEqual(len(estimation), len(dates))
        self.assertEqual(compute_momentum_views(estimation, eligible), {})

        longer_history = pd.concat(
            [prices, pd.DataFrame({symbol: [prices[symbol].iloc[-1] * 1.01] for symbol in symbols},
                                  index=[dates[-1] + pd.Timedelta(days=1)])]
        )
        longer_history = longer_history.reindex(
            pd.bdate_range(dates[0], periods=253)
        ).ffill()
        self.assertEqual(len(compute_momentum_views(longer_history, symbols)), 5)

    def test_equal_weights_sum_to_one(self) -> None:
        self.assertAlmostEqual(compute_equal_weights(["AAA", "BBB", "CCC"]).sum(), 1.0)

    def test_transaction_cost_applies_sell_tax_only_to_sells(self) -> None:
        old = pd.Series({"AAA": 0.6, "BBB": 0.4})
        new = pd.Series({"AAA": 0.4, "BBB": 0.6})
        self.assertAlmostEqual(compute_transaction_cost(None, new), 0.0)
        self.assertAlmostEqual(compute_transaction_cost(old, new), 0.001)

    def test_turnover_hhi_and_bootstrap_are_reproducible(self) -> None:
        first = pd.Series({"AAA": 0.5, "BBB": 0.5})
        second = pd.Series({"AAA": 0.25, "BBB": 0.75})
        dates = [pd.Timestamp("2020-01-01"), pd.Timestamp("2020-04-01")]
        self.assertAlmostEqual(compute_turnover_series(dict(zip(dates, [first, second]))).iloc[0], 0.25)
        self.assertAlmostEqual(compute_hhi(first), 0.5)
        self.assertEqual(
            bootstrap_sharpe_ci(pd.Series([0.01, 0.03, -0.02, 0.04]), n_boot=50, seed=7),
            bootstrap_sharpe_ci(pd.Series([0.01, 0.03, -0.02, 0.04]), n_boot=50, seed=7),
        )
        drawdowns = compute_drawdown_series(pd.Series([1.0, 1.2, 0.9]))
        self.assertAlmostEqual(drawdowns.min(), -0.25)

    def test_partial_final_quarter_is_normalized_for_annual_metrics(self) -> None:
        dates = pd.to_datetime(["2024-01-01", "2024-04-01", "2024-05-01"])
        cumulative = pd.Series([1.0, 1.1, 1.15], index=dates)
        final_quarter_return = (1.15 / 1.1) ** (91 / 30) - 1
        normalized_returns = pd.Series([0.1, final_quarter_return])

        metrics = compute_full_metrics(cumulative)
        extended = compute_extended_metrics(cumulative)
        expected_cagr = 1.15 ** (365.25 / 121) - 1
        self.assertAlmostEqual(metrics["CAGR"], expected_cagr)
        self.assertAlmostEqual(metrics["Volatility"], normalized_returns.std(ddof=1) * 2)
        self.assertAlmostEqual(
            extended["VaR (95%)"], normalized_returns.quantile(0.05)
        )

        raw_returns = pd.Series([0.1, 1.15 / 1.1 - 1], index=dates[1:])
        adjusted_ci = bootstrap_sharpe_ci(
            raw_returns, n_boot=100, seed=7, period_start_date=dates[0]
        )
        expected_ci = bootstrap_sharpe_ci(
            pd.Series([0.1, final_quarter_return]), n_boot=100, seed=7
        )
        self.assertEqual(adjusted_ci, expected_ci)

    def test_metrics_match_the_saved_summary(self) -> None:
        root = Path(__file__).resolve().parents[1]
        cumulative = pd.read_csv(
            root / "data" / "processed" / "backtest_results.csv",
            index_col=0,
            parse_dates=True,
        )
        expected = pd.read_csv(
            root / "data" / "processed" / "metrics_summary.csv",
            index_col=0,
        )
        for strategy in expected.index:
            actual_metrics = compute_full_metrics(
                cumulative[strategy], compute_drawdown_series(cumulative[strategy])
            )
            for metric in actual_metrics:
                self.assertAlmostEqual(
                    actual_metrics[metric],
                    float(expected.loc[strategy, metric]),
                    places=12,
                    msg=f"{strategy} {metric}",
                )


if __name__ == "__main__":
    unittest.main()

"""Checks for downside metrics and wealth attribution."""

import unittest

import pandas as pd

from src.attribution import wealth_attribution
from src.backtest_engine import compute_transaction_cost
from src.metrics import compute_extended_metrics, paired_block_bootstrap


class AttributionMetricsTests(unittest.TestCase):
    def test_paired_bootstrap_preserves_pairing(self) -> None:
        values = [1.0, 1.1, 1.03, 1.2, 1.15, 1.25]
        frame = pd.DataFrame({"black_litterman": values, "equal": values})
        result = paired_block_bootstrap(frame, n_boot=100, block_length=2)
        for column in ("estimate", "ci_2.5%", "ci_97.5%"):
            self.assertTrue((result[column].abs() < 1e-12).all())

    def test_sortino_uses_target_shortfalls_over_all_periods(self) -> None:
        values = pd.Series([1.0, 1.1, 1.045, 1.1495])
        metrics = compute_extended_metrics(values, periods_per_year=4, risk_free_rate=0.04)
        returns = values.pct_change().dropna()
        downside = (((returns - 0.01).clip(upper=0) ** 2).mean() * 4) ** 0.5
        self.assertAlmostEqual(metrics["Sortino"], (returns.mean() * 4 - 0.04) / downside)
        self.assertAlmostEqual(metrics["VaR (95%)"], returns.quantile(0.05))

    def test_attribution_reconciles_costs_and_rejects_mismatch(self) -> None:
        dates = pd.to_datetime(["2021-01-01", "2021-04-01", "2021-07-01"])
        prices = pd.DataFrame({"AAA": [10, 11, 12], "BBB": [10, 10, 9]}, index=dates)
        first, second = pd.Series({"AAA": 1.0}), pd.Series({"BBB": 1.0})
        cost = compute_transaction_cost(first, second)
        results = pd.DataFrame({"test": [1.0, 1.1, 1.1 * 0.9 * (1 - cost)]}, index=dates)
        weights = {"test": {dates[0]: first, dates[1]: second}}
        attribution = wealth_attribution(results, weights, prices)
        self.assertAlmostEqual(attribution["test"].sum(), results["test"].iloc[-1] - 1)
        self.assertLess(attribution.loc["trading_costs", "test"], 0)
        results.iloc[-1, 0] += 0.01
        with self.assertRaisesRegex(ValueError, "does not reconcile"):
            wealth_attribution(results, weights, prices)


if __name__ == "__main__":
    unittest.main()

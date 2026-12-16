"""Run the quarterly walk-forward backtest and save results and weights."""

from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

from src.backtest_engine import quarterly_rebalance_schedule, run_backtest
from src.config import RISK_FREE_RATE
from src.data_loader import PROJECT_ROOT, load_outstanding_shares, load_week1_outputs


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start-date", default="2021-01-01")
    parser.add_argument("--end-date", help="Defaults to the final processed price date")
    parser.add_argument("--confidence", type=float, default=0.5)
    parser.add_argument("--risk-free-rate", type=float, default=RISK_FREE_RATE)
    parser.add_argument("--results", type=Path, default=PROJECT_ROOT / "data" / "processed" / "week4_backtest_results.csv")
    parser.add_argument("--weights", type=Path, default=PROJECT_ROOT / "data" / "processed" / "week4_allocation_weights.csv")
    args = parser.parse_args()

    data = load_week1_outputs()
    shares = load_outstanding_shares()
    prices = data["prices_pivot"]
    end_date = pd.Timestamp(args.end_date) if args.end_date else prices.index.max()
    dates = quarterly_rebalance_schedule(args.start_date, end_date)

    results, history = run_backtest(
        dates,
        prices,
        data["pit_membership"],
        shares,
        data["vn30_index"],
        fixed_confidence=args.confidence,
        return_weights_history=True,
        risk_free_rate=args.risk_free_rate,
    )
    args.results.parent.mkdir(parents=True, exist_ok=True)
    args.weights.parent.mkdir(parents=True, exist_ok=True)
    results.to_csv(args.results, index_label="date")

    rows = [
        {"date": date, "strategy": strategy, "symbol": symbol, "weight": weight}
        for strategy, by_date in history.items()
        for date, weights in by_date.items()
        for symbol, weight in weights.items()
    ]
    pd.DataFrame(rows, columns=["date", "strategy", "symbol", "weight"]).to_csv(args.weights, index=False)
    print(f"Saved backtest values to {args.results}")
    print(f"Saved {len(rows)} weight rows to {args.weights}")


if __name__ == "__main__":
    main()

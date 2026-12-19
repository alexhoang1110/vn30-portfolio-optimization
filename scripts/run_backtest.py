"""Run the quarterly walk-forward backtest and save results and weights."""

from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

from src.backtest_engine import quarterly_rebalance_schedule, run_backtest
from src.config import RISK_FREE_RATE
from src.data_loader import PROJECT_ROOT, load_research_shares, load_week1_outputs, research_end_date, validate_research_window


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start-date", default="2021-01-01")
    parser.add_argument("--end-date", help="Defaults to the final processed price date")
    parser.add_argument("--confidence", type=float, default=0.5)
    parser.add_argument("--risk-free-rate", type=float, default=RISK_FREE_RATE)
    parser.add_argument("--shares-mode", choices=["history", "snapshot"], default="history")
    parser.add_argument("--shares-history", type=Path, help="Verified share-history CSV")
    parser.add_argument("--results", type=Path, default=PROJECT_ROOT / "data" / "processed" / "backtest_results.csv")
    parser.add_argument("--weights", type=Path, default=PROJECT_ROOT / "data" / "processed" / "allocation_weights.csv")
    parser.add_argument("--universe-audit", type=Path, default=PROJECT_ROOT / "data" / "processed" / "universe_coverage.csv")
    args = parser.parse_args()

    data = load_week1_outputs()
    shares = load_research_shares(args.shares_mode, args.shares_history)
    prices = data["prices_pivot"]
    end_date = pd.Timestamp(args.end_date) if args.end_date else research_end_date(data)
    validate_research_window(data, args.start_date, end_date)
    dates = quarterly_rebalance_schedule(args.start_date, end_date)

    audit: list[pd.DataFrame] = []
    results, history = run_backtest(
        dates,
        prices,
        data["pit_membership"],
        shares,
        data["vn30_index"],
        fixed_confidence=args.confidence,
        return_weights_history=True,
        risk_free_rate=args.risk_free_rate,
        universe_audit=audit,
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
    args.universe_audit.parent.mkdir(parents=True, exist_ok=True)
    if audit:
        pd.concat(audit, ignore_index=True).to_csv(args.universe_audit, index=False)
    print(f"Saved backtest values to {args.results}")
    print(f"Saved {len(rows)} weight rows to {args.weights}")
    if audit:
        print(f"Saved universe coverage to {args.universe_audit}")


if __name__ == "__main__":
    main()

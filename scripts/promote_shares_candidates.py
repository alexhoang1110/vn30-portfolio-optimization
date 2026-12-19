"""Promote ratio candidates for the historical study universe with explicit lag provenance."""

from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

from src.allocation_baseline import get_symbols_at_period
from src.backtest_engine import quarterly_rebalance_schedule
from src.data_loader import PROJECT_ROOT, load_week1_outputs
from src.shares_promote import promote_ratio_candidates


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=PROJECT_ROOT / "data/raw/vn30_shares_crawl_candidates.csv")
    parser.add_argument("--output", type=Path, default=PROJECT_ROOT / "data/raw/vn30_outstanding_shares_history.csv")
    parser.add_argument("--start-date", default="2021-01-01")
    parser.add_argument("--end-date", default="2026-07-01")
    parser.add_argument("--assumed-lag-days", type=int, required=True)
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()
    if args.input.resolve() == args.output.resolve():
        parser.error("Input and output must differ")
    if args.output.exists() and not args.overwrite and not pd.read_csv(args.output).empty:
        parser.error("Output contains records; use --overwrite to replace them")
    membership = load_week1_outputs()["pit_membership"]
    dates = quarterly_rebalance_schedule(args.start_date, args.end_date)
    baskets = [get_symbols_at_period(membership, d) for d in dates]
    if any(b is None for b in baskets):
        parser.error("Membership coverage does not reach the requested start")
    symbols = set().union(*(set(b) for b in baskets))
    history = promote_ratio_candidates(pd.read_csv(args.input), symbols, args.assumed_lag_days)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    history.to_csv(args.output, index=False, date_format="%Y-%m-%d")
    print(f"Saved {len(history)} estimated records for {history.symbol.nunique()} symbols to {args.output}")
    print("Report-end dates and missing filing dates are proxies. Review coverage before interpreting results.")


if __name__ == "__main__":
    main()

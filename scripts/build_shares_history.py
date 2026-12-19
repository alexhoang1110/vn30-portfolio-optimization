"""Create a rebalance-date share panel from verified historical records."""

from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

from src.allocation_baseline import get_symbols_at_period
from src.backtest_engine import quarterly_rebalance_schedule
from src.data_loader import PROJECT_ROOT, load_week1_outputs, research_end_date, validate_research_window
from src.shares_history import build_share_panel, load_share_history


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=PROJECT_ROOT / "data/raw/vn30_outstanding_shares_history.csv")
    parser.add_argument("--output", type=Path, default=PROJECT_ROOT / "data/processed/vn30_shares_by_rebalance.csv")
    parser.add_argument("--start-date", default="2021-01-01")
    parser.add_argument("--end-date", help="Defaults to the last processed price date")
    parser.add_argument("--require-complete", action="store_true", help="Exit with an error if any basket record is missing")
    args = parser.parse_args()

    history = load_share_history(args.input)
    data = load_week1_outputs()
    end_date = args.end_date or research_end_date(data)
    validate_research_window(data, args.start_date, end_date)
    dates = quarterly_rebalance_schedule(args.start_date, end_date)
    baskets = {date: get_symbols_at_period(data["pit_membership"], date) or [] for date in dates}
    panel = build_share_panel(history, dates, baskets)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    panel.to_csv(args.output, index=False)
    missing = int(panel["coverage_status"].eq("missing").sum())
    empty_baskets = sum(not symbols for symbols in baskets.values())
    print(f"Saved {len(panel)} records to {args.output}; {missing} missing shares, {empty_baskets} empty baskets.")
    if args.require_complete and (missing or empty_baskets):
        parser.exit(1, "Share coverage is incomplete. Review the output and add verified records.\n")


if __name__ == "__main__":
    main()

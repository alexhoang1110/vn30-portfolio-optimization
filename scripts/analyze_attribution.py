"""Attribute terminal wealth and optionally rerun without leading contributors."""

from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

from src.attribution import read_weight_history, wealth_attribution
from src.backtest_engine import run_backtest
from src.data_loader import PROJECT_ROOT, load_research_shares, load_week1_outputs
from src.metrics import compute_extended_metrics, compute_full_metrics, paired_block_bootstrap


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exclude-top", type=int, default=0,
                        help="Rerun excluding this many largest BL-minus-equal contributors")
    parser.add_argument("--output-dir", type=Path, default=PROJECT_ROOT / "data" / "processed")
    args = parser.parse_args()
    if args.exclude_top < 0:
        parser.error("--exclude-top must be nonnegative")
    directory = PROJECT_ROOT / "data" / "processed"
    results = pd.read_csv(directory / "backtest_results.csv", index_col=0, parse_dates=True)
    weights = read_weight_history(directory / "allocation_weights.csv")
    data = load_week1_outputs()
    attribution = wealth_attribution(results, weights, data["prices_pivot"])
    attribution["black_litterman_minus_equal"] = attribution["black_litterman"] - attribution["equal"]
    attribution = attribution.sort_values("black_litterman_minus_equal", ascending=False)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    attribution.to_csv(args.output_dir / "wealth_attribution.csv", index_label="symbol")
    paired_block_bootstrap(results).to_csv(args.output_dir / "paired_bootstrap.csv", index=False)
    if args.exclude_top:
        candidates = attribution.drop(index="trading_costs", errors="ignore")
        excluded = candidates[candidates["black_litterman_minus_equal"] > 0].head(args.exclude_top).index.tolist()
        membership = {date: [symbol for symbol in symbols if symbol not in excluded]
                      for date, symbols in data["pit_membership"].items()}
        rerun = run_backtest(results.index, data["prices_pivot"], membership,
                             load_research_shares(), data["vn30_index"])
        if not rerun.index.equals(results.index):
            raise ValueError("Exclusion rerun did not cover the original intervals")
        rerun.to_csv(args.output_dir / "exclusion_backtest_results.csv", index_label="date")
        summary = []
        for scenario, frame in (("original", results), ("exclusion", rerun)):
            for strategy in frame:
                summary.append({"scenario": scenario, "excluded_symbols": ",".join(excluded) if scenario == "exclusion" else "",
                                "strategy": strategy, **compute_full_metrics(frame[strategy]),
                                **compute_extended_metrics(frame[strategy])})
        pd.DataFrame(summary).to_csv(args.output_dir / "exclusion_summary.csv", index=False)
        print(f"Excluded symbols: {', '.join(excluded)}")
    print(f"Saved attribution to {args.output_dir}")


if __name__ == "__main__":
    main()

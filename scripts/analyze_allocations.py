"""Calculate current point-in-time benchmark and optimized weights."""

from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

from src.allocation_baseline import get_symbols_at_latest_period
from src.backtest_engine import compute_weights_at_date
from src.data_loader import PROJECT_ROOT, load_research_shares, load_week1_outputs


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=PROJECT_ROOT / "data" / "processed" / "baseline_allocation_weights.csv")
    parser.add_argument("--plot", action="store_true", help="Save an allocation chart")
    parser.add_argument("--shares-mode", choices=["history", "snapshot"], default="history")
    parser.add_argument("--shares-history", type=Path, help="Verified share-history CSV")
    args = parser.parse_args()

    data = load_week1_outputs()
    shares = load_research_shares(args.shares_mode, args.shares_history)
    _, latest_date = get_symbols_at_latest_period(data["pit_membership"])
    weights = compute_weights_at_date(
        latest_date,
        data["prices_pivot"],
        data["pit_membership"],
        shares,
        data["vn30_index"],
    )
    if weights is None:
        raise RuntimeError(f"Could not optimize at {latest_date.date()}: insufficient input history")

    comparison = pd.DataFrame(weights).fillna(0).sort_index()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    comparison.to_csv(args.output, index_label="symbol")
    print(f"Saved {len(comparison)} allocation rows to {args.output}")

    if args.plot:
        import matplotlib.pyplot as plt

        ax = comparison.plot(kind="bar", figsize=(14, 6))
        ax.set_ylabel("Portfolio weight")
        ax.set_title(f"VN30 allocation weights at {latest_date.date()}")
        plt.tight_layout()
        output = PROJECT_ROOT / "outputs" / "current_allocation_weights.png"
        output.parent.mkdir(parents=True, exist_ok=True)
        plt.savefig(output, dpi=150, bbox_inches="tight")
        plt.close()
        print(f"Saved chart to {output}")


if __name__ == "__main__":
    main()

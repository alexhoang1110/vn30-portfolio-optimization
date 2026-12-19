"""Calculate backtest metrics, robustness tables and optional charts."""

from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

from src.backtest_engine import run_backtest
from src.config import RISK_FREE_RATE
from src.data_loader import PROJECT_ROOT, load_research_shares, load_week1_outputs
from src.metrics import (
    bootstrap_sharpe_ci,
    compute_drawdown_series,
    compute_extended_metrics,
    compute_full_metrics,
    compute_hhi_history,
    compute_turnover_series,
    drawdown_summary,
)


def _read_weights(path: Path) -> dict[str, dict[pd.Timestamp, pd.Series]]:
    frame = pd.read_csv(path, parse_dates=["date"])
    required = {"date", "strategy", "symbol", "weight"}
    if not required.issubset(frame.columns):
        raise ValueError(f"Weight file must contain columns: {sorted(required)}")
    return {
        strategy: {
            pd.Timestamp(date): group.set_index("symbol")["weight"].astype(float)
            for date, group in strategy_frame.groupby("date")
        }
        for strategy, strategy_frame in frame.groupby("strategy")
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, default=PROJECT_ROOT / "data" / "processed" / "backtest_results.csv")
    parser.add_argument("--weights", type=Path, default=PROJECT_ROOT / "data" / "processed" / "allocation_weights.csv")
    parser.add_argument("--output-dir", type=Path, default=PROJECT_ROOT / "data" / "processed")
    parser.add_argument("--risk-free-rate", type=float, default=RISK_FREE_RATE)
    parser.add_argument("--periods-per-year", type=int, default=4)
    parser.add_argument("--bootstrap-samples", type=int, default=1000)
    parser.add_argument("--plot", action="store_true", help="Save evaluation charts")
    parser.add_argument("--shares-mode", choices=["history", "snapshot"], default="history")
    parser.add_argument("--shares-history", type=Path, help="Verified share-history CSV")
    args = parser.parse_args()

    shares = load_research_shares(args.shares_mode, args.shares_history)
    results = pd.read_csv(args.results, index_col=0, parse_dates=True)
    weights_history = _read_weights(args.weights)
    drawdowns = results.apply(compute_drawdown_series)
    hhi = compute_hhi_history(weights_history)
    turnover = pd.DataFrame(
        {strategy: compute_turnover_series(by_date) for strategy, by_date in weights_history.items()}
    )

    metrics: dict[str, dict[str, float]] = {}
    for strategy in results.columns:
        values = compute_full_metrics(
            results[strategy], drawdowns[strategy], args.periods_per_year, args.risk_free_rate
        )
        values.update(compute_extended_metrics(results[strategy], args.periods_per_year, args.risk_free_rate))
        values["Mean Turnover"] = float(turnover[strategy].mean()) if strategy in turnover else float("nan")
        strategy_hhi = hhi[strategy].dropna() if strategy in hhi else pd.Series(dtype=float)
        values["Mean HHI"] = float(strategy_hhi.mean()) if not strategy_hhi.empty else float("nan")
        values["Max HHI"] = float(strategy_hhi.max()) if not strategy_hhi.empty else float("nan")
        low, high = bootstrap_sharpe_ci(
            results[strategy].pct_change(),
            n_boot=args.bootstrap_samples,
            periods_per_year=args.periods_per_year,
            risk_free_rate=args.risk_free_rate,
            period_start_date=results.index[0],
        )
        values["Sharpe CI 2.5%"] = low
        values["Sharpe CI 97.5%"] = high
        metrics[strategy] = values

    args.output_dir.mkdir(parents=True, exist_ok=True)
    pd.DataFrame.from_dict(metrics, orient="index").to_csv(args.output_dir / "metrics_summary.csv", index_label="strategy")
    drawdowns.to_csv(args.output_dir / "drawdowns.csv", index_label="date")
    drawdown_summary(drawdowns).to_csv(args.output_dir / "drawdown_summary.csv", index_label="strategy")
    hhi.to_csv(args.output_dir / "hhi_over_time.csv", index_label="date")
    turnover.to_csv(args.output_dir / "turnover.csv", index_label="date")

    data = load_week1_outputs()
    dates = results.index
    sensitivity: dict[str, pd.Series] = {"confidence=0.5": results["black_litterman"]}
    summary_rows: list[dict[str, float]] = []
    for confidence in (0.3, 0.7):
        comparison = run_backtest(
            dates,
            data["prices_pivot"],
            data["pit_membership"],
            shares,
            data["vn30_index"],
            fixed_confidence=confidence,
            risk_free_rate=args.risk_free_rate,
        )
        series = comparison["black_litterman"]
        sensitivity[f"confidence={confidence:.1f}"] = series
        summary_rows.append(
            {"confidence": confidence, **compute_full_metrics(series, risk_free_rate=args.risk_free_rate)}
        )
    sensitivity_frame = pd.DataFrame(sensitivity)
    sensitivity_frame.to_csv(args.output_dir / "confidence_sensitivity.csv", index_label="date")
    summary_rows.append(
        {
            "confidence": 0.5,
            **compute_full_metrics(results["black_litterman"], risk_free_rate=args.risk_free_rate),
        }
    )
    pd.DataFrame(summary_rows).sort_values("confidence").to_csv(
        args.output_dir / "confidence_sensitivity_summary.csv", index=False
    )
    print(f"Saved evaluation tables to {args.output_dir}")

    if args.plot:
        import matplotlib.pyplot as plt

        for table, title, filename in (
            (results, "Cumulative portfolio value", "cumulative_returns.png"),
            (drawdowns, "Portfolio drawdowns", "drawdowns.png"),
            (hhi, "Portfolio concentration (HHI)", "hhi_over_time.png"),
            (sensitivity_frame, "Black-Litterman confidence sensitivity", "confidence_sensitivity.png"),
        ):
            ax = table.plot(figsize=(12, 6))
            ax.set_title(title)
            ax.grid(True, alpha=0.25)
            plt.tight_layout()
            output = PROJECT_ROOT / "outputs" / filename
            output.parent.mkdir(parents=True, exist_ok=True)
            plt.savefig(output, dpi=150, bbox_inches="tight")
            plt.close()


if __name__ == "__main__":
    main()

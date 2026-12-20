"""Terminal wealth attribution for the endpoint backtest."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from src.backtest_engine import compute_transaction_cost


def read_weight_history(path: Path) -> dict[str, dict[pd.Timestamp, pd.Series]]:
    """Load saved target weights grouped by strategy and rebalance date."""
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


def wealth_attribution(
    results: pd.DataFrame,
    weights: dict[str, dict[pd.Timestamp, pd.Series]],
    prices: pd.DataFrame,
) -> pd.DataFrame:
    """Attribute changes in unit starting wealth to symbols and trading costs.

    Each interval's contribution is scaled by its starting portfolio value.
    The sum equals terminal value minus initial value for each strategy.
    """
    contributions: dict[str, dict[str, float]] = {}
    for strategy in results:
        totals: dict[str, float] = {"trading_costs": 0.0}
        previous = None
        for start, end in zip(results.index[:-1], results.index[1:]):
            current = weights[strategy][start]
            held = current[current.abs() > 1e-10]
            window = prices.loc[(prices.index >= start) & (prices.index <= end)]
            returns = window.iloc[-1].div(window.iloc[0]).sub(1).reindex(held.index)
            if returns.isna().any():
                raise ValueError(f"Missing attribution prices for {strategy} at {start}")
            wealth = float(results.loc[start, strategy])
            gross = float((held * returns).sum())
            for symbol, contribution in (wealth * held * returns).items():
                totals[symbol] = totals.get(symbol, 0.0) + float(contribution)
            totals["trading_costs"] -= wealth * (1 + gross) * compute_transaction_cost(previous, current)
            previous = current
        if abs(sum(totals.values()) - (results[strategy].iloc[-1] - results[strategy].iloc[0])) > 1e-8:
            raise ValueError(f"Attribution does not reconcile for {strategy}")
        contributions[strategy] = totals
    return pd.DataFrame(contributions).fillna(0.0)

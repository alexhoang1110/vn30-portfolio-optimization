"""Walk-forward VN30 backtest using only saved inputs and pre-rebalance data."""

from __future__ import annotations

import numpy as np
import pandas as pd
from pypfopt import black_litterman, expected_returns
from pypfopt.black_litterman import BlackLittermanModel
from pypfopt.efficient_frontier import EfficientFrontier
from pypfopt.risk_models import CovarianceShrinkage

from src.allocation_baseline import (
    compute_equal_weights,
    compute_market_caps_from_window,
    get_symbols_at_period,
)
from src.config import RISK_FREE_RATE, TRADING_DAYS_PER_YEAR


def quarterly_rebalance_schedule(start_date: str | pd.Timestamp, end_date: str | pd.Timestamp) -> pd.DatetimeIndex:
    """Return quarter starts plus the final data date as the last exit point."""
    start = pd.Timestamp(start_date)
    end = pd.Timestamp(end_date)
    if start.tzinfo is not None:
        start = start.tz_convert("Asia/Ho_Chi_Minh").tz_localize(None)
    if end.tzinfo is not None:
        end = end.tz_convert("Asia/Ho_Chi_Minh").tz_localize(None)
    start = start.normalize()
    end = end.normalize()
    if end <= start:
        raise ValueError("Backtest end date must be after its start date")
    quarter_starts = pd.date_range(start=start, end=end, freq="QS")
    dates = pd.DatetimeIndex([start]).append(quarter_starts).append(pd.DatetimeIndex([end]))
    return dates.unique().sort_values()


def _prices_before(
    rebalance_date: pd.Timestamp,
    prices_pivot: pd.DataFrame,
    symbols: list[str],
    window_years: int,
) -> pd.DataFrame:
    date = pd.Timestamp(rebalance_date)
    start = date - pd.DateOffset(years=window_years)
    mask = (prices_pivot.index >= start) & (prices_pivot.index < date)
    return prices_pivot.loc[mask, symbols]


def get_estimation_data(
    rebalance_date: pd.Timestamp,
    prices_pivot: pd.DataFrame,
    pit_membership: dict[pd.Timestamp, list[str]],
    window_years: int = 2,
    min_estimation_days: int = 126,
) -> tuple[pd.DataFrame | None, list[str]]:
    """Return a complete optimizer panel; the rebalance date itself is excluded."""
    active_symbols = get_symbols_at_period(pit_membership, rebalance_date)
    if not active_symbols:
        return None, []
    history = _prices_before(rebalance_date, prices_pivot, active_symbols, window_years)
    estimation_symbols = [symbol for symbol in active_symbols if history[symbol].notna().sum() >= min_estimation_days]
    if not estimation_symbols:
        return None, []
    estimation_prices = history[estimation_symbols].dropna(how="any")
    if len(estimation_prices) < min_estimation_days:
        return None, []
    return estimation_prices, estimation_symbols


def compute_momentum_views(
    price_history: pd.DataFrame,
    symbols: list[str],
    min_observations: int = TRADING_DAYS_PER_YEAR + 1,
) -> dict[str, float]:
    """Build dampened 12-month views only for symbols with a full lookback."""
    eligible = [
        symbol for symbol in symbols
        if symbol in price_history.columns and price_history[symbol].notna().sum() >= min_observations
    ]
    if not eligible:
        return {}
    momentum = price_history[eligible].ffill(limit=5).pct_change(TRADING_DAYS_PER_YEAR).iloc[-1].dropna()
    return (momentum.sort_values(ascending=False).head(5) / 10.0).to_dict()


def _max_sharpe_or_min_volatility(
    expected: pd.Series,
    covariance: pd.DataFrame,
    risk_free_rate: float,
    rebalance_date: pd.Timestamp,
    strategy_name: str,
) -> pd.Series:
    """Use minimum volatility if no asset has forecast return above cash."""
    frontier = EfficientFrontier(expected, covariance)
    max_expected = float(expected.max())
    if max_expected <= risk_free_rate:
        print(
            f"Warning: {strategy_name} on {pd.Timestamp(rebalance_date).date()} has no expected return "
            f"above the {risk_free_rate:.2%} risk-free rate (maximum: {max_expected:.2%}); "
            "using the minimum-volatility portfolio for this rebalance."
        )
        return pd.Series(frontier.min_volatility(), dtype=float)
    return pd.Series(frontier.max_sharpe(risk_free_rate=risk_free_rate), dtype=float)


def compute_weights_at_date(
    rebalance_date: pd.Timestamp,
    prices_pivot: pd.DataFrame,
    pit_membership: dict[pd.Timestamp, list[str]],
    outstanding_shares: pd.Series,
    vn30_index: pd.Series,
    min_eligible: int = 5,
    fixed_confidence: float = 0.5,
    risk_free_rate: float = RISK_FREE_RATE,
    min_estimation_days: int = 126,
    min_momentum_days: int = TRADING_DAYS_PER_YEAR + 1,
) -> dict[str, pd.Series] | None:
    """Build active-universe benchmarks and estimation-universe optimizers.

    Equal and market-cap benchmarks use all active constituents with available
    prices/shares. Optimizers use their own minimum estimation sample; only
    Black-Litterman's momentum views use the separate 253-observation rule.
    """
    date = pd.Timestamp(rebalance_date)
    active_symbols = get_symbols_at_period(pit_membership, date)
    if not active_symbols:
        return None

    active_history = _prices_before(date, prices_pivot, active_symbols, window_years=2)
    if active_history.empty:
        return None
    latest_prices = active_history.ffill(limit=5).iloc[-1]
    benchmark_symbols = latest_prices.dropna().index.astype(str).tolist()
    if not benchmark_symbols:
        return None

    equal_weights = compute_equal_weights(benchmark_symbols)
    market_caps = compute_market_caps_from_window(benchmark_symbols, active_history, outstanding_shares)
    if market_caps.empty or market_caps.sum() <= 0:
        return None
    market_cap_weights = market_caps / market_caps.sum()

    model_prices, model_symbols = get_estimation_data(
        date,
        prices_pivot,
        pit_membership,
        window_years=2,
        min_estimation_days=min_estimation_days,
    )
    if model_prices is None or len(model_symbols) < min_eligible:
        return None

    model_caps = compute_market_caps_from_window(model_symbols, model_prices, outstanding_shares)
    model_symbols = model_caps.index.tolist()
    if len(model_symbols) < min_eligible:
        return None
    model_prices = model_prices[model_symbols]
    covariance = CovarianceShrinkage(model_prices).ledoit_wolf()
    expected = expected_returns.mean_historical_return(model_prices)

    markowitz = _max_sharpe_or_min_volatility(
        expected, covariance, risk_free_rate, date, "Markowitz"
    )

    index_history = vn30_index.loc[vn30_index.index < date].dropna()
    if index_history.empty:
        return None
    delta = black_litterman.market_implied_risk_aversion(
        index_history, risk_free_rate=risk_free_rate
    )
    prior = black_litterman.market_implied_prior_returns(model_caps, delta, covariance)

    views = compute_momentum_views(active_history, model_symbols, min_observations=min_momentum_days)
    if views:
        model = BlackLittermanModel(
            covariance,
            pi=prior,
            absolute_views=views,
            omega="idzorek",
            view_confidences=[fixed_confidence] * len(views),
        )
        bl_returns = model.bl_returns()
        bl_covariance = model.bl_cov()
    else:
        bl_returns = prior
        bl_covariance = covariance
    black_litterman_weights = _max_sharpe_or_min_volatility(
        bl_returns, bl_covariance, risk_free_rate, date, "Black-Litterman"
    )

    result = {
        "equal": equal_weights,
        "market_cap": market_cap_weights,
        "markowitz": markowitz,
        "black_litterman": black_litterman_weights,
    }
    for strategy, weights in result.items():
        if not np.isfinite(weights.to_numpy()).all() or not np.isclose(weights.sum(), 1.0, atol=1e-6):
            raise ValueError(f"{strategy} produced invalid portfolio weights at {date.date()}")
    return result


def compute_transaction_cost(
    old_weights: pd.Series | None,
    new_weights: pd.Series,
    brokerage_fee: float = 0.002,
    sell_tax: float = 0.001,
) -> float:
    """Compare target weights; first allocation is free, sells also pay tax.

    The previous weights are the prior target weights, not holdings adjusted
    for market drift during the previous interval.
    """
    if old_weights is None:
        return 0.0
    symbols = old_weights.index.union(new_weights.index)
    change = new_weights.reindex(symbols, fill_value=0) - old_weights.reindex(symbols, fill_value=0)
    buys = change.clip(lower=0).sum()
    sells = -change.clip(upper=0).sum()
    return float(buys * brokerage_fee + sells * (brokerage_fee + sell_tax))


def run_backtest(
    rebalance_dates: list[pd.Timestamp] | pd.DatetimeIndex,
    prices_pivot: pd.DataFrame,
    pit_membership: dict[pd.Timestamp, list[str]],
    outstanding_shares: pd.Series,
    vn30_index: pd.Series,
    fixed_confidence: float = 0.5,
    return_weights_history: bool = False,
    risk_free_rate: float = RISK_FREE_RATE,
) -> pd.DataFrame | tuple[pd.DataFrame, dict[str, dict[pd.Timestamp, pd.Series]]]:
    """Run quarterly endpoint returns from one rebalance date to the next.

    Intervals with insufficient shared optimizer inputs are skipped. Returns
    use the first and last processed price rows in each interval.
    """
    dates = pd.DatetimeIndex(rebalance_dates).sort_values().unique()
    if len(dates) < 2:
        raise ValueError("Backtest requires at least two rebalance dates")

    strategies = ["equal", "market_cap", "markowitz", "black_litterman"]
    portfolio_values = {strategy: [1.0] for strategy in strategies}
    weights_history: dict[str, dict[pd.Timestamp, pd.Series]] = {strategy: {} for strategy in strategies}
    dates_log = [dates[0]]
    previous_weights: dict[str, pd.Series | None] = {strategy: None for strategy in strategies}

    for current_date, next_date in zip(dates[:-1], dates[1:]):
        weights_today = compute_weights_at_date(
            current_date,
            prices_pivot,
            pit_membership,
            outstanding_shares,
            vn30_index,
            fixed_confidence=fixed_confidence,
            risk_free_rate=risk_free_rate,
        )
        if weights_today is None:
            print(f"Skipping {current_date.date()}: insufficient data for optimizer universe")
            continue

        period_prices = prices_pivot.loc[(prices_pivot.index >= current_date) & (prices_pivot.index <= next_date)]
        if period_prices.empty:
            print(f"Skipping {current_date.date()}: no realized prices before {next_date.date()}")
            continue
        period_returns = period_prices.iloc[-1].div(period_prices.iloc[0]).sub(1)

        for strategy, weights in weights_today.items():
            weights_history[strategy][current_date] = weights
            gross_return = float((weights * period_returns.reindex(weights.index).fillna(0)).sum())
            cost = compute_transaction_cost(previous_weights[strategy], weights)
            portfolio_values[strategy].append(portfolio_values[strategy][-1] * (1 + gross_return) * (1 - cost))
            previous_weights[strategy] = weights
        dates_log.append(next_date)

    results = pd.DataFrame(portfolio_values, index=dates_log)
    if return_weights_history:
        return results, weights_history
    return results

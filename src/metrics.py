"""Reusable portfolio performance, concentration, turnover and robustness metrics."""

from __future__ import annotations

import numpy as np
import pandas as pd

from src.config import RISK_FREE_RATE


def _normalize_partial_period(
    returns: pd.Series,
    durations_years: np.ndarray,
) -> pd.Series:
    """Convert a short final return to the typical full-period horizon."""
    if len(returns) < 2 or len(durations_years) != len(returns):
        return returns
    typical = float(np.median(durations_years[:-1]))
    final = float(durations_years[-1])
    if typical <= 0 or final <= 0 or final >= typical * 0.9:
        return returns
    adjusted = returns.copy()
    growth = max(0.0, 1.0 + float(adjusted.iloc[-1]))
    adjusted.iloc[-1] = growth ** (typical / final) - 1.0
    return adjusted


def _metric_returns_and_years(
    cumulative: pd.Series,
    periods_per_year: int,
) -> tuple[pd.Series, float]:
    returns = cumulative.pct_change(fill_method=None).dropna().astype(float)
    years = len(returns) / periods_per_year if periods_per_year > 0 else np.nan
    if not isinstance(cumulative.index, pd.DatetimeIndex) or not cumulative.index.is_unique or returns.empty:
        return returns, years

    positions = cumulative.index.get_indexer(returns.index)
    positions = positions[positions > 0]
    if len(positions) != len(returns):
        return returns, years
    durations = np.asarray(
        [
            (cumulative.index[position] - cumulative.index[position - 1]).total_seconds()
            / (365.25 * 24 * 60 * 60)
            for position in positions
        ],
        dtype=float,
    )
    if len(durations) > 1 and durations[-1] < float(np.median(durations[:-1])) * 0.9:
        years = float(durations.sum())
        returns = _normalize_partial_period(returns, durations)
    return returns, years


def compute_drawdown_series(cumulative: pd.Series) -> pd.Series:
    if cumulative.empty:
        return cumulative.astype(float)
    peak = cumulative.cummax()
    return (cumulative - peak) / peak


def compute_full_metrics(
    cumulative: pd.Series,
    drawdowns: pd.Series | None = None,
    periods_per_year: int = 4,
    risk_free_rate: float = RISK_FREE_RATE,
) -> dict[str, float]:
    if periods_per_year <= 0:
        raise ValueError("periods_per_year must be positive")
    returns, years = _metric_returns_and_years(cumulative, periods_per_year)
    if returns.empty or periods_per_year <= 0:
        return {"CAGR": np.nan, "Volatility": np.nan, "Sharpe": np.nan, "Max Drawdown": np.nan, "Calmar": np.nan}

    total_growth = cumulative.iloc[-1] / cumulative.iloc[0] if cumulative.iloc[0] > 0 else np.nan
    cagr = total_growth ** (1.0 / years) - 1.0 if years > 0 and total_growth > 0 else np.nan
    volatility = returns.std(ddof=1) * np.sqrt(periods_per_year)
    sharpe = ((returns.mean() * periods_per_year - risk_free_rate) / volatility) if volatility > 0 else np.nan
    drawdowns = compute_drawdown_series(cumulative) if drawdowns is None else drawdowns
    max_drawdown = drawdowns.min() if not drawdowns.empty else np.nan
    calmar = cagr / abs(max_drawdown) if pd.notna(max_drawdown) and max_drawdown != 0 else np.nan
    return {
        "CAGR": float(cagr),
        "Volatility": float(volatility),
        "Sharpe": float(sharpe),
        "Max Drawdown": float(max_drawdown),
        "Calmar": float(calmar),
    }


def drawdown_summary(drawdowns: pd.DataFrame) -> pd.DataFrame:
    rows: dict[str, dict[str, object]] = {}
    for strategy in drawdowns.columns:
        series = drawdowns[strategy].dropna()
        if series.empty:
            rows[strategy] = {"Max Drawdown": np.nan, "Max DD Date": pd.NaT, "Recovery Date": "No data"}
            continue
        trough = series.idxmin()
        recovery = series.loc[trough:]
        recovery = recovery[recovery >= 0]
        rows[strategy] = {
            "Max Drawdown": series.min(),
            "Max DD Date": trough,
            "Recovery Date": recovery.index[0] if not recovery.empty else "Not yet recovered",
        }
    return pd.DataFrame.from_dict(rows, orient="index")


def compute_turnover_series(weights_by_date: dict[pd.Timestamp, pd.Series]) -> pd.Series:
    dates = sorted(weights_by_date)
    values: list[float] = []
    for previous_date, current_date in zip(dates, dates[1:]):
        old = weights_by_date[previous_date]
        new = weights_by_date[current_date]
        symbols = old.index.union(new.index)
        values.append(float((new.reindex(symbols, fill_value=0) - old.reindex(symbols, fill_value=0)).abs().sum() / 2))
    return pd.Series(values, index=dates[1:], dtype=float, name="turnover")


def compute_hhi(weights: pd.Series) -> float:
    return float((weights.astype(float) ** 2).sum())


def compute_hhi_history(weights_history: dict[str, dict[pd.Timestamp, pd.Series]]) -> pd.DataFrame:
    rows: dict[pd.Timestamp, dict[str, float]] = {}
    for strategy, by_date in weights_history.items():
        for date, weights in by_date.items():
            rows.setdefault(pd.Timestamp(date), {})[strategy] = compute_hhi(weights)
    return pd.DataFrame.from_dict(rows, orient="index").sort_index()


def compute_extended_metrics(
    cumulative: pd.Series,
    periods_per_year: int = 4,
    risk_free_rate: float = RISK_FREE_RATE,
    confidence: float = 0.95,
) -> dict[str, float]:
    if periods_per_year <= 0:
        raise ValueError("periods_per_year must be positive")
    returns, _ = _metric_returns_and_years(cumulative, periods_per_year)
    # Annualize the root mean squared shortfall from the per-period target.
    # Include all periods, including those with no shortfall.
    shortfall = (returns - risk_free_rate / periods_per_year).clip(upper=0)
    downside_volatility = np.sqrt((shortfall ** 2).mean() * periods_per_year) if not returns.empty else np.nan
    annual_excess_return = returns.mean() * periods_per_year - risk_free_rate if not returns.empty else np.nan
    sortino = annual_excess_return / downside_volatility if pd.notna(downside_volatility) and downside_volatility > 0 else np.nan
    alpha = 1.0 - confidence
    var = returns.quantile(alpha) if not returns.empty else np.nan
    cvar = returns[returns <= var].mean() if pd.notna(var) and not returns.empty else np.nan
    return {"Sortino": float(sortino), f"VaR ({confidence:.0%})": float(var), f"CVaR ({confidence:.0%})": float(cvar)}


def bootstrap_sharpe_ci(
    returns: pd.Series,
    n_boot: int = 1000,
    periods_per_year: int = 4,
    risk_free_rate: float = RISK_FREE_RATE,
    seed: int = 0,
    period_start_date: pd.Timestamp | str | None = None,
) -> tuple[float, float]:
    returns = pd.Series(returns, dtype=float).dropna()
    if n_boot <= 0 or periods_per_year <= 0:
        raise ValueError("n_boot and periods_per_year must be positive")
    if len(returns) < 2:
        return (np.nan, np.nan)

    if period_start_date is not None and isinstance(returns.index, pd.DatetimeIndex):
        dates = pd.DatetimeIndex([pd.Timestamp(period_start_date)]).append(returns.index)
        durations = np.diff(dates.asi8).astype(float) / (365.25 * 24 * 60 * 60 * 1e9)
        returns = _normalize_partial_period(returns, durations)

    rng = np.random.default_rng(seed)
    samples = rng.choice(returns.to_numpy(), size=(n_boot, len(returns)), replace=True)
    means = samples.mean(axis=1) * periods_per_year
    vols = samples.std(axis=1, ddof=1) * np.sqrt(periods_per_year)
    sharpes = np.divide(
        means - risk_free_rate,
        vols,
        out=np.full(n_boot, np.nan),
        where=vols > 0,
    )
    finite = sharpes[np.isfinite(sharpes)]
    if finite.size == 0:
        return (np.nan, np.nan)
    low, high = np.percentile(finite, [2.5, 97.5])
    return float(low), float(high)


def paired_block_bootstrap(
    cumulative: pd.DataFrame,
    strategy: str = "black_litterman",
    benchmark: str = "equal",
    n_boot: int = 5000,
    block_length: int = 4,
    seed: int = 0,
    periods_per_year: int = 4,
    risk_free_rate: float = RISK_FREE_RATE,
) -> pd.DataFrame:
    """Estimate paired CAGR and Sharpe differences with circular return blocks.

    The inputs must have equally spaced, complete endpoint returns.
    """
    returns = cumulative[[strategy, benchmark]].pct_change(fill_method=None).dropna()
    n = len(returns)
    if n < 2 or n_boot < 1 or not 1 <= block_length <= n or periods_per_year < 1:
        raise ValueError("Invalid sample size, block length or bootstrap settings")
    if (returns <= -1).any().any():
        raise ValueError("Returns must exceed -100%")
    rng = np.random.default_rng(seed)
    starts = rng.integers(0, n, size=(n_boot, int(np.ceil(n / block_length))))
    indices = ((starts[..., None] + np.arange(block_length)) % n).reshape(n_boot, -1)[:, :n]
    observed = returns.to_numpy()

    def differences(sample: np.ndarray) -> np.ndarray:
        cagr = np.prod(1 + sample, axis=1) ** (periods_per_year / n) - 1
        volatility = sample.std(axis=1, ddof=1) * np.sqrt(periods_per_year)
        sharpe = np.divide(sample.mean(axis=1) * periods_per_year - risk_free_rate,
                           volatility, out=np.full_like(volatility, np.nan), where=volatility > 0)
        return np.column_stack((cagr[:, 0] - cagr[:, 1], sharpe[:, 0] - sharpe[:, 1]))

    point = differences(observed[None, ...])[0]
    samples = differences(observed[indices])
    return pd.DataFrame({"metric": ["CAGR difference", "Sharpe difference"], "estimate": point,
                         "ci_2.5%": np.nanpercentile(samples, 2.5, axis=0),
                         "ci_97.5%": np.nanpercentile(samples, 97.5, axis=0)})

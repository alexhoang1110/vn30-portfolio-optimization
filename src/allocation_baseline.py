"""Point-in-time membership and benchmark allocation helpers."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd


def get_symbols_at_latest_period(pit_membership: dict[pd.Timestamp, list[str]]) -> tuple[list[str], pd.Timestamp]:
    if not pit_membership:
        raise ValueError("Point-in-time membership is empty")
    latest_period = max(pit_membership)
    return list(pit_membership[latest_period]), latest_period


def get_symbols_at_period(
    pit_membership: dict[pd.Timestamp, list[str]], target_date: str | pd.Timestamp
) -> list[str] | None:
    """Return the basket effective on target_date, or None before coverage starts."""
    target_date = pd.Timestamp(target_date)
    periods = [date for date in pit_membership if date <= target_date]
    if not periods:
        return None
    return list(pit_membership[max(periods)])


def compute_equal_weights(symbols: list[str]) -> pd.Series:
    """Return 1/N weights; an empty investable universe is an error."""
    symbols = list(dict.fromkeys(symbols))
    if not symbols:
        raise ValueError("Cannot allocate an empty symbol list")
    return pd.Series(1.0 / len(symbols), index=symbols, dtype=float)


def get_outstanding_shares(symbols: list[str], data_path: str | Path | None = None) -> pd.Series:
    """Read a saved snapshot; this helper never makes a live API request."""
    from src.data_loader import load_outstanding_shares

    shares = load_outstanding_shares(data_path)
    return shares.reindex([str(symbol).upper() for symbol in symbols]).dropna()


def compute_market_caps(
    symbols: list[str], prices_pivot: pd.DataFrame, outstanding_shares: pd.Series
) -> pd.Series:
    """Compute caps from the latest available prices and a frozen shares snapshot."""
    return compute_market_caps_from_window(symbols, prices_pivot, outstanding_shares)


def compute_market_cap_weights(
    symbols: list[str], prices_pivot: pd.DataFrame, outstanding_shares: pd.Series
) -> pd.Series:
    caps = compute_market_caps(symbols, prices_pivot, outstanding_shares)
    if caps.empty or caps.sum() <= 0:
        raise ValueError("No positive market caps are available for the requested symbols")
    return caps / caps.sum()


def compute_market_caps_from_window(
    symbols: list[str], price_window: pd.DataFrame, outstanding_shares: pd.Series
) -> pd.Series:
    """Compute VND market caps using the last known price in a window."""
    symbols = [str(symbol).upper() for symbol in symbols if symbol in price_window.columns]
    if not symbols or price_window.empty:
        return pd.Series(dtype=float)
    latest_price_vnd = price_window[symbols].ffill(limit=5).iloc[-1] * 1000
    shares = outstanding_shares.copy()
    shares.index = shares.index.astype(str).str.upper()
    shares = pd.to_numeric(shares.reindex(symbols), errors="coerce")
    caps = latest_price_vnd.mul(shares).dropna()
    return caps[np.isfinite(caps) & (caps > 0)]

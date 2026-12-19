"""Deterministic, offline processing of the project's committed raw data."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Iterable

import numpy as np
import pandas as pd

from src.config import DEFAULT_FFILL_LIMIT


def normalise_trading_dates(values: pd.Series) -> pd.Series:
    """Convert ISO timestamps to Vietnam trading dates, including mixed snapshots."""
    # Older snapshots contain local timestamps without an offset. Treat those
    # as Vietnam time, and convert offset-aware timestamps to Vietnam time.
    aware = values.astype("string").str.strip().str.contains(r"(?:Z|[+-]\d{2}:?\d{2})$", na=False)
    dates = pd.Series(pd.NaT, index=values.index, dtype="datetime64[ns]")
    dates.loc[~aware] = pd.to_datetime(values.loc[~aware], format="mixed", errors="raise")
    zoned = pd.to_datetime(values.loc[aware], format="mixed", errors="raise", utc=True)
    dates.loc[aware] = zoned.dt.tz_convert("Asia/Ho_Chi_Minh").dt.tz_localize(None)
    return dates.dt.normalize()


def build_point_in_time_membership(
    current_symbols: Iterable[str],
    changes: pd.DataFrame,
    snapshot_date: str | pd.Timestamp,
    expected_members: int | None = 30,
) -> dict[pd.Timestamp, list[str]]:
    """Reverse dated events and validate each VN30 basket has 30 members."""
    required = {"effective_date", "action", "symbol"}
    missing = required - set(changes.columns)
    if missing:
        raise ValueError(f"Membership changes are missing columns: {sorted(missing)}")

    anchor = pd.Timestamp(snapshot_date)
    if anchor.tzinfo is not None:
        anchor = anchor.tz_convert("Asia/Ho_Chi_Minh").tz_localize(None)
    running = {str(symbol).strip().upper() for symbol in current_symbols if str(symbol).strip()}
    if not running:
        raise ValueError("Current VN30 membership snapshot is empty")
    if expected_members is not None and len(running) != expected_members:
        raise ValueError(
            f"Current-members snapshot has {len(running)} symbols; expected {expected_members}"
        )

    events = changes[["effective_date", "action", "symbol"]].copy()
    events["effective_date"] = normalise_trading_dates(events["effective_date"])
    events["action"] = events["action"].astype(str).str.strip().str.upper()
    events["symbol"] = events["symbol"].astype(str).str.strip().str.upper()
    invalid_actions = set(events["action"]) - {"ADD", "REMOVE", "NO_CHANGE"}
    if invalid_actions:
        raise ValueError(f"Unknown membership actions: {sorted(invalid_actions)}")
    events = events[events["action"].isin({"ADD", "REMOVE"})]
    events = events[events["symbol"].ne("")]
    if events.duplicated(["effective_date", "symbol"]).any():
        raise ValueError("Membership changes contain duplicate actions for a symbol and date")
    if (events["effective_date"] > anchor).any():
        raise ValueError("Membership changes occur after the current-members snapshot date")

    history: dict[pd.Timestamp, list[str]] = {anchor: sorted(running)}
    for effective_date, group in events.sort_values("effective_date", ascending=False).groupby(
        "effective_date", sort=False
    ):
        effective_date = pd.Timestamp(effective_date)
        history[effective_date] = sorted(running)
        for row in group.itertuples(index=False):
            symbol = row.symbol
            if row.action == "ADD":
                if symbol not in running:
                    raise ValueError(
                        f"Cannot reverse ADD {symbol} on {effective_date.date()}: "
                        "the symbol is absent from the later basket"
                    )
                running.remove(symbol)
            else:
                if symbol in running:
                    raise ValueError(
                        f"Cannot reverse REMOVE {symbol} on {effective_date.date()}: "
                        "the symbol is already in the later basket"
                    )
                running.add(symbol)
        if expected_members is not None and len(running) != expected_members:
            raise ValueError(
                f"Reconstructed VN30 basket before {effective_date.date()} has {len(running)} symbols; "
                f"expected {expected_members}"
            )

    return dict(sorted(history.items()))


def clean_price_history(raw_prices: pd.DataFrame, ffill_limit: int = DEFAULT_FFILL_LIMIT) -> tuple[pd.DataFrame, pd.Series]:
    """Pivot raw OHLCV rows into a cleaned close-price panel and log returns."""
    required = {"time", "symbol", "close"}
    missing = required - set(raw_prices.columns)
    if missing:
        raise ValueError(f"Raw price data are missing columns: {sorted(missing)}")
    if raw_prices.empty:
        raise ValueError("Raw price data are empty")

    frame = raw_prices[["time", "symbol", "close"]].copy()
    frame["time"] = normalise_trading_dates(frame["time"])
    frame["symbol"] = frame["symbol"].astype(str).str.strip().str.upper()
    frame["close"] = pd.to_numeric(frame["close"], errors="raise")
    if frame.duplicated(["time", "symbol"]).any():
        raise ValueError("Raw price data contain duplicate time/symbol rows")

    prices = frame.pivot(index="time", columns="symbol", values="close").sort_index()
    prices.columns.name = None
    prices = prices.ffill(limit=ffill_limit)
    log_returns = np.log(prices / prices.shift(1)).dropna(how="all")
    return prices, log_returns


def clean_index_history(raw_index: pd.DataFrame, ffill_limit: int = DEFAULT_FFILL_LIMIT) -> pd.DataFrame:
    """Clean the VN30 index close series using the same short-gap fill rule."""
    required = {"time", "close"}
    missing = required - set(raw_index.columns)
    if missing:
        raise ValueError(f"Raw index data are missing columns: {sorted(missing)}")
    if raw_index.empty:
        raise ValueError("Raw VN30 index data are empty")

    index = raw_index[["time", "close"]].copy()
    index["time"] = normalise_trading_dates(index["time"])
    index["close"] = pd.to_numeric(index["close"], errors="raise")
    if index["time"].duplicated().any():
        raise ValueError("Raw VN30 index data contain duplicate dates")
    result = index.set_index("time").sort_index().rename(columns={"close": "VN30_Index"})
    return result.ffill(limit=ffill_limit)


def _atomic_csv(frame: pd.DataFrame, destination: Path, index: bool = True, index_label: str = "time") -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(destination.name + ".tmp")
    try:
        frame.to_csv(temporary, index=index, index_label=index_label)
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)


def process_raw_data(
    raw_dir: str | Path,
    processed_dir: str | Path,
    ffill_limit: int = DEFAULT_FFILL_LIMIT,
    expected_members: int | None = 30,
) -> dict[str, object]:
    """Build processed CSV/JSON artifacts from raw files without network access."""
    raw_dir = Path(raw_dir)
    processed_dir = Path(processed_dir)
    raw_prices = pd.read_csv(raw_dir / "vn30_all_prices_raw.csv")
    raw_index = pd.read_csv(raw_dir / "vn30_index_raw.csv")
    changes = pd.read_csv(raw_dir / "vn30_membership_changes.csv")
    current = pd.read_csv(raw_dir / "vn30_current_members.csv", parse_dates=["snapshot_date"])

    if not {"snapshot_date", "symbol"}.issubset(current.columns):
        raise ValueError("Current members input must have snapshot_date and symbol columns")
    snapshot_date = current["snapshot_date"].max()
    latest_price_date = normalise_trading_dates(raw_prices["time"]).max().normalize()
    if snapshot_date < latest_price_date:
        raise ValueError(
            f"Current-members snapshot ({snapshot_date.date()}) is older than raw prices "
            f"({latest_price_date.date()}); update the local membership anchor after reviewing intervening events."
        )
    reviewed_through = snapshot_date
    if "membership_reviewed_through" in current.columns:
        reviewed_through = pd.to_datetime(current["membership_reviewed_through"], errors="raise").max()
        if pd.notna(reviewed_through) and reviewed_through < snapshot_date:
            raise ValueError(
                "The current-members snapshot is newer than the date through which membership events were reviewed. "
                "Update vn30_membership_changes.csv or refresh the snapshot with a reviewed-through date."
            )
    current_symbols = current.loc[current["snapshot_date"].eq(snapshot_date), "symbol"].tolist()
    membership = build_point_in_time_membership(
        current_symbols, changes, snapshot_date, expected_members=expected_members
    )
    prices, log_returns = clean_price_history(raw_prices, ffill_limit)
    index = clean_index_history(raw_index, ffill_limit)

    _atomic_csv(prices, processed_dir / "vn30_prices_processed.csv")
    _atomic_csv(log_returns, processed_dir / "vn30_log_returns_processed.csv")
    _atomic_csv(index, processed_dir / "vn30_index_processed.csv")
    processed_dir.mkdir(parents=True, exist_ok=True)
    membership_path = processed_dir / "vn30_membership_point_in_time.json"
    temporary = membership_path.with_name(membership_path.name + ".tmp")
    try:
        with temporary.open("w", encoding="utf-8") as stream:
            json.dump({str(date.date()): symbols for date, symbols in membership.items()}, stream, indent=2)
            stream.write("\n")
        os.replace(temporary, membership_path)
    finally:
        temporary.unlink(missing_ok=True)

    coverage = {
        "price_start": prices.index.min().date().isoformat(),
        "price_end": prices.index.max().date().isoformat(),
        "index_end": index.index.max().date().isoformat(),
        "membership_snapshot_date": snapshot_date.date().isoformat(),
        "membership_reviewed_through": reviewed_through.date().isoformat() if pd.notna(reviewed_through) else snapshot_date.date().isoformat(),
    }
    coverage_path = processed_dir / "vn30_data_coverage.json"
    temporary = coverage_path.with_name(coverage_path.name + ".tmp")
    try:
        temporary.write_text(json.dumps(coverage, indent=2) + "\n", encoding="utf-8")
        os.replace(temporary, coverage_path)
    finally:
        temporary.unlink(missing_ok=True)

    returns = log_returns.abs().gt(0.3).sum().loc[lambda counts: counts.gt(0)]
    missing_before = raw_prices.pivot(index="time", columns="symbol", values="close").isna().mean()
    return {
        "price_rows": len(prices),
        "symbols": len(prices.columns),
        "membership_snapshots": len(membership),
        "anchor_date": snapshot_date.date().isoformat(),
        "coverage": coverage,
        "symbols_with_large_daily_log_returns": returns.to_dict(),
        "symbols_with_missing_raw_prices": int(missing_before.gt(0).sum()),
        "processed_dir": str(processed_dir.resolve()),
    }

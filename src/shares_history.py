"""Point-in-time outstanding-share records for offline research."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from pathlib import Path

import numpy as np
import pandas as pd

SHARE_COLUMNS = ["symbol", "effective_date", "available_date", "outstanding_shares", "source"]
EVENT_COLUMNS = ["symbol", "effective_date", "available_date", "action", "value", "source"]


def derive_share_history(events: pd.DataFrame) -> pd.DataFrame:
    """Calculate share counts from verified SET, ADD and MULTIPLY events."""
    missing = set(EVENT_COLUMNS) - set(events.columns)
    if missing or events.empty:
        raise ValueError(f"Share events are empty or missing columns: {sorted(missing)}")
    events = events[EVENT_COLUMNS].copy()
    for column in ("symbol", "action", "source"):
        events[column] = events[column].astype("string").str.strip()
        if events[column].isna().any() or events[column].eq("").any():
            raise ValueError(f"Share events have an empty {column}")
    events["symbol"] = events["symbol"].str.upper()
    events["action"] = events["action"].str.upper()
    if not events["action"].isin(["SET", "ADD", "MULTIPLY"]).all():
        raise ValueError("Share event action must be SET, ADD or MULTIPLY")
    for column in ("effective_date", "available_date"):
        events[column] = pd.to_datetime(events[column], format="%Y-%m-%d", errors="raise")
        if events[column].isna().any():
            raise ValueError(f"Share events have an empty {column}")
    if events.duplicated(["symbol", "effective_date"]).any():
        raise ValueError("Combine events for the same symbol and effective date before deriving counts")

    rows = []
    for symbol, group in events.sort_values(["symbol", "effective_date"]).groupby("symbol"):
        count = None
        known_date = None
        sources: list[str] = []
        for row in group.itertuples(index=False):
            try:
                value = Decimal(str(row.value))
            except InvalidOperation as error:
                raise ValueError(f"Invalid event value for {symbol}") from error
            if not value.is_finite():
                raise ValueError(f"Invalid event value for {symbol}")
            if row.action == "SET":
                count, known_date, sources = value, row.available_date, [row.source]
            else:
                if count is None:
                    raise ValueError(f"The first event for {symbol} must be SET")
                count = count + value if row.action == "ADD" else count * value
                known_date = max(known_date, row.available_date)
                sources.append(row.source)
            if count <= 0 or count != count.to_integral_value():
                raise ValueError(f"Event for {symbol} must produce a positive whole share count")
            rows.append({"symbol": symbol, "effective_date": row.effective_date,
                         "available_date": known_date, "outstanding_shares": int(count),
                         "source": " | ".join(sources)})
    return validate_share_history(pd.DataFrame(rows, columns=SHARE_COLUMNS))


def validate_share_history(frame: pd.DataFrame) -> pd.DataFrame:
    """Validate dated, sourced share-count observations without filling gaps."""
    missing = set(SHARE_COLUMNS) - set(frame.columns)
    if missing:
        raise ValueError(f"Share history is missing columns: {sorted(missing)}")
    if frame.empty:
        raise ValueError("Share history is empty. Add verified, dated records before running a point-in-time backtest.")
    result = frame[SHARE_COLUMNS].copy()
    for column in ("symbol", "source"):
        result[column] = result[column].astype("string").str.strip()
        if result[column].isna().any() or result[column].eq("").any():
            raise ValueError(f"Share history has an empty {column}")
    result["symbol"] = result["symbol"].str.upper()
    for column in ("effective_date", "available_date"):
        result[column] = pd.to_datetime(result[column], format="%Y-%m-%d", errors="raise").dt.normalize()
        if result[column].isna().any():
            raise ValueError(f"Share history has an empty {column}")
    counts = pd.to_numeric(result["outstanding_shares"], errors="raise")
    if not (np.isfinite(counts) & counts.gt(0) & counts.eq(np.floor(counts))).all():
        raise ValueError("Outstanding shares must be positive whole numbers")
    result["outstanding_shares"] = counts
    if result.duplicated(["symbol", "effective_date", "available_date"]).any():
        raise ValueError("Duplicate symbol/effective_date/available_date in share history")
    return result.sort_values(["symbol", "effective_date", "available_date"]).reset_index(drop=True)


def load_share_history(path: str | Path) -> pd.DataFrame:
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"Share history is missing: {path}. Supply verified records or explicitly use --shares-mode snapshot.")
    return validate_share_history(pd.read_csv(path))


def share_records_as_of(history: pd.DataFrame, rebalance_date: str | pd.Timestamp) -> pd.DataFrame:
    """Select the latest effective record known before the rebalance day.

    A revision published later becomes visible only after its available date.
    Day-level dates use a conservative strict cutoff for both fields.
    """
    cutoff = pd.Timestamp(rebalance_date).normalize()
    known = history.loc[(history["effective_date"] < cutoff) & (history["available_date"] < cutoff)]
    return (known.sort_values(["symbol", "effective_date", "available_date"])
            .drop_duplicates("symbol", keep="last").set_index("symbol"))


def shares_for_rebalance(shares: pd.Series | pd.DataFrame, rebalance_date: str | pd.Timestamp) -> pd.Series:
    """Resolve historical records, or accept an explicitly requested legacy snapshot."""
    if isinstance(shares, pd.Series):
        return shares
    return share_records_as_of(shares, rebalance_date)["outstanding_shares"]


def build_share_panel(
    history: pd.DataFrame, dates: pd.DatetimeIndex, symbols_by_date: dict[pd.Timestamp, list[str]]
) -> pd.DataFrame:
    """Materialize records and explicit gaps for each historical basket."""
    panels = []
    for date in dates:
        symbols = symbols_by_date.get(date, [])
        records = share_records_as_of(history, date).reindex(symbols).rename_axis("symbol").reset_index()
        records["coverage_status"] = np.where(records["outstanding_shares"].notna(), "available", "missing")
        records.insert(0, "rebalance_date", date)
        panels.append(records)
    if not panels:
        return pd.DataFrame(columns=["rebalance_date", *SHARE_COLUMNS, "coverage_status"])
    return pd.concat(panels, ignore_index=True)

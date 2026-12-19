"""Load frozen pipeline inputs and fetch source snapshots on explicit request."""

from __future__ import annotations

import json
import os
import warnings
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd

from src.config import STUDY_END_DATE
from src.data_pipeline import normalise_trading_dates
from src.shares_history import load_share_history

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _resolve(path: str | Path | None, default: Path) -> Path:
    candidate = default if path is None else Path(path)
    return candidate if candidate.is_absolute() else PROJECT_ROOT / candidate


def load_week1_outputs(data_dir: str | Path | None = None) -> dict[str, object]:
    """Load processed prices, returns, index and point-in-time membership."""
    data_dir = _resolve(data_dir, PROJECT_ROOT / "data" / "processed")
    prices = pd.read_csv(data_dir / "vn30_prices_processed.csv", index_col=0, parse_dates=True)
    log_returns = pd.read_csv(data_dir / "vn30_log_returns_processed.csv", index_col=0, parse_dates=True)
    index = pd.read_csv(data_dir / "vn30_index_processed.csv", index_col=0, parse_dates=True).squeeze("columns")
    with (data_dir / "vn30_membership_point_in_time.json").open(encoding="utf-8") as stream:
        raw_membership = json.load(stream)
    coverage_path = data_dir / "vn30_data_coverage.json"
    if not coverage_path.exists():
        raise FileNotFoundError(f"Missing {coverage_path}. Run python -m scripts.build_data offline first.")
    with coverage_path.open(encoding="utf-8") as stream:
        coverage = json.load(stream)
    membership = {pd.Timestamp(date): symbols for date, symbols in raw_membership.items()}
    return {
        "prices_pivot": prices,
        "log_returns": log_returns,
        "pit_membership": membership,
        "vn30_index": index,
        "coverage": coverage,
    }


def research_end_date(data: dict[str, Any]) -> pd.Timestamp:
    """Return the last date covered by the study and saved inputs."""
    coverage = data["coverage"]
    return min(pd.Timestamp(STUDY_END_DATE), data["prices_pivot"].index.max(), data["vn30_index"].index.max(),
               pd.Timestamp(coverage["price_end"]), pd.Timestamp(coverage["index_end"]),
               pd.Timestamp(coverage["membership_reviewed_through"]))


def validate_research_window(data: dict[str, Any], start: str | pd.Timestamp, end: str | pd.Timestamp) -> None:
    """Reject windows beyond the study or saved, reviewed inputs."""
    start, end = pd.Timestamp(start).normalize(), pd.Timestamp(end).normalize()
    coverage = data["coverage"]
    earliest = max(pd.Timestamp(coverage["price_start"]), min(data["pit_membership"]))
    latest = research_end_date(data)
    if start < earliest or end > latest or end < start:
        raise ValueError(f"Requested window {start.date()} to {end.date()} is outside saved, reviewed coverage "
                         f"{earliest.date()} to {latest.date()}. Refresh inputs and review membership first.")


def load_outstanding_shares(path: str | Path | None = None) -> pd.Series:
    """Load the versioned outstanding-share snapshot; never call an API here."""
    path = _resolve(path, PROJECT_ROOT / "data" / "raw" / "vn30_outstanding_shares.csv")
    if not path.exists():
        raise FileNotFoundError(
            f"Outstanding-share snapshot is missing: {path}. "
            "Run `python -m scripts.build_data --download-shares-only` after configuring the FHSC source key."
        )
    frame = pd.read_csv(path)
    required = {"symbol", "outstanding_shares", "snapshot_date"}
    missing = required - set(frame.columns)
    if missing:
        raise ValueError(f"Outstanding-share snapshot is missing columns: {sorted(missing)}")
    frame["symbol"] = frame["symbol"].astype(str).str.strip().str.upper()
    frame["outstanding_shares"] = pd.to_numeric(frame["outstanding_shares"], errors="coerce")
    frame["snapshot_date"] = pd.to_datetime(frame["snapshot_date"], errors="raise")
    frame = frame.dropna(subset=["symbol", "outstanding_shares", "snapshot_date"])
    frame = frame[frame["outstanding_shares"] > 0].sort_values("snapshot_date")
    return frame.drop_duplicates("symbol", keep="last").set_index("symbol")["outstanding_shares"]


def load_research_shares(mode: str = "history", history_path: str | Path | None = None) -> pd.DataFrame | pd.Series:
    """Load historical records by default; legacy snapshots require explicit opt-in."""
    if mode == "history":
        path = _resolve(history_path, PROJECT_ROOT / "data" / "raw" / "vn30_outstanding_shares_history.csv")
        return load_share_history(path)
    if mode == "snapshot":
        warnings.warn("Using a single share snapshot introduces look-ahead bias in historical results.", stacklevel=2)
        return load_outstanding_shares()
    raise ValueError(f"Unknown shares mode: {mode}")


def _atomic_csv(frame: pd.DataFrame, path: Path, index: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    try:
        frame.to_csv(temporary, index=index)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _atomic_json(payload: dict[str, object], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    try:
        with temporary.open("w", encoding="utf-8") as stream:
            json.dump(payload, stream, indent=2, ensure_ascii=False)
            stream.write("\n")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _get_universe_symbols(raw_dir: Path, current_symbols: list[str] | None = None) -> list[str]:
    """Return the union of the saved current basket and historical members."""
    current_path = raw_dir / "vn30_current_members.csv"
    if current_symbols is None:
        current_frame = pd.read_csv(current_path)
        current_symbols = current_frame["symbol"].dropna().astype(str).str.upper().str.strip().tolist()
    changes = pd.read_csv(raw_dir / "vn30_membership_changes.csv")
    actions = changes["action"].astype(str).str.strip().str.upper()
    historical_symbols = (
        changes.loc[actions.isin(["ADD", "REMOVE"]) & changes["symbol"].notna(), "symbol"]
        .astype(str).str.upper().str.strip().tolist()
    )
    return sorted(set(current_symbols) | set(historical_symbols))


def _fetch_share_rows(
    reference: Any, symbols: list[str], snapshot_date: str, source: str
) -> tuple[list[dict[str, object]], list[str]]:
    share_rows: list[dict[str, object]] = []
    missing_share_symbols: list[str] = []
    for symbol in symbols:
        try:
            listing = reference.company(symbol).listing()
        except Exception:
            missing_share_symbols.append(symbol)
            continue
        if listing is None or listing.empty or "outstanding_shares" not in listing.columns:
            missing_share_symbols.append(symbol)
            continue
        value = pd.to_numeric(listing["outstanding_shares"], errors="coerce").dropna()
        if value.empty or value.iloc[0] <= 0:
            missing_share_symbols.append(symbol)
            continue
        share_rows.append(
            {
                "symbol": symbol,
                "outstanding_shares": int(value.iloc[0]),
                "snapshot_date": snapshot_date,
                "source": source,
            }
        )
    return share_rows, missing_share_symbols


def download_outstanding_shares_snapshot(
    raw_dir: str | Path | None = None,
    shares_source: str = "fhsc",
) -> dict[str, object]:
    """Fetch only a dated share-count snapshot, leaving market data untouched."""
    raw_dir = _resolve(raw_dir, PROJECT_ROOT / "data" / "raw")
    try:
        from vnstock import Reference
    except ImportError as error:
        raise RuntimeError("Install the pinned vnstock 6 dependencies from requirements.txt first") from error

    symbols = _get_universe_symbols(raw_dir)
    snapshot_date = datetime.now(ZoneInfo("Asia/Ho_Chi_Minh")).date().isoformat()
    reference = Reference(shares_source)
    share_rows, missing_share_symbols = _fetch_share_rows(reference, symbols, snapshot_date, shares_source)
    if not share_rows:
        raise RuntimeError("The selected shares source returned no outstanding-share rows")

    snapshot_path = raw_dir / "vn30_outstanding_shares.csv"
    _atomic_csv(pd.DataFrame(share_rows), snapshot_path)
    return {
        "symbols_requested": len(symbols),
        "share_rows": len(share_rows),
        "symbols_without_share_snapshot": missing_share_symbols,
        "snapshot_date": snapshot_date,
        "shares_source": shares_source,
        "snapshot": str(snapshot_path.resolve()),
    }


def download_vnstock_data(
    raw_dir: str | Path | None = None,
    start_date: str = "2019-01-01",
    end_date: str | None = None,
    market_source: str = "dnse",
    shares_source: str = "fhsc",
    update_latest: bool = False,
    keep_shares: bool = False,
    use_saved_prices_for: list[str] | None = None,
) -> dict[str, object]:
    """Fetch raw VN30 inputs with vnstock 6; credentials stay in env/keyring.

    Membership is always read from the manually reviewed local files.
    Updating through today requires a local anchor reviewed through today.
    """
    raw_dir = _resolve(raw_dir, PROJECT_ROOT / "data" / "raw")
    current_path = raw_dir / "vn30_current_members.csv"
    downloaded_at = datetime.now(ZoneInfo("Asia/Ho_Chi_Minh"))
    today = downloaded_at.date().isoformat()
    if update_latest and end_date is not None:
        raise ValueError("Choose either update_latest or end_date")
    current_frame = pd.read_csv(current_path)
    required = {"snapshot_date", "membership_reviewed_through", "symbol"}
    if not required.issubset(current_frame.columns) or current_frame.empty:
        raise ValueError("The local members file needs snapshot_date, membership_reviewed_through and symbol")
    snapshots = pd.to_datetime(current_frame["snapshot_date"], errors="raise").dt.normalize()
    reviewed = pd.to_datetime(current_frame["membership_reviewed_through"], errors="raise").dt.normalize()
    if snapshots.isna().any() or reviewed.isna().any() or snapshots.nunique() != 1 or reviewed.nunique() != 1:
        raise ValueError("The local members file must have one complete snapshot and review date")
    snapshot_date = snapshots.iloc[0].date().isoformat()
    reviewed_through = reviewed.iloc[0].date().isoformat()
    end_date = today if update_latest else (end_date or snapshot_date)
    if not pd.Timestamp(start_date) <= pd.Timestamp(end_date) <= pd.Timestamp(today):
        raise ValueError("Price dates must satisfy start_date <= end_date <= today")
    if snapshot_date > today or reviewed_through > today:
        raise ValueError("Membership snapshot and review dates cannot be in the future")
    if reviewed_through < snapshot_date or end_date > reviewed_through:
        raise ValueError("Update the local VN30 members and changes, then review through the requested end date")
    if keep_shares:
        shares_path = raw_dir / "vn30_outstanding_shares.csv"
        shares_frame = pd.read_csv(shares_path)
        if not {"symbol", "outstanding_shares", "snapshot_date", "source"}.issubset(shares_frame.columns) or shares_frame.empty:
            raise ValueError("--keep-shares requires a valid saved share snapshot")

    try:
        from vnstock import Market, Reference
    except ImportError as error:
        raise RuntimeError("Install the pinned vnstock 6 dependencies from requirements.txt first") from error

    current_symbols = sorted(set(current_frame["symbol"].dropna().astype(str).str.upper().str.strip()))
    symbols = _get_universe_symbols(raw_dir, current_symbols)
    saved_symbols = {symbol.strip().upper() for symbol in (use_saved_prices_for or [])}
    if saved_symbols - set(symbols):
        raise ValueError(f"Saved-price symbols are outside the VN30 universe: {sorted(saved_symbols - set(symbols))}")
    saved_prices: dict[str, pd.DataFrame] = {}
    saved_price_metadata: dict[str, dict[str, object]] = {}
    if saved_symbols:
        previous = pd.read_csv(raw_dir / "vn30_all_prices_raw.csv")
        if not {"time", "symbol", "close"}.issubset(previous.columns):
            raise ValueError("The saved raw price file needs time, symbol and close columns")
        dates = normalise_trading_dates(previous["time"]).dt.date.astype(str)
        previous = previous.loc[dates.between(start_date, end_date)].copy()
        previous["symbol"] = previous["symbol"].astype(str).str.strip().str.upper()
        for symbol in sorted(saved_symbols):
            rows = previous.loc[previous["symbol"].eq(symbol)].copy()
            if rows.empty:
                raise ValueError(f"No saved {symbol} prices in the requested date range")
            saved_prices[symbol] = rows
            saved_price_metadata[symbol] = {
                "source": "previous raw snapshot",
                "rows": len(rows),
                "first_date": str(rows["time"].min())[:10],
                "last_date": str(rows["time"].max())[:10],
            }
    market = Market(market_source)
    price_frames: list[pd.DataFrame] = []
    missing_price_symbols: list[str] = []
    for symbol in symbols:
        if symbol in saved_prices:
            price_frames.append(saved_prices[symbol])
            continue
        try:
            frame = market.equity(symbol).ohlcv(start=start_date, end=end_date, interval="1D")
        except ValueError as error:
            raise RuntimeError(f"Could not fetch {market_source} equity {symbol}: {error}") from error
        if frame is None or frame.empty:
            missing_price_symbols.append(symbol)
            continue
        frame = frame.copy()
        frame["symbol"] = symbol
        price_frames.append(frame)
    if not price_frames:
        raise RuntimeError("The VNstock source returned no stock price rows; existing raw files were left untouched")
    raw_prices = pd.concat(price_frames, ignore_index=True)

    try:
        raw_index = market.index("VN30").ohlcv(start=start_date, end=end_date, interval="1D")
    except ValueError as error:
        raise RuntimeError(f"Could not fetch {market_source} index VN30: {error}") from error
    if raw_index is None or raw_index.empty:
        raise RuntimeError("The VNstock source returned no VN30 index rows; existing raw files were left untouched")

    if keep_shares:
        share_rows = shares_frame.to_dict("records")
        missing_share_symbols = sorted(set(symbols) - set(shares_frame["symbol"].astype(str).str.upper().str.strip()))
        shares_date = ",".join(sorted(pd.to_datetime(shares_frame["snapshot_date"], errors="raise").dt.date.astype(str).unique()))
        recorded_shares_source = ",".join(sorted(shares_frame["source"].astype(str).unique()))
    else:
        reference = Reference(shares_source)
        shares_date = today
        recorded_shares_source = shares_source
        share_rows, missing_share_symbols = _fetch_share_rows(reference, symbols, shares_date, shares_source)

    if not share_rows:
        raise RuntimeError(
            "The selected shares source returned no outstanding-share rows; existing raw files were left untouched"
        )

    _atomic_csv(raw_prices, raw_dir / "vn30_all_prices_raw.csv")
    _atomic_csv(raw_index, raw_dir / "vn30_index_raw.csv")
    if not keep_shares:
        _atomic_csv(pd.DataFrame(share_rows), raw_dir / "vn30_outstanding_shares.csv")

    manifest = {
        "schema_version": 1,
        "downloaded_at": downloaded_at.isoformat(timespec="seconds"),
        "price_start_date": start_date,
        "price_end_date": end_date,
        "market_source": market_source,
        "saved_price_fallbacks": saved_price_metadata,
        "shares_source": recorded_shares_source,
        "membership_source": "local reviewed snapshot",
        "membership_snapshot_date": pd.to_datetime(current_frame["snapshot_date"]).max().date().isoformat(),
        "membership_reviewed_through": (
            pd.to_datetime(current_frame["membership_reviewed_through"]).max().date().isoformat()
            if "membership_reviewed_through" in current_frame.columns
            else None
        ),
        "shares_snapshot_date": shares_date,
        "shares_snapshot_preserved": keep_shares,
        "symbols_requested": len(symbols),
        "symbols_without_price_rows": missing_price_symbols,
        "symbols_without_share_snapshot": missing_share_symbols,
        "price_rows": len(raw_prices),
        "index_rows": len(raw_index),
        "share_rows": len(share_rows),
    }
    _atomic_json(manifest, raw_dir / "vn30_download_manifest.json")

    return {
        "symbols_requested": len(symbols),
        "symbols_without_price_rows": missing_price_symbols,
        "symbols_without_share_snapshot": missing_share_symbols,
        "price_rows": len(raw_prices),
        "snapshot_date": shares_date,
        "market_source": market_source,
        "saved_price_fallbacks": saved_price_metadata,
        "shares_source": recorded_shares_source,
        "manifest": str((raw_dir / "vn30_download_manifest.json").resolve()),
    }

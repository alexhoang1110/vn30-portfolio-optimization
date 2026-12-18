"""Load frozen pipeline inputs and fetch source snapshots on explicit request."""

from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd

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
    membership = {pd.Timestamp(date): symbols for date, symbols in raw_membership.items()}
    return {
        "prices_pivot": prices,
        "log_returns": log_returns,
        "pit_membership": membership,
        "vn30_index": index,
    }


def load_outstanding_shares(path: str | Path | None = None) -> pd.Series:
    """Load the versioned outstanding-share snapshot; never call an API here."""
    path = _resolve(path, PROJECT_ROOT / "data" / "raw" / "vn30_outstanding_shares.csv")
    if not path.exists():
        raise FileNotFoundError(
            f"Outstanding-share snapshot is missing: {path}. "
            "Run `python -m scripts.build_data --download` after configuring the SSI/FHSC source keys."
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
    historical_symbols = (
        changes.loc[changes["symbol"].notna(), "symbol"].astype(str).str.upper().str.strip().tolist()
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
    market_source: str = "ssi",
    shares_source: str = "fhsc",
    refresh_membership: bool = False,
    membership_reviewed_through: str | None = None,
) -> dict[str, object]:
    """Fetch raw VN30 inputs with vnstock 6; credentials stay in env/keyring.

    Historical membership changes remain a reviewed project input. Refreshing
    the current basket therefore requires the caller to state the date through
    which those events were checked.
    """
    raw_dir = _resolve(raw_dir, PROJECT_ROOT / "data" / "raw")
    current_path = raw_dir / "vn30_current_members.csv"
    downloaded_at = datetime.now(ZoneInfo("Asia/Ho_Chi_Minh"))
    today = downloaded_at.date().isoformat()
    if end_date is None:
        if refresh_membership:
            end_date = today
        else:
            existing_snapshot = pd.read_csv(current_path, parse_dates=["snapshot_date"])["snapshot_date"].max()
            end_date = pd.Timestamp(existing_snapshot).date().isoformat()
    elif not refresh_membership:
        existing_snapshot = pd.read_csv(current_path, parse_dates=["snapshot_date"])["snapshot_date"].max()
        if pd.Timestamp(end_date).normalize() > pd.Timestamp(existing_snapshot).normalize():
            raise ValueError("Refresh and review current VN30 membership before downloading prices past its snapshot date")
    if refresh_membership and not membership_reviewed_through:
        raise ValueError(
            "Pass --membership-reviewed-through when refreshing the current basket, "
            "after reviewing membership changes through that date."
        )
    if refresh_membership and pd.Timestamp(membership_reviewed_through).date().isoformat() != today:
        raise ValueError(
            "Membership events must be reviewed through the current-members snapshot date; "
            "future review dates are not valid."
        )

    try:
        from vnstock import Market, Reference
    except ImportError as error:
        raise RuntimeError("Install the pinned vnstock 6 dependencies from requirements.txt first") from error

    changes = pd.read_csv(raw_dir / "vn30_membership_changes.csv")
    if refresh_membership:
        members = Reference("ssi").index("VN30").members()
        member_column = next((c for c in members.columns if c.lower() in {"symbol", "ticker"}), None)
        if member_column is None:
            raise ValueError(f"SSI VN30 members response has no symbol column: {list(members.columns)}")
        current_symbols = sorted(set(members[member_column].dropna().astype(str).str.upper().str.strip()))
        current_frame = pd.DataFrame(
            {
                "snapshot_date": today,
                "effective_from": today,
                "membership_reviewed_through": membership_reviewed_through,
                "symbol": current_symbols,
                "source": f"vnstock Reference(ssi), captured {today}",
            }
        )
    else:
        current_frame = pd.read_csv(current_path)
        current_symbols = sorted(set(current_frame["symbol"].dropna().astype(str).str.upper().str.strip()))

    symbols = sorted(
        set(current_symbols)
        | set(changes.loc[changes["symbol"].notna(), "symbol"].astype(str).str.upper().str.strip())
    )
    market = Market(market_source)
    price_frames: list[pd.DataFrame] = []
    missing_price_symbols: list[str] = []
    for symbol in symbols:
        frame = market.equity(symbol).ohlcv(start=start_date, end=end_date, interval="1D")
        if frame is None or frame.empty:
            missing_price_symbols.append(symbol)
            continue
        frame = frame.copy()
        frame["symbol"] = symbol
        price_frames.append(frame)
    if not price_frames:
        raise RuntimeError("The VNstock source returned no stock price rows; existing raw files were left untouched")
    raw_prices = pd.concat(price_frames, ignore_index=True)

    raw_index = market.index("VN30").ohlcv(start=start_date, end=end_date, interval="1D")
    if raw_index is None or raw_index.empty:
        raise RuntimeError("The VNstock source returned no VN30 index rows; existing raw files were left untouched")

    reference = Reference(shares_source)
    snapshot_date = today
    share_rows, missing_share_symbols = _fetch_share_rows(reference, symbols, snapshot_date, shares_source)

    if not share_rows:
        raise RuntimeError(
            "The selected shares source returned no outstanding-share rows; existing raw files were left untouched"
        )

    _atomic_csv(raw_prices, raw_dir / "vn30_all_prices_raw.csv")
    _atomic_csv(raw_index, raw_dir / "vn30_index_raw.csv")
    _atomic_csv(pd.DataFrame(share_rows), raw_dir / "vn30_outstanding_shares.csv")
    if refresh_membership:
        _atomic_csv(current_frame, current_path)

    manifest = {
        "schema_version": 1,
        "downloaded_at": downloaded_at.isoformat(timespec="seconds"),
        "price_start_date": start_date,
        "price_end_date": end_date,
        "market_source": market_source,
        "shares_source": shares_source,
        "membership_source": "ssi" if refresh_membership else "committed snapshot",
        "membership_snapshot_date": pd.to_datetime(current_frame["snapshot_date"]).max().date().isoformat(),
        "membership_reviewed_through": (
            pd.to_datetime(current_frame["membership_reviewed_through"]).max().date().isoformat()
            if "membership_reviewed_through" in current_frame.columns
            else None
        ),
        "shares_snapshot_date": snapshot_date,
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
        "snapshot_date": snapshot_date,
        "market_source": market_source,
        "shares_source": shares_source,
        "manifest": str((raw_dir / "vn30_download_manifest.json").resolve()),
    }

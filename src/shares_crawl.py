"""Collect report-based share-count candidates without claiming point-in-time validity."""

from __future__ import annotations

import calendar
import math
import re
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation

import pandas as pd

from src.data_loader import _get_universe_symbols

BALANCE_SHEET_SOURCE = "vnstock:fhsc:balance_sheet"
RATIO_SOURCE = "vnstock:fhsc:ratio"
REQUIRED_RATIO_COLUMNS = {"year", "quarter", "market_cap", "pb", "book_value_per_share"}

CANDIDATE_COLUMNS = [
    "symbol", "report_period", "report_period_end", "charter_capital_raw", "unit_raw",
    "par_value_vnd", "estimated_issued_shares", "filing_date", "available_date",
    "availability_basis", "filing_date_source", "capital_item_id", "source", "status",
]

RATIO_CANDIDATE_COLUMNS = [
    "symbol", "report_period", "report_period_end", "market_cap", "pb",
    "book_value_per_share", "estimated_outstanding_shares_raw",
    "estimated_outstanding_shares", "filing_date", "available_date",
    "availability_basis", "filing_date_source", "source", "status",
]


def _capital_rows(frame: pd.DataFrame) -> pd.DataFrame:
    """Match charter capital by ID or an exact report label."""
    by_id = frame["item_id"].astype("string").str.strip().str.upper().eq("BS_CHARTER_CAPITAL").fillna(False)
    if "item_name" not in frame:
        return frame.loc[by_id]
    names = frame["item_name"].astype("string").str.strip().str.casefold()
    by_name = names.isin(["vốn điều lệ", "charter capital", "registered charter capital"])
    return frame.loc[by_id | by_name]


def _report_diagnostics(frame: pd.DataFrame) -> dict:
    """Summarize relevant labels without logging financial values or request details."""
    result = {"columns": [str(c) for c in frame.columns], "report_rows": len(frame)}
    columns = [c for c in ("item_id", "item_name", "line_code") if c in frame]
    if "item_name" in frame:
        relevant = frame["item_name"].astype("string").str.contains(
            "vốn|capital|equity", case=False, regex=True, na=False
        )
        result["capital_labels"] = (frame.loc[relevant, columns].drop_duplicates().head(40)
                                    .fillna("").astype(str).to_dict("records"))
    elif "item_id" in frame:
        relevant = frame["item_id"].astype("string").str.contains("CAPITAL|EQUITY", case=False, na=False)
        result["capital_labels"] = (frame.loc[relevant, columns].drop_duplicates().head(40)
                                    .fillna("").astype(str).to_dict("records"))
    return result


def _filing_date(value: object, period: date) -> date | None:
    """Accept an explicit ISO publication date, rejecting dates before period end."""
    if value is None or pd.isna(value) or str(value).strip() == "":
        return None
    if isinstance(value, (date, datetime)):
        parsed = value.date() if isinstance(value, datetime) else value
    else:
        text = str(value).strip()
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}(?:[ T].*)?", text):
            raise ValueError("Invalid filing date; use ISO dates")
        parsed = date.fromisoformat(text[:10])
    if parsed < period:
        raise ValueError("Filing date precedes report period end")
    return parsed


def _resolve_availability(
    symbol: str,
    period: date,
    raw_filing_date: object,
    source: str,
    filing_dates: dict[tuple[str, date], tuple[date, str]] | None,
    assumed_lag_days: int | None,
) -> tuple[date | None, date | None, str, str]:
    filing = _filing_date(raw_filing_date, period)
    filing_source = f"{source}:filing_date" if filing else ""
    reviewed = (filing_dates or {}).get((symbol.upper(), period))
    if reviewed:
        if filing and filing != reviewed[0]:
            raise ValueError("Provider and reviewed filing dates disagree")
        filing, filing_source = reviewed
    available = filing
    basis = "filing_date" if filing else "missing"
    if available is None and assumed_lag_days is not None:
        if assumed_lag_days < 0:
            raise ValueError("Assumed lag must be nonnegative")
        available = period + timedelta(days=assumed_lag_days)
        basis = "estimated_lag"
        filing_source = f"assumed:{assumed_lag_days}_days_after_period_end"
    return filing, available, basis, filing_source


def load_filing_dates(path) -> dict[tuple[str, date], tuple[date, str]]:
    """Read reviewed filing dates keyed by symbol and report period end."""
    frame = pd.read_csv(path, dtype="string")
    required = {"symbol", "report_period_end", "filing_date", "source"}
    if not required.issubset(frame.columns):
        raise ValueError(f"Filing-date CSV requires columns: {sorted(required)}")
    result = {}
    for row in frame.itertuples(index=False):
        if any(pd.isna(v) or not str(v).strip() for v in (row.symbol, row.report_period_end, row.filing_date, row.source)):
            raise ValueError("Filing-date CSV contains an empty required field")
        period = date.fromisoformat(str(row.report_period_end))
        filing = _filing_date(row.filing_date, period)
        key = (str(row.symbol).strip().upper(), period)
        if key in result:
            raise ValueError("Duplicate symbol and report period in filing-date CSV")
        result[key] = (filing, str(row.source).strip())
    return result


def quarter_end(value: object) -> date | None:
    """Parse explicit quarterly labels or ISO report dates; reject ambiguous labels."""
    text = str(value).strip().upper()
    match = re.fullmatch(r"(\d{4})[- /]?Q([1-4])", text)
    reverse = re.fullmatch(r"Q([1-4])[- /](\d{4})", text)
    if match or reverse:
        year, quarter = (int(match[1]), int(match[2])) if match else (int(reverse[2]), int(reverse[1]))
        month = quarter * 3
        return date(year, month, calendar.monthrange(year, month)[1])
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}(?:[ T].*)?", text):
        try:
            return date.fromisoformat(text[:10])
        except ValueError:
            return None
    return None


def _estimate_issued(value: object, unit: object, par_value: int) -> int | None:
    # Only convert explicitly identified VND units. This is issued capital, before treasury adjustments.
    units = {"vnd": 1, "đồng": 1, "dong": 1, "đ": 1, "vnd million": 1_000_000,
             "million vnd": 1_000_000, "triệu đồng": 1_000_000, "tỷ đồng": 1_000_000_000}
    multiplier = units.get(str(unit).strip().lower())
    if multiplier is None:
        return None
    try:
        count = Decimal(str(value)) * multiplier / Decimal(par_value)
        if not count.is_finite() or count <= 0 or count != count.to_integral_value():
            return None
        return int(count)
    except (InvalidOperation, ValueError, ZeroDivisionError):
        return None


def _parse_whole_int(value: object) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if pd.isna(value):
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(num) or num != math.trunc(num):
        return None
    return int(num)


def _positive_finite(value: object) -> float | None:
    if value is None or isinstance(value, bool) or pd.isna(value):
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) and num > 0 else None


def extract_candidates(frame: pd.DataFrame, symbol: str, source: str, start: date,
                       end: date, par_value: int, filing_dates=None,
                       assumed_lag_days: int | None = None) -> tuple[list[dict], int]:
    """Extract charter-capital observations from vnstock 6's long balance sheet."""
    required = {"report_period", "item_id", "item_unit", "item_value"}
    if not required.issubset(frame.columns):
        raise ValueError("Balance sheet does not have the expected vnstock v6 columns")
    rows, unparsed = [], 0
    for row in _capital_rows(frame).itertuples(index=False):
        period = quarter_end(row.report_period)
        if period is None:
            unparsed += 1
            continue
        if not start <= period <= end:
            continue
        estimate = _estimate_issued(row.item_value, row.item_unit, par_value)
        filing, available, basis, filing_source = _resolve_availability(
            symbol, period, getattr(row, "filing_date", None), source, filing_dates, assumed_lag_days
        )
        rows.append({"symbol": symbol, "report_period": str(row.report_period),
                     "report_period_end": period.isoformat(), "charter_capital_raw": row.item_value,
                     "unit_raw": row.item_unit, "par_value_vnd": par_value,
                     "estimated_issued_shares": estimate, "filing_date": filing.isoformat() if filing else "",
                     "available_date": available.isoformat() if available else "", "availability_basis": basis,
                     "filing_date_source": filing_source, "capital_item_id": str(row.item_id), "source": source,
                     "status": "needs_filing_review" if estimate is not None else "unknown_unit_or_value"})
    return rows, unparsed


def extract_ratio_candidates(
    frame: pd.DataFrame | None,
    symbol: str,
    source: str,
    start: date,
    end: date,
    filing_dates=None,
    assumed_lag_days: int | None = None,
) -> tuple[list[dict], int, dict]:
    """Imply quarterly shares outstanding via market_cap / pb / book_value_per_share."""
    if frame is None or frame.empty:
        return [], 0, {"raw_rows": 0, "columns": [] if frame is None else [str(c) for c in frame.columns]}
    missing = sorted(REQUIRED_RATIO_COLUMNS - set(frame.columns))
    if missing:
        raise ValueError(f"Ratio frame missing expected columns: {missing}")

    selected_cols = ["year", "quarter", "market_cap", "pb", "book_value_per_share"]
    has_filing_col = "filing_date" in frame.columns
    if has_filing_col:
        selected_cols.append("filing_date")

    unparsed = 0
    non_quarter_rows = 0
    duplicates_dropped = 0
    all_valid_by_period: dict[date, tuple[str, float]] = {}
    in_window_by_period: dict[date, dict] = {}

    for row in frame[selected_cols].itertuples(index=False):
        year = _parse_whole_int(row.year)
        quarter = _parse_whole_int(row.quarter)
        if year is None or not 1990 <= year <= 2100:
            unparsed += 1
            continue
        if quarter is None or quarter not in (1, 2, 3, 4):
            non_quarter_rows += 1
            continue
        report_label = f"{year}-Q{quarter}"
        period = quarter_end(report_label)
        if period is None:
            unparsed += 1
            continue

        market_cap = _positive_finite(row.market_cap)
        pb = _positive_finite(row.pb)
        bvps = _positive_finite(row.book_value_per_share)
        est_raw = None
        est_int = None
        if market_cap is not None and pb is not None and bvps is not None:
            candidate = market_cap / pb / bvps
            if math.isfinite(candidate) and candidate > 0:
                rounded = int(round(candidate))
                if rounded > 0:
                    est_raw = candidate
                    est_int = rounded
                    all_valid_by_period[period] = (report_label, est_raw)

        if not start <= period <= end:
            continue

        raw_filing = row.filing_date if has_filing_col else None
        filing, available, basis, filing_source = _resolve_availability(
            symbol, period, raw_filing, source, filing_dates, assumed_lag_days
        )
        record = {
            "symbol": symbol,
            "report_period": report_label,
            "report_period_end": period.isoformat(),
            "market_cap": market_cap,
            "pb": pb,
            "book_value_per_share": bvps,
            "estimated_outstanding_shares_raw": est_raw,
            "estimated_outstanding_shares": est_int,
            "filing_date": filing.isoformat() if filing else "",
            "available_date": available.isoformat() if available else "",
            "availability_basis": basis,
            "filing_date_source": filing_source,
            "source": source,
            "status": "needs_filing_review" if est_int is not None else "invalid_ratio_value",
        }
        prev = in_window_by_period.get(period)
        if prev is not None:
            duplicates_dropped += 1
            # Keep a valid observation over an invalid duplicate for the same quarter.
            if prev["estimated_outstanding_shares"] is not None and est_int is None:
                continue
        in_window_by_period[period] = record

    rows = [in_window_by_period[p] for p in sorted(in_window_by_period)]
    invalid_in_window = sum(1 for r in rows if r["estimated_outstanding_shares"] is None)
    valid_vals = [
        float(r["estimated_outstanding_shares_raw"])
        for r in rows
        if r["estimated_outstanding_shares_raw"] is not None
    ]

    diagnostics: dict = {
        "raw_rows": int(len(frame)),
        "non_quarter_rows": non_quarter_rows,
        "duplicate_periods_dropped": duplicates_dropped,
        "invalid_ratio_rows_in_window": invalid_in_window,
        "max_qoq_abs_pct_change": (
            round(max(abs(valid_vals[i] / valid_vals[i - 1] - 1.0) for i in range(1, len(valid_vals))) * 100.0, 4)
            if len(valid_vals) >= 2
            else None
        ),
    }
    if all_valid_by_period:
        latest_period = max(all_valid_by_period)
        latest_label, latest_est = all_valid_by_period[latest_period]
        diagnostics["latest_available_period"] = latest_label
        diagnostics["latest_available_period_end"] = latest_period.isoformat()
        diagnostics["latest_available_est_shares"] = round(latest_est, 2)
    return rows, unparsed, diagnostics


def _check_listing_snapshot(reference, symbol: str, latest_est: float | None) -> dict:
    try:
        listing = reference.company(symbol).listing()
    except Exception as error:
        # Provider exceptions can include URLs or credentials. Record only the class name.
        return {"listing_error_type": type(error).__name__}

    if listing is None or listing.empty:
        return {"listing_error_type": "EmptyListingSnapshot"}

    row = listing.iloc[0]
    info: dict = {}
    for key in ("exchange", "listing_date"):
        val = row.get(key)
        if val is not None and pd.notna(val):
            info[f"listing_{key}"] = str(val)
    for key in ("listed_shares", "outstanding_shares", "treasury_shares"):
        parsed = _parse_whole_int(row.get(key))
        if parsed is not None:
            info[f"listing_{key}"] = parsed

    out_sh = info.get("listing_outstanding_shares")
    if latest_est is not None and out_sh is not None and out_sh > 0:
        info["latest_vs_listing_diff_pct"] = round((latest_est / out_sh - 1.0) * 100.0, 4)
    return info


def crawl_ratio_candidates(
    symbols: list[str],
    fundamental,
    reference,
    source: str,
    start: date,
    end: date,
    pause,
    filing_dates=None,
    assumed_lag_days: int | None = None,
    check_listing: bool = True,
) -> tuple[pd.DataFrame, dict]:
    """Fetch quarterly ratios using an injected vnstock client; retain per-symbol failures."""
    if start > end or (assumed_lag_days is not None and assumed_lag_days < 0):
        raise ValueError("Invalid date range or lag")
    rows, results = [], {}
    for i, symbol in enumerate(symbols):
        if i:
            pause()
        try:
            frame = fundamental.equity(symbol).ratio(period="quarter")
            if frame is not None and not frame.empty:
                missing = sorted(REQUIRED_RATIO_COLUMNS - set(frame.columns))
                if missing:
                    results[symbol] = {
                        "rows": 0,
                        "valid_rows": 0,
                        "unparsed_periods": 0,
                        "status": "missing_columns",
                        "diagnostics": {
                            "raw_rows": int(len(frame)),
                            "columns": [str(c) for c in frame.columns],
                            "missing_columns": missing,
                        },
                    }
                    continue

            found, unparsed, diagnostics = extract_ratio_candidates(
                frame, symbol, source, start, end, filing_dates, assumed_lag_days
            )
            latest_est = diagnostics.get("latest_available_est_shares")
            if check_listing and reference is not None and latest_est is not None:
                pause()
                diagnostics.update(_check_listing_snapshot(reference, symbol, latest_est))

            rows.extend(found)
            valid_rows = sum(1 for r in found if r["status"] == "needs_filing_review")
            status = "ok" if valid_rows else ("no_valid_ratio_rows" if found else "no_matching_rows")
            results[symbol] = {
                "rows": len(found),
                "valid_rows": valid_rows,
                "unparsed_periods": unparsed,
                "status": status,
                "diagnostics": diagnostics,
            }
        except Exception as error:
            # Provider exceptions can include URLs or credentials. Record only the class name.
            results[symbol] = {"rows": 0, "valid_rows": 0, "status": "error", "error_type": type(error).__name__}
    return pd.DataFrame(rows, columns=RATIO_CANDIDATE_COLUMNS), results


def crawl_candidates(symbols: list[str], fundamental, source: str, start: date, end: date,
                     par_value: int, pause, filing_dates=None,
                     assumed_lag_days: int | None = None) -> tuple[pd.DataFrame, dict]:
    """Fetch reports using an injected vnstock Fundamental client; retain per-symbol failures."""
    if start > end or par_value <= 0 or (assumed_lag_days is not None and assumed_lag_days < 0):
        raise ValueError("Invalid date range or par value")
    rows, results = [], {}
    for i, symbol in enumerate(symbols):
        if i:
            pause()
        try:
            frame = fundamental.equity(symbol).balance_sheet(period="quarter", compat="v6", columns="all")
            found, unparsed = extract_candidates(frame, symbol, source, start, end, par_value,
                                                 filing_dates, assumed_lag_days)
            rows.extend(found)
            results[symbol] = {"rows": len(found), "unparsed_periods": unparsed,
                               "status": "ok" if found else "no_matching_rows"}
            if not found:
                results[symbol]["diagnostics"] = _report_diagnostics(frame)
                if ("item_id" in frame and frame["item_id"].astype("string").str.strip().eq(
                        "BS_CHARTER_CAPITAL_AND_FUNDS").fillna(False).any() and _capital_rows(frame).empty):
                    results[symbol]["status"] = "charter_capital_not_separately_reported"
                    results[symbol]["note"] = "Combined capital and funds cannot be used as charter capital."
        except Exception as error:
            # Provider exceptions can include URLs or credentials. Record only the class name.
            results[symbol] = {"rows": 0, "status": "error", "error_type": type(error).__name__}
    return pd.DataFrame(rows, columns=CANDIDATE_COLUMNS), results
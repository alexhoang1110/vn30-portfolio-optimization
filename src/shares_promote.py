"""Promote explicitly estimated ratio observations with dated provenance."""

from __future__ import annotations

import pandas as pd

from src.shares_history import SHARE_COLUMNS, validate_share_history


def promote_ratio_candidates(candidates: pd.DataFrame, symbols: set[str], lag_days: int) -> pd.DataFrame:
    """Use report-end as a proxy effective date and label inferred availability."""
    required = {"symbol", "report_period_end", "estimated_outstanding_shares", "source", "status"}
    if not required.issubset(candidates.columns) or lag_days < 0:
        raise ValueError("Ratio candidates require the expected columns and a nonnegative lag")
    frame = candidates.loc[candidates["symbol"].isin(symbols) & candidates["status"].eq("needs_filing_review")].copy()
    if frame.empty:
        raise ValueError("No eligible ratio candidates")
    period = pd.to_datetime(frame["report_period_end"], format="%Y-%m-%d", errors="raise")
    if period.isna().any():
        raise ValueError("Missing report period end")
    available = pd.to_datetime(frame.get("available_date", pd.Series(pd.NaT, index=frame.index)), errors="raise")
    filing = pd.to_datetime(frame.get("filing_date", pd.Series(pd.NaT, index=frame.index)), errors="raise")
    if ((available.notna() & (available < period)) | (filing.notna() & (filing < period))).any():
        raise ValueError("Publication date precedes report period end")
    if (filing.notna() & available.notna() & filing.ne(available)).any():
        raise ValueError("Filing and availability dates disagree")
    available = filing.combine_first(available)
    assumed = available.isna()
    available = available.fillna(period + pd.Timedelta(days=lag_days))
    source = frame["source"].astype("string").str.strip()
    if source.isna().any() or source.eq("").any():
        raise ValueError("Missing candidate source")
    basis = pd.Series("provided_available_date", index=frame.index)
    if "availability_basis" in frame:
        supplied_basis = frame["availability_basis"].astype("string").str.strip()
        known_basis = supplied_basis.notna() & supplied_basis.ne("") & available.notna() & ~assumed
        basis.loc[known_basis] = supplied_basis.loc[known_basis]
    basis.loc[filing.notna()] = "filing_date"
    basis.loc[assumed] = f"estimated_lag_{lag_days}d"
    result = pd.DataFrame({"symbol": frame["symbol"], "effective_date": period,
                           "available_date": available, "outstanding_shares": frame["estimated_outstanding_shares"],
                           "source": source + " | method=ratio_estimate | effective=report_period_end_proxy | availability=" + basis})
    result = validate_share_history(result[SHARE_COLUMNS])
    result["outstanding_shares"] = result["outstanding_shares"].astype("int64")
    return result

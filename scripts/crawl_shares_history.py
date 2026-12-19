"""Download quarterly share-count candidates for historical share review."""

from __future__ import annotations

import argparse
import time
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from src.config import STUDY_END_DATE
from src.data_loader import PROJECT_ROOT, _atomic_csv, _atomic_json, _get_universe_symbols
from src.shares_crawl import (
    BALANCE_SHEET_SOURCE,
    RATIO_SOURCE,
    crawl_candidates,
    crawl_ratio_candidates,
    load_filing_dates,
)


def _normalize_symbols(raw_symbols: list[str] | None, universe: list[str]) -> list[str]:
    if not raw_symbols:
        return universe
    parsed = {
        part.strip().upper()
        for item in raw_symbols
        for part in item.split(",")
        if part.strip()
    }
    return sorted(parsed)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--method",
        choices=("ratio", "balance_sheet"),
        default="ratio",
        help="ratio implies shares from market_cap / pb / book_value_per_share; balance_sheet uses legacy charter-capital extraction",
    )
    parser.add_argument("--start", type=date.fromisoformat, default=date(2019, 1, 1))
    parser.add_argument("--end", type=date.fromisoformat, default=date.fromisoformat(STUDY_END_DATE))
    parser.add_argument("--symbols", nargs="+", help="Optional subset of saved VN30 members (space or comma separated)")
    parser.add_argument("--par-value", type=int, default=10000, help="Assumed VND per issued share (balance_sheet mode only)")
    parser.add_argument("--delay", type=float, default=1.0, help="Seconds between requests")
    parser.add_argument("--filing-dates", type=Path, help="Reviewed CSV of publication dates by symbol and report period")
    parser.add_argument("--assumed-lag-days", type=int, help="Optional estimated lag for missing filing dates")
    parser.add_argument("--skip-listing-check", action="store_true", help="Skip Reference('fhsc').company().listing() cross-check in ratio mode")
    parser.add_argument("--output", type=Path, default=PROJECT_ROOT / "data/raw/vn30_shares_crawl_candidates.csv")
    parser.add_argument("--overwrite", action="store_true", help="Replace existing candidate and manifest files")
    args = parser.parse_args()
    if (args.start > args.end or args.par_value <= 0 or args.delay < 0
            or (args.assumed_lag_days is not None and args.assumed_lag_days < 0)):
        parser.error("Require start <= end, positive par value and nonnegative delay")
    filing_dates = load_filing_dates(args.filing_dates) if args.filing_dates else None
    output = args.output.resolve()
    manifest = output.with_suffix(".manifest.json")
    protected = {
        (PROJECT_ROOT / "data/raw/vn30_outstanding_shares_history.csv").resolve(),
        (PROJECT_ROOT / "data/raw/vn30_outstanding_shares.csv").resolve(),
    }
    if output in protected or manifest in protected or output == manifest:
        parser.error("Choose a separate candidate output path")
    if not args.overwrite and (output.exists() or manifest.exists()):
        parser.error("Output exists. Choose a new path or pass --overwrite")
    universe = _get_universe_symbols(PROJECT_ROOT / "data/raw")
    symbols = _normalize_symbols(args.symbols, universe)
    if not symbols or set(symbols) - set(universe):
        parser.error("Symbols must belong to the saved VN30 universe")

    # Import only for an explicit CLI run. Credentials are managed by vnstock.
    if args.method == "ratio":
        from vnstock import Fundamental, Reference

        source_name = RATIO_SOURCE
        reference = None if args.skip_listing_check else Reference("fhsc")
        frame, results = crawl_ratio_candidates(
            symbols,
            Fundamental("fhsc"),
            reference,
            source_name,
            args.start,
            args.end,
            lambda: time.sleep(args.delay),
            filing_dates,
            args.assumed_lag_days,
            check_listing=not args.skip_listing_check,
        )
        purpose = (
            "Quarterly shares outstanding implied by fhsc ratio() (market_cap / pb / book_value_per_share); "
            "review latest_vs_listing_diff_pct, max_qoq_abs_pct_change, and publication dates before replacing official history."
        )
    else:
        from vnstock import Fundamental

        source_name = BALANCE_SHEET_SOURCE
        frame, results = crawl_candidates(
            symbols,
            Fundamental("fhsc"),
            source_name,
            args.start,
            args.end,
            args.par_value,
            lambda: time.sleep(args.delay),
            filing_dates,
            args.assumed_lag_days,
        )
        purpose = "Issued-share estimates only; publication dates and treasury shares require verification."

    metadata = {
        "retrieved_at": datetime.now(ZoneInfo("Asia/Ho_Chi_Minh")).isoformat(timespec="seconds"),
        "source": source_name,
        "period_start": args.start.isoformat(),
        "period_end": args.end.isoformat(),
        "assumed_par_value_vnd": args.par_value if args.method == "balance_sheet" else None,
        "filing_dates_file": str(args.filing_dates) if args.filing_dates else None,
        "assumed_lag_days": args.assumed_lag_days,
        "purpose": purpose,
        "symbols": results,
    }
    _atomic_csv(frame, output)
    _atomic_json(metadata, manifest)
    failed = [symbol for symbol, result in results.items() if result["status"] != "ok"]
    print(f"Saved {len(frame)} candidate rows to {output}; manifest: {manifest}")
    print(f"Symbols without matching rows or with errors: {len(failed)}/{len(symbols)}")
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()

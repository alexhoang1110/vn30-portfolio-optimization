"""Download raw inputs when requested, then process them offline."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from src.data_loader import PROJECT_ROOT, download_outstanding_shares_snapshot, download_vnstock_data
from src.data_pipeline import process_raw_data


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--download", action="store_true", help="Fetch fresh raw prices and share snapshot")
    parser.add_argument(
        "--download-shares-only",
        action="store_true",
        help="Fetch only the FHSC outstanding-share snapshot; preserve existing raw market data",
    )
    parser.add_argument(
        "--update-latest",
        action="store_true",
        help="Download through today using the manually reviewed local membership anchor",
    )
    parser.add_argument("--keep-shares", action="store_true", help="Preserve the saved share snapshot during download")
    parser.add_argument(
        "--use-saved-prices-for", nargs="+", metavar="SYMBOL", default=[],
        help="Use existing raw prices for these symbols instead of requesting them from the market source",
    )
    parser.add_argument("--start-date", default="2019-01-01")
    parser.add_argument(
        "--end-date",
        help="Download end date; defaults to the local membership snapshot date",
    )
    parser.add_argument("--market-source", default="dnse")
    parser.add_argument("--shares-source", default="fhsc")
    parser.add_argument("--raw-dir", type=Path, default=PROJECT_ROOT / "data" / "raw")
    parser.add_argument("--processed-dir", type=Path, default=PROJECT_ROOT / "data" / "processed")
    args = parser.parse_args()

    if args.update_latest and not args.download:
        parser.error("--update-latest requires --download")
    if args.update_latest and args.end_date:
        parser.error("Choose either --update-latest or --end-date")
    if args.keep_shares and not args.download:
        parser.error("--keep-shares requires --download")
    if args.use_saved_prices_for and not args.download:
        parser.error("--use-saved-prices-for requires --download")
    if args.download and args.download_shares_only:
        parser.error("Choose either --download or --download-shares-only")
    if args.download:
        downloaded = download_vnstock_data(
            raw_dir=args.raw_dir,
            start_date=args.start_date,
            end_date=args.end_date,
            market_source=args.market_source,
            shares_source=args.shares_source,
            update_latest=args.update_latest,
            keep_shares=args.keep_shares,
            use_saved_prices_for=args.use_saved_prices_for,
        )
        print("Download summary:")
        print(json.dumps(downloaded, indent=2, default=str))
    elif args.download_shares_only:
        snapshot = download_outstanding_shares_snapshot(
            raw_dir=args.raw_dir,
            shares_source=args.shares_source,
        )
        print("Outstanding-share snapshot summary:")
        print(json.dumps(snapshot, indent=2, default=str))

    processed = process_raw_data(args.raw_dir, args.processed_dir)
    print("Offline processing summary:")
    print(json.dumps(processed, indent=2, default=str))


if __name__ == "__main__":
    main()

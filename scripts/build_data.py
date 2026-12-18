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
        "--refresh-membership",
        "--update-latest",
        dest="refresh_membership",
        action="store_true",
        help="Fetch current SSI VN30 members and download through today; review events first",
    )
    parser.add_argument("--membership-reviewed-through", help="Date you verified membership-change events through")
    parser.add_argument("--start-date", default="2019-01-01")
    parser.add_argument(
        "--end-date",
        help="Download end date; defaults to the saved anchor or today when membership is refreshed",
    )
    parser.add_argument("--market-source", default="ssi")
    parser.add_argument("--shares-source", default="fhsc")
    parser.add_argument("--raw-dir", type=Path, default=PROJECT_ROOT / "data" / "raw")
    parser.add_argument("--processed-dir", type=Path, default=PROJECT_ROOT / "data" / "processed")
    args = parser.parse_args()

    if args.refresh_membership and not args.download:
        parser.error("--refresh-membership/--update-latest requires --download")
    if args.download and args.download_shares_only:
        parser.error("Choose either --download or --download-shares-only")
    if args.download_shares_only and args.refresh_membership:
        parser.error("--refresh-membership cannot be combined with --download-shares-only")
    if args.download:
        downloaded = download_vnstock_data(
            raw_dir=args.raw_dir,
            start_date=args.start_date,
            end_date=args.end_date,
            market_source=args.market_source,
            shares_source=args.shares_source,
            refresh_membership=args.refresh_membership,
            membership_reviewed_through=args.membership_reviewed_through,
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

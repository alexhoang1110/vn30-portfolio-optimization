"""Derive a share-count history from verified corporate-action events."""

from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

from src.shares_history import derive_share_history


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True, help="Verified event CSV")
    parser.add_argument("--output", type=Path, required=True, help="Destination share-history CSV")
    parser.add_argument("--overwrite", action="store_true", help="Allow replacing an existing output")
    args = parser.parse_args()
    if not args.input.is_file():
        parser.error(f"Input file not found: {args.input}. Start from data/templates/share_events.csv.")
    if args.input.resolve() == args.output.resolve():
        parser.error("Input and output must be different files")
    if args.output.exists() and not args.overwrite:
        parser.error("Output exists; choose a new path or pass --overwrite")
    events = pd.read_csv(args.input, dtype={"value": "string"})
    history = derive_share_history(events)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    history.to_csv(args.output, index=False, date_format="%Y-%m-%d")
    print(f"Saved {len(history)} share-count records to {args.output}")


if __name__ == "__main__":
    main()

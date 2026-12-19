# Historical outstanding shares

The pipeline reads dated share-count records from `data/raw/vn30_outstanding_shares_history.csv`. Promoted ratio estimates include their method and estimated availability in `source`. They require verification against historical filings and corporate actions. The existing FHSC snapshot cannot establish earlier share counts.

## Input format

Use ISO dates and the number of shares, not a value in VND. The following rows are fictional examples.

```csv
symbol,effective_date,available_date,outstanding_shares,source
AAA,2020-01-01,2020-01-05,100000000,example-filing-1
AAA,2022-06-01,2022-06-08,120000000,example-filing-2
```

- `effective_date` is the date the count applies.
- `available_date` is the date the information became public. Record a correction with its own publication date.
- `source` identifies the filing or export, preferably with a URL and document reference.
- Add an initial verified count before the first rebalance and a record for every subsequent change. Include historical members where possible.

The selector uses the latest effective count whose effective and available dates are both strictly before the rebalance date. It never fills an earlier date from a later record. This conservative day-level cutoff avoids relying on information published on the rebalance day. Missing counts are flagged in the universe audit and excluded from the common allocation universe.

## Download report-based candidates with vnstock

After configuring the FHSC provider credentials in the vnstock environment or keyring, run locally from an authorized network.

```powershell
python -m scripts.crawl_shares_history --symbols ACB FPT --output data/raw/ab_fpt_candidates.csv
python -m scripts.crawl_shares_history --output data/raw/vn30_shares_crawl_full.csv
```

The default report-period window is 2019-01-01 through the study cutoff in `src/config.py`, currently 2026-07-01. The full run uses the union of saved VN30 members. `--start`, `--end`, `--delay` and `--par-value` can be adjusted. Existing outputs require `--overwrite`. The adjacent manifest records source, retrieval time and per-symbol failures. A nonzero exit indicates at least one symbol returned no matching rows or failed.

Vnstock 6 does not provide a complete daily outstanding-share history. The default `ratio` method estimates shares from quarterly `market_cap / pb / book_value_per_share` and checks against the latest FHSC listing when available. The optional `--method balance_sheet` mode reads `BS_CHARTER_CAPITAL` and estimates **issued shares** using an assumed par value of 10,000 VND. Unknown units are left unestimated in that mode. The output is a staging CSV and does not modify the verified history or supply backtest inputs automatically. Provider coverage and access may limit the returned periods.

## Filing dates

The crawler uses an explicit `filing_date` field if the provider returns one. FHSC may omit it. Supply reviewed dates from the matching filings using a CSV with `symbol,report_period_end,filing_date,source` columns. See `data/templates/filing_dates.csv`.

```powershell
python -m scripts.crawl_shares_history --filing-dates data/raw/filing_dates.csv
```

`available_date` uses the filing date and `availability_basis` records its origin. Conflicting provider and reviewed dates fail that symbol. When a filing date is missing, `available_date` stays blank by default. To explicitly estimate missing dates, pass `--assumed-lag-days 60`. These rows are marked `estimated_lag`, and `filing_date` stays blank. A fixed lag can still precede a late filing. Check the actual publication date and the version of the report before transferring any record to verified history.

The backtest uses `available_date` and `effective_date` strictly before each rebalance. It does not read the staging CSV automatically. Use the publication date of the specific report version, including later revisions.

For each candidate, check the original filing and corporate actions for the actual outstanding count, effective date and public availability date, including treasury shares and changes between reports. Enter verified records in `vn30_outstanding_shares_history.csv` using the format above. For the first rebalance, obtain a verified count already public before that date, including a 2018 filing if necessary. A Q4 2025 report may have been published after 2026-01-07 and must not be used before publication.

## Derive counts from verified events

If you have an initial count and subsequent changes, code can calculate the count history. Prepare an event CSV with `symbol,effective_date,available_date,action,value,source`. `SET` establishes a verified total, `ADD` changes it by a signed number of shares, and `MULTIPLY` applies a verified ratio. Combine events on the same effective date into one verified `SET` record. Corrections to historical records can be entered directly in the share-history CSV with their publication dates.

Copy the header-only `data/templates/share_events.csv` to `data/raw/verified_events.csv` and add verified records before running the command. The template contains no historical observations.

```powershell
python -m scripts.derive_shares_history --input data/raw/verified_events.csv --output data/raw/vn30_outstanding_shares_history.csv --overwrite
```

Derived records retain the source references and use the latest publication date among their dependencies. The script cannot discover missing corporate actions or verify your input. Use `--overwrite` only after reviewing or backing up an existing history file.

Check that counts represent shares outstanding and correspond to the price adjustment basis. A historical balance-sheet capital figure divided by face value does not automatically establish outstanding shares. Verify splits, treasury shares, issuance dates and reporting lags against the source.

## Generate and run

After filling the history file, build the quarterly audit and review rows marked `missing`.

```powershell
python -m scripts.build_shares_history
```

The output is `data/processed/vn30_shares_by_rebalance.csv`. Add `--require-complete` to return an error if any basket record is missing. Use `--input PATH` to inspect a separate verified CSV.

The backtest and evaluation use the history file by default. They resolve counts separately for each rebalance.

```powershell
python -m scripts.run_backtest
python -m scripts.evaluate --plot
```

To reproduce the older snapshot-based study, pass `--shares-mode snapshot` to both commands. This mode carries look-ahead bias and is intended for comparison. Custom history paths can be passed with `--shares-history PATH` to the backtest, evaluation and allocation scripts.

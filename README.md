# VN30 Portfolio Optimization

A reproducible, offline research pipeline comparing equal-weight, market-cap, Markowitz and Black–Litterman portfolios on historical VN30 constituents. Built as a personal quant research portfolio.

## Study snapshot

- Price history covers January 2019 to July 1, 2026. The quarterly backtest runs from January 1, 2021 to July 1, 2026, with 23 endpoints and 22 holding intervals.
- The study cutoff is `STUDY_END_DATE` in `src/config.py`. Research commands default to the earlier of this cutoff and the saved data coverage. Changes effective after the cutoff are outside this study.
- The pipeline reconstructs historical membership from a dated basket and recorded changes. Some older events still need verification against primary HOSE announcements.
- The saved results use quarterly FHSC ratio-based share estimates, with a 60-day publication lag where filing dates are missing. These estimates can still introduce look-ahead bias.
- The study uses saved inputs and needs no API key to reproduce. The results are historical simulations with the limitations described in the [research report](docs/research_report.md).

The backtest now uses a common, data-eligible subset of each historical basket. ROS remains in membership history, but is excluded when its saved prices lack the required lookback. `python -m scripts.run_backtest` writes `data/processed/universe_coverage.csv` with the reasons and selections for each rebalance. Run evaluation again after the backtest to refresh the saved metrics and charts.

## Results

| Strategy | CAGR | Volatility | Sharpe | Sortino | Max drawdown | VaR 95% | CVaR 95% |
|---|---:|---:|---:|---:|---:|---:|---:|
| Equal-weight | 12.28% | 18.73% | 0.527 | 0.998 | -28.59% | -7.07% | -12.54% |
| Market-cap | 8.43% | 17.97% | 0.344 | 0.604 | -29.52% | -7.66% | -12.13% |
| Markowitz | 11.30% | 48.41% | 0.382 | 0.693 | -69.41% | -21.71% | -36.28% |
| Black–Litterman | 16.22% | 29.63% | 0.524 | 1.315 | -26.96% | -13.05% | -14.51% |

Black–Litterman led by CAGR and Sortino in this sample. Equal-weight had a slightly higher Sharpe, lower volatility and concentration, and less severe estimated tail returns. These results do not establish a persistent advantage or outperformance of the VN30 index. Metrics use quarterly endpoints and a 3.5% annual risk-free rate. VaR and CVaR are signed quarterly return estimates. Drawdowns between endpoints are not captured. See [metrics](data/processed/metrics_summary.csv) and [the report](docs/research_report.md) for definitions and uncertainty.

### What drove the Black–Litterman result?

The [wealth attribution](data/processed/wealth_attribution.csv) assigns most of the advantage over equal-weight to VIC. Its contribution difference was 0.897 per unit of starting wealth, while the total terminal wealth gap was 0.395. Other holdings and costs offset part of that contribution. In a hindsight stress test, removing the three largest positive contributors to the gap (VIC, SSI and CTG) from every strategy's universe and rerunning the optimizers reduced Black–Litterman CAGR to 2.73%, versus 10.75% for equal-weight. The names were selected using the full sample, so this is a sensitivity check and provides no independent validation. See the [exclusion results](data/processed/exclusion_summary.csv).

A paired block bootstrap gives a 95% interval of -0.669 to 0.500 for the Black–Litterman minus equal-weight Sharpe difference. The interval includes zero. See the [paired comparison](data/processed/paired_bootstrap.csv).

The latest run selected 659 of 660 member-rebalance observations across 22 allocations. ROS was excluded at the first rebalance because its saved prices lack the required history. Black–Litterman had 37.83% mean target-weight turnover and 0.175 mean HHI. The Sharpe bootstrap intervals for all four strategies include zero. See [universe coverage](data/processed/universe_coverage.csv) and [sensitivity results](data/processed/confidence_sensitivity_summary.csv).

![Cumulative portfolio value](outputs/cumulative_returns.png)

![Quarterly endpoint drawdowns](outputs/drawdowns.png)

![Portfolio concentration over time](outputs/hhi_over_time.png)

## Reproduce

Use Python 3.10 or newer. On Windows PowerShell, create and activate an environment, then install the pinned dependencies.

```powershell
python -m venv .venv
& .\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m scripts.build_data
python -m scripts.build_shares_history
python -m scripts.analyze_allocations --plot
python -m scripts.run_backtest
python -m scripts.evaluate --plot
python -m scripts.analyze_attribution --exclude-top 3
python -m unittest discover -s tests -v
```

Installation may require network access. The commands after installation process saved inputs offline. The default uses the [dated share history](docs/shares_history.md), which contains estimated availability dates. Explicit `--shares-mode snapshot` reproduces the legacy approach and carries additional look-ahead risk.

## Project layout

- `data/raw/` contains saved prices, index data, membership events, the membership anchor and share records.
- `data/processed/` contains cleaned panels, allocations, backtest results, metrics and sensitivity tables. `baseline_reference_results.csv` is a legacy comparison and is not regenerated by the current scripts.
- `src/` contains data processing, allocation, backtesting and metrics logic.
- `scripts/` contains the command-line entry points. `tests/` contains offline sanity checks.
- `outputs/` contains charts. `docs/research_report.md` explains the methods and limitations.

## Data refresh and automation

The [download manifest](data/raw/vn30_download_manifest.json) records DNSE prices and index data, with a saved ROS price fallback. It also records the preserved FHSC share snapshot. The historical share estimates have a separate [candidate manifest](data/raw/vn30_shares_crawl_candidates.manifest.json).

An optional refresh uses DNSE for stock and VN30 index prices through vnstock. Membership comes from the manually maintained `data/raw/vn30_current_members.csv` and `data/raw/vn30_membership_changes.csv`. No membership API is called. Configure any required provider credentials in the vnstock keyring or environment outside the repository.

To refresh prices through the saved membership snapshot date while preserving the existing share counts, run the following command. It replaces the raw price and index files and regenerates the processed panels.

```powershell
python -m scripts.build_data --download --keep-shares
```

DNSE may reject historical symbols such as ROS. To preserve their existing raw rows, explicitly select them with `--use-saved-prices-for ROS`. The download manifest records the reused rows and their date range. Back up `data/raw/` before refreshing.

```powershell
python -m scripts.build_data --download --keep-shares --use-saved-prices-for ROS
```

The saved ROS rows currently cover June–August 2022, after its recorded VN30 removal on February 1, 2021. They do not supply the prices needed while ROS was a member. Obtain verified earlier prices and record their provenance before relying on that part of the backtest. Mixing sources also requires checking price adjustments and units.

To extend prices through today, first verify the basket and all intervening changes against source announcements. Update the local files, including `snapshot_date`, `effective_from`, `membership_reviewed_through` and source information as appropriate. Then run the following command.

```powershell
python -m scripts.build_data --download --update-latest --keep-shares
```

The command stops if the local snapshot is older than the requested end date. Keep the basket at 30 members and record changes with their effective dates. The former `--refresh-membership` option is no longer available.

Omitting `--keep-shares` also refreshes the share snapshot using FHSC. `python -m scripts.build_data --download-shares-only` refreshes only that snapshot. FHSC access requires an allowlisted source IP. DNSE prices do not supply historical outstanding-share counts, so the existing share-snapshot limitation remains.

The [manual workflow](.github/workflows/vn30-batch.yml) processes versioned inputs offline and checks for the share history and download manifest. Review the estimated share dates and membership before relying on its results.

## Research limits

### Data Assumptions & Limitations

1. Historical shares are estimates from `vnstock:fhsc:ratio` as `market_cap / pb / book_value_per_share`. The latest available ratio observations versus FHSC `listing()` round to 0.0% difference for VRE, KDC, EIB, CTD, MWG, PNJ, DPM and DGC, including positive treasury balances. This is a same-provider cross-check. The comparison uses 2026-Q3 observations outside the study window. The promoted history uses report-end as an effective-date proxy and a 60-day estimated publication lag where filing dates are missing. Late filings and restatements can still introduce look-ahead bias.
2. Share changes can appear around the ex-rights date (GDKHQ), and timing is not guaranteed. MBB's 2021-Q3 estimate rises about 35%, consistent with the [July 2021 stock dividend](https://webcdn.mbbank.com.vn/public/media/f90b3db9-8bdd-43f0-a159-953a42807852.pdf#page=49). For NVL, the [9 June 2021 ex-date](https://www.novaland.com.vn/nvl-phat-hanh-co-phieu-thuong-va-chia-co-tuc-bang-co-phieu-voi-tong-ty-le-thuc-hien-du-kien-toi-da-len-den-60) falls in Q2, while the estimate rises 9.68% in Q2 and 36.23% in Q3. These changes do not establish the exact issuance date. The ratio data does not expose a `rights_issue` field here.
3. ROS has no usable ratio history and its saved prices do not cover its VN30 membership period. CII was removed on 5 August 2019 and is absent from the 2021-Q2 to 2026-Q2 study baskets, so no market-cap/price backfill was applied. Latest ratio-versus-listing differences for MSN, SBT and SHB are about +5.11%, +2.31% and +0.40%, respectively. They need reconciliation before treating the estimates as verified counts.

The promoted file can be regenerated from the saved candidates with `python -m scripts.promote_shares_candidates --assumed-lag-days 60 --overwrite`. Run `python -m scripts.build_shares_history` to inspect coverage. The saved performance tables use the promoted history.

The estimated share history can introduce look-ahead risk for market-cap-dependent strategies. Historical membership and price adjustments need further verification. The short quarterly sample and the confidence sensitivity exercise limit claims about future performance. See [the report](docs/research_report.md).

Keep provider credentials in the provider keyring or environment. A previously exposed vnstock credential remains in Git history and should be revoked at the provider.

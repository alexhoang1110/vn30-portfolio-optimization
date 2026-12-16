# VN30 Portfolio Optimization & Backtesting

Quantitative portfolio allocation strategies (Equal-weight, Market-cap-weight, Markowitz, Black-Litterman) benchmarked via walk-forward backtesting on Vietnam's VN30 index - built with a survivorship-bias-free, point-in-time universe.

## Motivation

Most student-level portfolio projects on VN30 use the *current* basket of 30 stocks applied retroactively across the backtest period - this introduces **survivorship bias**, since stocks that were removed from the index (due to poor performance, delisting, control status, etc.) are silently excluded, inflating historical returns.
 
This project instead reconstructs the **point-in-time (PIT) composition** of VN30 across every review period from 2019 to 2026, so that at each rebalance date, the optimizer only ever "sees" the stocks that were actually in the index at that time.

## Project Structure

```
vn30-portfolio-optimization/
├── data/
│   ├── raw/                              # untouched source data
│   │   ├── vn30_membership_changes.csv   # manually/AI-collected ADD/REMOVE events per review period
│   │   ├── vn30_current_members.csv      # dated current-members anchor for PIT reconstruction
│   │   ├── vn30_download_manifest.json   # provider sources, date range, and snapshot counts
│   │   ├── vn30_all_prices_raw.csv       # raw price panel from vnstock
│   │   ├── vn30_index_raw.csv            # raw VN30 index history
│   │   └── vn30_outstanding_shares.csv   # dated share-count snapshot (created on data download)
│   └── processed/                        # cleaned, analysis-ready outputs
│       ├── vn30_prices_processed.csv
│       ├── vn30_log_returns_processed.csv
│       ├── vn30_index_processed.csv      # VN30-Index, used as the market proxy in Black-Litterman
│       ├── vn30_membership_point_in_time.json
│       ├── week3_allocation_weights.csv
│       ├── week4_backtest_results.csv
│       ├── week4_metrics_summary.csv
│       ├── week4_drawdowns.csv
│       ├── week4_drawdown_summary.csv
│       └── week4_hhi_over_time.csv
├── notebooks/
│   ├── 01_data_collection.ipynb          # ✅ done
│   ├── 02_baseline_models.ipynb          # ✅ done
│   ├── 03_advanced_allocation.ipynb      # ✅ done
│   ├── 04_backtest_engine.ipynb          # ✅ done
│   └── 05_evaluation_robustness.ipynb    # research reference; scripts are the supported pipeline
├── src/                                  # reusable pipeline logic
│   ├── data_loader.py                    # local inputs and explicit vnstock 6 downloads
│   ├── data_pipeline.py                  # deterministic offline cleaning and PIT membership
│   ├── allocation_baseline.py            # equal/market-cap weights, PIT symbol lookups
│   ├── backtest_engine.py                # walk-forward optimization and transaction costs
│   ├── metrics.py                        # shared portfolio and robustness metrics
│   └── config.py                         # shared research defaults
├── scripts/                              # command-line entry points
├── tests/                                # offline sanity checks
├── outputs/                              # charts, result tables
└── README.md
```

## Reproducible Python pipeline

Use Python 3.10 or newer. The notebooks remain as research references; the command-line scripts are the supported way to build and evaluate the project.

```powershell
python -m venv .venv
& .\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m scripts.build_data
python -m scripts.run_backtest
python -m scripts.evaluate
```

`build_data` processes the committed raw CSV files offline. The backtest also requires `data/raw/vn30_outstanding_shares.csv`, which is a dated snapshot and is not fetched during a backtest. To refresh raw data and create that snapshot, configure vnstock 6 source credentials with `vnstock keys set ssi` and `vnstock keys set fhsc`, then run `python -m scripts.build_data --download`. Without `--refresh-membership`, the download ends at the saved membership anchor. Vnstock source keys are separate from a Vnstock account key and should stay in the OS keyring or environment; never put them in notebooks or Git.

If refreshing current VN30 membership, update `vn30_membership_changes.csv` from reviewed announcements first, then pass `--refresh-membership --membership-reviewed-through YYYY-MM-DD`. The processing step refuses to use a current-members anchor newer than the date through which events were reviewed, or one older than the downloaded price data.

The old hard-coded vnstock credential was removed from the current source and notebooks. Revoke it at its provider because it remains in the repository's public Git history. The old vnstock 4 API has been retired; fresh downloads use vnstock 6's `Market` and `Reference` APIs with provider-specific SSI/FHSC keys.

Plots are opt-in: pass `--plot` to `analyze_allocations` or `evaluate`. Outputs are written under `data/processed/`; charts go under `outputs/`.

## Batch deployment

`.github/workflows/vn30-batch.yml` is a manual, offline GitHub Actions run. Refresh inputs locally, review them, and commit the versioned files in `data/raw/`; the workflow then checks the snapshot and provenance manifest, processes the frozen inputs, runs the backtest/evaluator, and saves a 14-day artifact. It needs no provider secrets in GitHub.

For the first end-to-end run, preserve the existing 2026-07-01 membership anchor: configure Vnstock source keys locally, then run `python -m scripts.build_data --download` without `--refresh-membership`. This downloads prices through the saved anchor and creates a dated shares snapshot. Run `python -m scripts.run_backtest` and `python -m scripts.evaluate` locally, review the results, then commit the changed raw inputs including `vn30_outstanding_shares.csv` and `vn30_download_manifest.json`. Push the workflow and inputs, then start **VN30 offline batch pipeline** from GitHub Actions.

FHSC restricts API calls to allowlisted IP addresses, with up to five configured addresses; keys are valid for 30 days. Standard GitHub-hosted runners use dynamic, shared IP ranges, so download data from your allowlisted computer or a fixed-IP runner. The hosted GitHub workflow intentionally performs no API calls. For a newer membership snapshot, first review `vn30_membership_changes.csv` through the refresh date, then download with `--refresh-membership --membership-reviewed-through YYYY-MM-DD`.

If you want Graphify to index this code, enable `alexhoang1110/vn30-portfolio-optimization` under Repositories in Graphify. It indexes GitHub commits, so push the changes you want it to see.
## Data

| | |
|---|---|
| **Existing raw files** | Prices from vnstock KBS; VN30 index from VCI |
| **Refresh adapter** | vnstock 6: SSI for prices/current members, FHSC for outstanding shares |
| **Period** | 2019-01-01 → 2026-07-01 |
| **Price unit** | Closing price in thousand VND (`'000 VND`) |
| **Universe** | 51 unique symbols - union of the current VN30 constituents and every symbol that has ever entered/left the index between 2019–2026 |
| **Market proxy** | VN30-Index (HOSE), used to estimate risk aversion (δ) for Black-Litterman - matches the exact optimization universe, rather than a broader index (VN-Index) or a single stock |
| **Rebalance frequency assumed** | Semi-annual (January & July HOSE reviews), plus any confirmed off-cycle replacements |

### Point-in-time universe construction

VN30 is reviewed twice a year, but composition can also change **mid-cycle** when a constituent is delisted, placed under trading control/suspension, goes bankrupt, or is merged/acquired - HOSE maintains a 10-stock reserve list for exactly this purpose.
 
To avoid survivorship bias, this project:
1. Collects every `ADD`/`REMOVE` event (with official effective date) from HOSE announcements and financial news, for both regular semi-annual reviews and confirmed off-cycle replacements.
2. Anchors the current (as of ~July 2026) VN30 list from `vnstock`.
3. Walks backward in time, "undoing" each ADD/REMOVE event, to reconstruct the exact 30-stock composition effective at every point in the 2019–2026 window.

**Coverage:** 12 regular semi-annual review periods (2019 T1 – 2025 T2) with confirmed composition changes, 3 periods confirmed as no-change (2022 T1, 2024 T1, 2024 T2), and 1 confirmed off-cycle event (DGC → BSR, effective 2026-05-13, due to DGC being placed under trading control).

## Methodology

### Baseline allocation (Week 2)

Three benchmark strategies computed on the latest point-in-time VN30 universe:
- **Equal-weight:** 1/N across all constituents.
- **Market-cap-weight:** current outstanding shares × historical closing price, used as a fixed proxy (does not track historical capital increases/buybacks - acceptable simplification for a baseline, revisited if needed in the backtest stage).
- **Mean-variance (Markowitz), max-Sharpe:** `PyPortfolioOpt`'s `EfficientFrontier`, with a Ledoit-Wolf shrinkage covariance estimator instead of the raw sample covariance to reduce estimation noise.

### Advanced allocation (Week 3)

Rather than relying purely on historical mean returns (noisy and unstable as optimizer input), this project uses the Black-Litterman model to blend two sources of information:
 
1. **Market-implied prior (π):** expected returns are reverse-engineered from the current market-cap weights via `market_implied_prior_returns` - i.e., "what returns would make today's market-cap weighting rational."
2. **Views:** absolute views on a subset of tickers, derived from 12-month price momentum, dampened (`/10`) before being fed into the model so they aren't taken at face value as literal expected returns.
3. **View confidence (Omega), via Idzorek's method:** instead of hand-setting the Omega uncertainty matrix directly (hard to interpret), each view's confidence (0-90%) is set using `omega='idzorek'`. Confidence is **not** set proportionally to raw momentum magnitude - it is derived from a **hit-rate backtest**: for each candidate ticker, we check historically how often the sign of 12-month momentum matched the sign of the following quarter's return. Tickers with a hit rate at or below 50% (no better than a coin flip) receive zero confidence; confidence scales with the statistical edge above 50%, capped at 90%.
This ties view reliability to a testable historical property of the signal, rather than to the analyst's subjective conviction or to the signal's raw magnitude - reducing (but not eliminating) the risk of a confidently-wrong view dominating the posterior.

### Walk-forward backtest (Week 4)
 
The Week 3 pipeline (baseline weights + Black-Litterman) is re-run **fresh at every quarterly rebalance date** from 2021-01-01 to 2026-07-01 (23 periods), using only information known strictly before each date:
 
- **Active universe:** looked up from the point-in-time membership table for that specific date, not the current 30 constituents.
- **Estimation window:** a rolling 2-year lookback of prices ending strictly before the rebalance date (no data on or after that date is used).
- **Benchmark universe:** equal-weight and market-cap-weight use all active members with an available pre-rebalance price; the market-cap benchmark also requires a shares snapshot value.
- **Optimizer sample:** Markowitz and Black-Litterman use active stocks with at least 126 observations in the estimation window and a complete common price panel.
- **Momentum eligibility:** only momentum-based views use the separate 253-observation threshold, checked again at every rebalance date.
- **Market cap:** computed from the price known before each rebalance date and a frozen outstanding-shares snapshot. The same snapshot is used throughout the historical run, so it improves reproducibility but is not point-in-time share data.
- **Risk aversion (δ):** re-estimated from the VN30-Index using only its price history strictly before the rebalance date.
- **Risk-free rate:** defaults to 3.5% from `src/config.py` and is passed to both optimization and evaluation.
- **View confidence simplification:** unlike the one-off Week 3 hit-rate validation, view confidence in the backtest loop is fixed at 50% for every view at every period, rather than re-running the full hit-rate backtest at each of the 23 rebalance dates (computationally expensive). This is a documented simplification, not an oversight - see Limitations.
- **Transaction costs:** turnover-based, using a 0.2% brokerage fee on both buys and sells, plus an additional 0.1% sell tax (VN market rule) applied only to sell transactions.
- **Portfolio return sampling:** each holding-period return uses the first and last available processed closing-price rows inside the rebalance interval. A security with a missing endpoint return contributes zero for that interval. The equity curve and drawdowns are therefore sampled at quarterly endpoints and do not capture intra-quarter troughs.
- **Rebalance gaps:** if the shared allocation step cannot form a valid optimizer universe, that interval is skipped for all four strategies and reported to the console; inspect the result dates/log before interpreting metrics.
- **Turnover and costs:** the first portfolio allocation has no entry fee. Later transaction costs and the reported one-way turnover compare each target weight vector with the previous target vector; they do not adjust for weight drift during the holding period.
- **Partial final interval:** the backtest adds the final processed price date as an exit point, even when it is between quarter starts. CAGR uses the elapsed calendar time for that shortened final interval. Volatility, Sharpe, Sortino, VaR/CVaR and bootstrap metrics rescale that last return to the median full-quarter horizon when it is at least 10% shorter than a normal interval. Complete-quarter metrics remain compatible with the committed baseline.
## Legacy Results (Week 4 reference, pre-refactor)

The table below records the committed notebook baseline. It predates the pipeline and its universe-rule fix, so it is a comparison reference, not a result generated by the current scripts. The new backtest results have not been regenerated because the required outstanding-shares snapshot is not yet present.
 
Backtest period: 2021-01-01 to 2026-07-01, quarterly rebalancing, 23 periods, net of transaction costs.
 
| Strategy | CAGR | Volatility | Sharpe | Max Drawdown | Calmar |
|---|---|---|---|---|---|
| Equal-weight | 10.1% | 18.5% | 0.424 | -29.9% | 0.338 |
| Market-cap-weight | 10.0% | 20.5% | 0.392 | -30.5% | 0.327 |
| Markowitz (max-Sharpe) | 10.3% | 48.4% | 0.364 | -68.6% | 0.151 |
| Black-Litterman | 17.2% | 30.4% | 0.547 | -27.4% | 0.627 |
 
### Portfolio concentration (Herfindahl index)
 
Pure Markowitz mean-variance optimization repeatedly produced extreme concentration throughout the backtest, with its Herfindahl index exceeding 0.5 in roughly a third of the 23 rebalance periods, peaking near 1.0 in early 2023 (essentially a single-stock portfolio) and again near 0.9 in mid-2024. This directly explains Markowitz's -68.6% maximum drawdown, which had not recovered by the end of the backtest window: at the 2024-01-01 rebalance specifically, 84.3% of the portfolio was allocated to a single stock (FPT), driven by a noisy short-window covariance estimate that made the optimizer treat it as a near risk-free bet.
 
Black-Litterman, by anchoring expected returns to the market-implied equilibrium prior before incorporating momentum-based views, kept concentration substantially lower for most of the backtest (Herfindahl index typically 0.05-0.10) - notably, at the same 2024-01-01 rebalance where Markowitz went to 84% FPT, FPT was *also* one of Black-Litterman's momentum-selected views, yet the model did not concentrate the portfolio around it, illustrating how the equilibrium anchor tempers extreme single-view bets even when both methods are fed the same underlying signal. Concentration did rise later in the backtest (peaking around 0.41 in early 2026), driven by momentum views repeatedly favoring a correlated pair of stocks (VIC, VHM) for four consecutive quarters - still far below Markowitz's peak, but a correlated-position risk worth flagging given the two stocks' shared group affiliation.
 
⚠️ **Preliminary.** Black-Litterman's outperformance coincides with a small number of large, sustained trends captured by its momentum views (FPT 2022-2025, VIC/VHM 2025-2026) and uses fixed 50% view confidence rather than per-period hit-rate validation. With only 23 rebalance periods, the statistical significance of any performance difference between strategies is low. The Week 5 notebook contains initial robustness work; `scripts.evaluate` now exports confidence-sensitivity tables for repeatable review. Alternative lookback windows and concentrated positions still need explicit stress tests before drawing final conclusions.

## Data Quality & Limitations
 
- **ROS (FLC Faros):** removed from VN30 at the regular 2021-02-01 review, later force-delisted entirely from HOSE on 2022-09-05. Price series is legitimately sparse/truncated after delisting - excluded from any period where it wasn't an active VN30 constituent via the point-in-time membership table.
- **VPL (Vinpearl):** re-listed on HOSE on 2025-05-13 after an 14-year absence; price history before this date is legitimately unavailable (leading NaN), not a data error.
- **SSB (SeABank):** listed on HOSE on 2021-03-24; missing rate (~29.6%) is consistent with the pre-listing period and confirmed against the actual listing date.
- **Short gaps (<1% missing) in BCM, LPB, POW, BSR, VIB, GVR, DGC, ACB, SHB:** forward-filled with a 5-trading-day limit (`ffill(limit=5)`) to reflect short trading suspensions/holidays, without masking longer, more meaningful gaps.
- **Membership change sourcing:** effective dates and ADD/REMOVE events were collected via AI-assisted web search across financial news sources (Vietstock, VnEconomy, CafeF, DNSE, etc.) and cross-checked for logical consistency (ADD/REMOVE balance per period, no double-adds without an intervening remove). Not all periods have been verified against original HOSE decision documents - treat pre-2023 events as reasonably reliable but not certified against primary sources.
- **Outlier returns (>30%/day):** flagged programmatically during processing; each occurrence should be manually reviewed for corporate actions (stock splits, dividends) vs. genuine data errors before being used in optimization.
- **View confidence in the Black-Litterman step is a modeling choice, not ground truth:** the hit-rate validation only checks whether the momentum *signal* has historically had a statistical edge - it does not guarantee any individual view is correct going forward. `scripts.evaluate` exports confidence sensitivity; regenerate those results after the share snapshot is available.
- **Market-cap-weight and market-implied prior returns use a frozen current outstanding-shares snapshot, not historical share counts** - reproducible, but a look-ahead limitation for historical market caps.
- **Backtest view confidence is fixed at 50% for every period**, not re-validated via hit-rate at each rebalance date (computationally expensive to repeat 23 times) - a real simplification relative to the Week 3 one-off validation.
- **Backtest sample size is small (23 quarterly rebalances)** - any observed performance ranking between strategies should be treated as suggestive, not statistically conclusive; the evaluator exports bootstrap Sharpe intervals.
- **Black-Litterman's late-backtest concentration (VIC, VHM, ~2025-2026)** reflects two related, correlated stocks rather than a diversified set of momentum winners - a risk not fully captured by the Herfindahl index alone, since it doesn't account for cross-asset correlation.

## Roadmap

| Sprint | Notebook | Status |
|---|---|---|
| Data collection & PIT universe construction | `01_data_collection.ipynb` | ✅ Done |
| Baseline allocation (Equal-weight, Market-cap-weight, Markowitz mean-variance) | `02_baseline_models.ipynb` | ✅ Done |
| Advanced allocation (Black-Litterman, momentum-based views with hit-rate-validated confidence) | `03_advanced_allocation.ipynb` | ✅ Done |
| Walk-forward backtest engine with transaction costs | `04_backtest_engine.ipynb` | ✅ Done |
| Reproducible pipeline and sanity checks | `src/`, `scripts/`, `tests/` | ✅ Initial implementation; backtest snapshot still required |

## Requirements
 
See the pinned versions in `requirements.txt`. Python 3.10 or newer is required for vnstock 6.
 
## Author
 
Built as part of a personal portfolio project ahead of Data Analyst / Data Scientist and Quant Research internship applications.

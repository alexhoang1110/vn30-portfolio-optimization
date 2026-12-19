# VN30 portfolio study

## Question and design

This study compares equal-weight, market-cap, Markowitz and Black–Litterman portfolios on historical VN30 baskets. Prices span January 2019 through July 1, 2026. The walk-forward run spans January 1, 2021 through July 1, 2026, with 23 endpoints and 22 holding intervals. Estimation prices and index history exclude the rebalance date and later dates.

## Methods

- Each rebalance uses a common eligible subset of the historical basket. Stocks need at least 126 observations in the preceding two years, a sufficiently recent price and a positive share estimate available before the rebalance. The optimizers use a common complete price sample. The processed panel permits forward filling up to five rows.
- Share counts are inferred from FHSC quarterly `market_cap / pb / book_value_per_share`. The promoted history uses report-end as a proxy for the effective date and a 60-day publication lag when actual filing dates are missing. The selector requires both dates to precede the rebalance. These are estimated dates and counts, so the run cannot be considered fully point-in-time verified.
- Market-cap weights use the last available pre-rebalance price and the selected share estimate. Equal-weight assigns equal weights to the common eligible universe.
- Markowitz maximizes Sharpe using historical expected returns and Ledoit–Wolf covariance shrinkage. Black–Litterman uses the market-implied prior and dampened 12-month momentum views on up to five stocks, with 50% confidence in the main run. Minimum volatility is used if no forecast exceeds the risk-free rate.
- The annual risk-free rate is 3.5%. Costs use a 0.2% brokerage fee on buys and sells plus a 0.1% sell tax. Initial allocation is free. Costs compare target weights without intervening drift.

## Results

| Strategy | CAGR | Volatility | Sharpe | Max drawdown | Mean HHI |
|---|---:|---:|---:|---:|---:|
| Equal-weight | 12.28% | 18.73% | 0.527 | -28.59% | 0.033 |
| Market-cap | 8.43% | 17.97% | 0.344 | -29.52% | 0.054 |
| Markowitz | 11.30% | 48.41% | 0.382 | -69.41% | 0.501 |
| Black–Litterman | 16.22% | 29.63% | 0.524 | -26.96% | 0.175 |

Black–Litterman achieved the highest CAGR in this run. Equal-weight had a slightly higher Sharpe and substantially lower volatility and concentration. Markowitz had the largest endpoint drawdown and highest average concentration. Market-cap had the lowest volatility and CAGR. Mean target-weight turnover was 37.83% for Black–Litterman, 39.08% for Markowitz, 7.07% for market-cap and 2.06% for equal-weight.

Across 22 allocations, 659 of 660 member-rebalance observations were selected. ROS was excluded on January 1, 2021 for lack of pre-rebalance prices. Markowitz reached an HHI of 1.000 in at least one allocation, indicating a single-stock portfolio. Its maximum endpoint drawdown occurred on January 1, 2024 and had not recovered by the study end. The July 1, 2026 share-coverage panel selects 2026-Q1 estimates dated available May 30 under the assumed lag. July 1 is the final backtest exit endpoint.

The Black–Litterman bootstrap Sharpe interval was approximately -0.407 to 1.265. Equal-weight's interval was -0.304 to 1.455. Market-cap and Markowitz intervals were -0.504 to 1.265 and -0.458 to 1.261, respectively. All four include zero. These resampled quarterly results do not establish a persistent advantage.

| Black–Litterman confidence | CAGR | Volatility | Sharpe |
|---|---:|---:|---:|
| 30% | 13.46% | 24.96% | 0.483 |
| 50% | 16.22% | 29.63% | 0.524 |
| 70% | 18.81% | 34.93% | 0.546 |

Higher confidence increased both CAGR and volatility over this sample. The sensitivity comparison uses the same historical period and provides no independent holdout.

## Data assumptions and limitations

- The promoted history contains 1,227 estimated observations for 42 symbols. The quarterly coverage panel has one missing record for ROS on January 1, 2021. Saved ROS prices cover June–August 2022, after its recorded removal, so it is excluded from the investable universe. CII was removed in August 2019 and is absent from the study baskets.
- The latest FHSC ratio/listing checks for VRE, KDC, EIB, CTD, MWG, PNJ, DPM and DGC round to 0.0% difference despite positive treasury shares. These checks use 2026-Q3 observations outside the study window and share a provider. MSN, SBT and SHB differ by about +5.11%, +2.31% and +0.40%. Historical counts remain unverified.
- Share changes can appear near ex-rights dates. MBB's 2021-Q3 estimate rose about 35%, consistent with the July stock dividend. NVL's June 2021 ex-date was followed by estimated changes of +9.68% in Q2 and +36.23% in Q3. The precise issuance timing cannot be established from the ratio data. See the [MB annual report](https://webcdn.mbbank.com.vn/public/media/f90b3db9-8bdd-43f0-a159-953a42807852.pdf#page=49) and [Novaland announcement](https://www.novaland.com.vn/nvl-phat-hanh-co-phieu-thuong-va-chia-co-tuc-bang-co-phieu-voi-tong-ty-le-thuc-hien-du-kien-toi-da-len-den-60).
- A fixed lag can precede a late filing, and revised provider data may contain later information. Both can introduce look-ahead bias. Actual filings and corporate-action dates are needed to verify the history.
- Membership was reconstructed from a saved anchor and event list. Some older events still need verification against original HOSE decisions. Price adjustment and corporate-action consistency remain unverified. The [download manifest](../data/raw/vn30_download_manifest.json) records DNSE prices and a saved ROS fallback.
- Drawdowns are measured at quarterly endpoints and can miss intraperiod losses. The small sample and target-weight cost model limit interpretation.

## Conclusion

Black–Litterman led by CAGR under the stated assumptions. Equal-weight offered similar Sharpe with lower volatility and concentration. The results are sensitive to estimated share history and model settings. Verify filings, membership and price adjustments before drawing stronger conclusions.

## Outputs

See [metrics](../data/processed/metrics_summary.csv), [backtest values](../data/processed/backtest_results.csv), [weights](../data/processed/allocation_weights.csv), [coverage](../data/processed/universe_coverage.csv), [share coverage](../data/processed/vn30_shares_by_rebalance.csv), [turnover](../data/processed/turnover.csv), [sensitivity](../data/processed/confidence_sensitivity_summary.csv) and [charts](../outputs/).

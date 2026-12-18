# VN30 portfolio study

## Question and design

This study compares four allocation methods on the saved VN30 history. The aim is to demonstrate a reproducible walk-forward research process and examine the trade-off between return, risk and concentration.

Prices span January 2019 through July 1, 2026. The backtest uses a rolling two-year estimation window and quarterly dates from January 1, 2021 through July 1, 2026. There are 23 portfolio-value endpoints and 22 holding intervals. Estimation prices and index history exclude the rebalance date and later dates.

## Methods

- Equal-weight assigns equal weights to available active constituents.
- Market-cap weights use the last available pre-rebalance price and the frozen FHSC share snapshot.
- Markowitz maximizes Sharpe using historical expected returns and Ledoit–Wolf covariance shrinkage.
- Black–Litterman combines a market-implied prior with dampened 12-month momentum views on up to five stocks. View confidence is fixed at 50% in the main run.
- When no expected asset return exceeds the risk-free rate, the optimizer uses a minimum-volatility portfolio for that rebalance. Black–Litterman used this fallback on January 1, 2023.
- The annual risk-free rate is 3.5%. Transaction costs use a 0.2% brokerage fee on buys and sells plus a 0.1% sell tax. The first allocation is free. Costs compare target weights and do not account for weight drift.

## Results

| Strategy | CAGR | Volatility | Sharpe | Max drawdown | Mean HHI |
|---|---:|---:|---:|---:|---:|
| Equal-weight | 12.22% | 18.72% | 0.524 | -28.59% | 0.033 |
| Market-cap | 12.07% | 21.10% | 0.479 | -30.76% | 0.061 |
| Markowitz | 11.16% | 48.40% | 0.380 | -69.56% | 0.500 |
| Black–Litterman | 24.68% | 39.41% | 0.646 | -30.81% | 0.269 |

Black–Litterman had the highest CAGR in this simulation, with more volatility and concentration than equal-weight. Markowitz showed substantial concentration and the largest endpoint drawdown. The Black–Litterman bootstrap Sharpe interval is approximately -0.179 to 1.434. The bootstrap resamples the observed period returns and does not establish a persistent advantage.

| Black–Litterman confidence | CAGR | Volatility | Sharpe |
|---|---:|---:|---:|
| 30% | 25.91% | 34.20% | 0.736 |
| 50% | 24.68% | 39.41% | 0.646 |
| 70% | 27.32% | 44.67% | 0.654 |

The confidence comparison uses the same historical period. It is a sensitivity analysis and does not provide an independent holdout.

## Limitations

- The December 2026 share snapshot is applied to earlier dates. Market-cap weights and the Black–Litterman prior can therefore contain information unavailable at the time.
- Membership changes were reconstructed from a saved anchor and event list. Some earlier events lack verification against original HOSE decisions.
- Returns use available closing prices at interval endpoints. The adjustment basis for dividends and corporate actions has not been independently verified. A missing endpoint return is treated as zero for that holding.
- Drawdowns are measured at quarterly endpoints and can miss losses within a quarter. The cost model uses target weights without intervening drift.
- The sample has few quarterly intervals. Several confidence settings were examined, so the ranking is sensitive to the chosen period and settings.
- The original download manifest is absent. The documented price and index sources are KBS and VCI via vnstock. The share file identifies FHSC and its snapshot date.

## Conclusion

The pipeline reproduces the saved historical study offline and compares the strategies under common assumptions. Black–Litterman performed best by CAGR in this run, while equal-weight had lower volatility and concentration. The results illustrate the effect of model inputs and portfolio concentration. Historical share counts and further membership and price verification would strengthen the comparison.

## Outputs

See [metrics](../data/processed/metrics_summary.csv), [backtest values](../data/processed/backtest_results.csv), [weights](../data/processed/allocation_weights.csv), [turnover](../data/processed/turnover.csv), [sensitivity](../data/processed/confidence_sensitivity_summary.csv) and [charts](../outputs/).
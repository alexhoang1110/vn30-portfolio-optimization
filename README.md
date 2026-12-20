# VN30 Portfolio Optimization

A reproducible Python research pipeline comparing four portfolio strategies.<br>
Walk-forward backtests use historical VN30 membership from 2021 to July 2026.<br>
Black–Litterman achieved 16.22% CAGR versus 12.28% for equal-weight.<br>
Equal-weight had a slightly higher Sharpe and lower volatility.<br>
Black–Litterman’s lead depended heavily on VIC in this sample.

![Cumulative portfolio value](outputs/cumulative_returns.png)

## Key findings

| Strategy | CAGR | Volatility | Sharpe | Sortino | Max drawdown | VaR 95% | CVaR 95% |
|---|---:|---:|---:|---:|---:|---:|---:|
| Equal-weight | 12.28% | 18.73% | 0.527 | 0.998 | -28.59% | -7.07% | -12.54% |
| Market-cap | 8.43% | 17.97% | 0.344 | 0.604 | -29.52% | -7.66% | -12.13% |
| Markowitz | 11.30% | 48.41% | 0.382 | 0.693 | -69.41% | -21.71% | -36.28% |
| Black–Litterman | 16.22% | 29.63% | 0.524 | 1.315 | -26.96% | -13.05% | -14.51% |

Black–Litterman led by CAGR and Sortino. Equal-weight had lower concentration and less severe estimated tail returns. The results use 22 quarterly holding intervals and a 3.5% annual risk-free rate. VaR and CVaR are signed quarterly return estimates. Drawdowns between endpoints are not captured. See the [metrics](data/processed/metrics_summary.csv) and [research report](docs/research_report.md) for definitions and uncertainty.

VIC contributed 0.897 more units of terminal wealth to Black–Litterman than to equal-weight per unit of starting wealth. The total gap was 0.395 units. Removing VIC, SSI and CTG and rerunning all strategies reduced Black–Litterman CAGR to 2.73%, versus 10.75% for equal-weight. This [exclusion test](data/processed/exclusion_summary.csv) selects names with hindsight. The [paired bootstrap](data/processed/paired_bootstrap.csv) gives a 95% interval of -0.669 to 0.500 for the Sharpe difference. The sample offers no clear evidence of a persistent advantage. See the [wealth attribution](data/processed/wealth_attribution.csv) for the breakdown.

## Methodology

- The quarterly backtest uses a common eligible subset of each historical basket and strictly pre-rebalance estimation data.
- Markowitz uses historical returns and shrinkage covariance. Black–Litterman combines a market-implied prior with dampened momentum views.
- The simulation includes brokerage fees and sell tax. Costs use changes in target weights. See the [research report](docs/research_report.md) for execution assumptions.

## Limitations

Historical share estimates use a 60-day publication lag when filing dates are missing, which can introduce look-ahead bias. Some membership events and price adjustments need verification. ROS lacks the required price history and was excluded at the first rebalance. The study does not establish outperformance of the VN30 index. See [data assumptions](docs/data_assumptions.md) and [universe coverage](data/processed/universe_coverage.csv).

## Documentation

- [Reproduce the study](docs/reproduce.md) includes environment setup, PowerShell commands and tests.
- [Data refresh and automation](docs/data_refresh.md) covers optional downloads and the manual workflow.
- [Research report](docs/research_report.md) and [share history](docs/shares_history.md) explain the methods and data.

After dependencies are installed, reproducing the study from saved data requires no provider credentials. Installing dependencies may require internet access.

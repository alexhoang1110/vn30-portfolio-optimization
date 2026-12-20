# VN30 pipeline project

This repository is being rebuilt from its research notebooks into a reproducible Python batch pipeline.

## Project rules

- Keep reusable logic in `src/`; keep `scripts/` as small command-line entry points.
- Treat `data/raw/` as versioned inputs. Processing from these files must work offline.
- Do not call live market APIs during backtests. Downloaded inputs, including outstanding shares, must be saved as snapshots with their source and as-of date.
- Never hard-code, print, or commit API credentials. Vnstock 6 uses provider-specific credentials; configure them through the provider keyring or environment, not notebook code.
- Research notebooks are retained locally as reference material and excluded from Git.
- Use point-in-time VN30 membership and keep all calculations before a rebalance date free of that date's and future prices.
- Use the single risk-free-rate setting from `src/config.py` throughout backtests and evaluation.

## Current external action

The exposed Vnstock account key was rotated at the provider on 2026-12-20, invalidating the old key. It remains in historical notebooks in public Git history. No history rewrite has been performed. Configure the replacement key outside the repository wherever it is needed.

## Current data and tool state

- The current-members anchor and reviewed membership events only reach 2026-07-01. Review later changes before refreshing prices or the current basket.
- `data/raw/vn30_outstanding_shares.csv` is present as a 51-symbol FHSC snapshot dated 2026-12-16. `data/raw/vn30_download_manifest.json` is absent; regenerate provenance before relying on the deployment workflow.
- The frozen offline study runs through 2026-07-01. The later share snapshot introduces look-ahead in market-cap weights and the Black–Litterman prior. Document this limitation when reporting results.
- Graphify currently indexes `alexhoang1110/stoxx50-esg-scoring-pipeline`, not this repository. The user must enable `alexhoang1110/vn30-portfolio-optimization` in Graphify's Repositories page before using its code graph here.
- FHSC requires an allowlisted source IP. Download locally from an allowlisted machine; the GitHub-hosted workflow must only process already-versioned snapshots offline.

## Development

- Run the local sanity suite with `python -m unittest discover -s tests -v`.
- Do not run a downloader unless the user has configured the required provider credentials and explicitly asks for a data refresh.
- Deployment target is the manual, offline GitHub Actions workflow in `.github/workflows/vn30-batch.yml`. Keep it manual while membership history requires review; do not rely on it until a full end-to-end run succeeds.

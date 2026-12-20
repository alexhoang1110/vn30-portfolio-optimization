# Data refresh and automation

Run commands from the repository root. Refreshes replace saved inputs. Review membership and back up raw data first.

The [download manifest](../data/raw/vn30_download_manifest.json) records DNSE prices and index data, with a saved ROS price fallback. It also records the preserved FHSC share snapshot. The historical share estimates have a separate [candidate manifest](../data/raw/vn30_shares_crawl_candidates.manifest.json).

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

Omitting `--keep-shares` also refreshes the share snapshot using FHSC. `python -m scripts.build_data --download-shares-only` refreshes only that snapshot. FHSC access requires an allowlisted source IP. DNSE prices do not supply historical outstanding-share counts. The default study uses the separate [dated share history](shares_history.md), whose estimated availability dates can introduce look-ahead bias.

The [manual workflow](../.github/workflows/vn30-batch.yml) processes versioned inputs offline and checks for the share history and download manifest. Review the estimated share dates and membership before relying on its results.

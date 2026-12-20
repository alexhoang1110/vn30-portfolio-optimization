# Reproduce the study

Run these commands from the repository root.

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

Installation may require network access. The commands after installation process saved inputs offline. The default uses the [dated share history](shares_history.md), which contains estimated availability dates. Explicit `--shares-mode snapshot` reproduces the legacy approach and carries additional look-ahead risk.

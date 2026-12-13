# First run, 2026-12-01 to 2026-12-11 (not the scored run)

These are the public records of the first nine sessions exactly as the record
job last wrote them, copied here on 2026-12-13 before the run was restarted.
Nothing in this folder is edited by hand or rewritten afterwards.

| File | Contents |
|---|---|
| `equity_curve.csv`, `equity_curve.png` | Daily equity from the 2026-11-30 baseline through 2026-12-11 |
| `trades.csv` | Every fill from 2026-11-30 through 2026-12-11 |
| `metrics.json`, `STATUS.md` | The report as of 2026-12-11: -0.010% since the start, maximum drawdown 0.039%, Sharpe ratio -0.95 |

The decision journals for those sessions stay in [`../runs/`](../runs/).

Why the run was restarted, and what changed, is in
[`docs/DEFENSIVE_CARRY.md`](../../docs/DEFENSIVE_CARRY.md) under "Restart on
14 December". In short: over these nine sessions the reserve earned about $97
and the sector sleeve lost about $107 while the market fell about 3%, the
sleeve was halved, and, as on 1 December, a parameter change means the 30
sessions start again. The scored run is 2026-12-14 onward.

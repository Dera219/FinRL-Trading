# Run journals

Written by the `paper-trade` workflow. Nothing here is edited by hand.

| File | Contents |
|---|---|
| `<date>.json` | The session's decision journal: signals, target weights, the order plan, fills, the account before and after, the configuration fingerprint, the commit that ran and how the run was started. Once a session is finished this file is never rewritten. |
| `<date>.attempts.jsonl` | One line for every start of the trading job that day while the market was open and the run had begun, including the attempts that found the session already done. Dry runs and starts that stopped for a closed market or before the start date are not listed. |

`started_by.origin` is `github-schedule` (GitHub's scheduler), `backup-timer` (the second clock in
[`deploy/backup_trigger/`](../../deploy/backup_trigger/)) or `manual`. `started_by.run_id` is the GitHub
Actions run: `https://github.com/Dera219/FinRL-Trading/actions/runs/<run_id>`.

The scored run starts on 2026-12-14. `2026-11-30.json` records the first trades, and the journals from
`2026-12-01` to `2026-12-11` are a first run of nine sessions, each under a higher risk target; see
"Restart on 1 December" and "Restart on 14 December" in
[`docs/DEFENSIVE_CARRY.md`](../../docs/DEFENSIVE_CARRY.md). The first run's other records are in
[`../first_run_2026-12-01_to_2026-12-11/`](../first_run_2026-12-01_to_2026-12-11/). Dry runs write nothing here.

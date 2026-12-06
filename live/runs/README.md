# Run journals

Written by the `paper-trade` workflow. Nothing here is edited by hand.

| File | Contents |
|---|---|
| `<date>.json` | The session's decision journal: signals, target weights, the order plan, fills, the account before and after, the configuration fingerprint, the commit that ran and how the run was started. Once a session is finished this file is never rewritten. |
| `<date>.attempts.jsonl` | One line for every start of the trading job that day while the market was open and the run had begun, including the attempts that found the session already done. Dry runs and starts that stopped for a closed market or before the start date are not listed. |

`started_by.origin` is `github-schedule` (GitHub's scheduler), `backup-timer` (the second clock in
[`deploy/backup_trigger/`](../../deploy/backup_trigger/)) or `manual`. `started_by.run_id` is the GitHub
Actions run: `https://github.com/Dera219/FinRL-Trading/actions/runs/<run_id>`.

The scored run starts on 2026-12-01. `2026-11-30.json` records the first trades, made the day before
under a higher risk target; see "Restart on 1 December" in
[`docs/DEFENSIVE_CARRY.md`](../../docs/DEFENSIVE_CARRY.md). Dry runs write nothing here.

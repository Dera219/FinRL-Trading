# Run journals

Written by the `paper-trade` workflow. Nothing here is edited by hand.

| File | Contents |
|---|---|
| `<date>.json` | The session's decision journal: signals, target weights, the order plan, fills, the account before and after, the configuration fingerprint, the commit that ran and how the run was started. Once a session is finished this file is never rewritten. |
| `<date>.attempts.jsonl` | One line for every start of the trading job that day, including the attempts that found the session already done. |

`started_by.origin` is `github-schedule` (GitHub's scheduler), `backup-timer` (the second clock in
[`deploy/backup_trigger/`](../../deploy/backup_trigger/)) or `manual`. `started_by.run_id` is the GitHub
Actions run: `https://github.com/Dera219/FinRL-Trading/actions/runs/<run_id>`.

The first session is 2026-11-30. Dry runs write nothing here.

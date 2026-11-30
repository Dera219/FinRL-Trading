# Backup starter for the scheduled workflows

GitHub's scheduler is best-effort. On 2026-11-27, the day the workflows were
installed, the first scheduled `paper-record` run (21:30 UTC) never started.
A dropped trading slot would cost a session, so a second, independent clock
was added before the first trading day.

A systemd timer on a separate always-on machine runs `trigger.py` fifteen
minutes after each scheduled slot. If GitHub started a scheduled run for that
slot, it does nothing. If not, it starts the same workflow through the GitHub
API (`workflow_dispatch`, with `dry_run=false` and `origin=backup-timer` for the
trading job, so the run journal records that the timer started it).

What it is not:

- It holds no broker keys. Those stay in the repository's encrypted secrets.
- It makes no decision. The workflow, the strategy and its configuration are
  the ones in this repository.
- It cannot trade twice. A second start for a session finds that session's
  journal or orders and stops (`already_ran` / `already_traded`).

No person is involved in any run.

## Install

```bash
mkdir -p ~/finrl-backup-trigger ~/.config/systemd/user ~/.config/ai4finance
cp trigger.py ~/finrl-backup-trigger/
cp finrl-backup@.service finrl-backup-trade.timer finrl-backup-record.timer ~/.config/systemd/user/
# a fine-grained token: this repository only, "Actions: read and write"
install -m 600 /dev/stdin ~/.config/ai4finance/github_token   # paste, then Ctrl-D
systemctl --user daemon-reload
systemctl --user enable --now finrl-backup-trade.timer finrl-backup-record.timer
loginctl enable-linger "$USER"
```

Times are written in New York time, so daylight saving needs no edit.
Logs: `journalctl --user -u 'finrl-backup@*'`.

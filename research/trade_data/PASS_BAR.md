# Pass bar, written 2026-12-09 before any result was seen

A trade-data signal passes only if, against Defensive Carry as configured
(fingerprint 71b014db16d8), in BOTH periods (2017-01-03 to 2022-12-30 with BIL
as the reserve, and 2023-01-03 to 2026-11-25 with real BOXX), at 2 bps AND at
10 bps per trade:

1. Sharpe at 0% is at least 0.10 higher;
2. maximum drawdown is no worse;
3. the 95th percentile of 30-session drawdowns is no worse;
4. the median 30-session Sharpe is no lower.

Four signals are tested, so one passing by luck is plausible; a pass is a
candidate for a disclosed second version after session 30, not proof.
Only split-invariant inputs are used (dollar volume, trade count, VWAP / close),
each read through the previous session, as the live run would see them.

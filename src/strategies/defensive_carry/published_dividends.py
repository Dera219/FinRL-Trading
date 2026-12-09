"""Ex-dividend dates the fund issuer has published in advance.

The broker's dividend feed lists a distribution only once it is declared, which
for these funds can be as late as the session before the ex-date, after the
morning run has decided. The issuer publishes its regular ex-dates for the year
in advance, so they are kept in ``published_ex_dates.json`` and used alongside
the feed: the strategy steps aside if either source lists the date.

Where the feed already lists a distribution for a fund close to a published
date, the feed wins: the published date is dropped for that fund, so a schedule
change by the issuer can never make the strategy step aside on the wrong day.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path
from typing import Dict, Iterable, List, Mapping, Sequence

PUBLISHED_FILE = Path(__file__).with_name("published_ex_dates.json")
# A feed date this close to a published one is taken to be the same distribution.
SAME_DISTRIBUTION_DAYS = 10


def load_published(path: Path = PUBLISHED_FILE) -> Dict[str, List[date]]:
    """The published ex-dates, by symbol. A missing file means none."""
    if not path.exists():
        return {}
    raw = json.loads(path.read_text())
    table = raw.get("ex_dates", {}) if isinstance(raw, dict) else {}
    return {str(symbol): sorted(date.fromisoformat(day) for day in days) for symbol, days in table.items()}


def merge_ex_dates(
    feed: Mapping[str, Iterable[date]],
    published: Mapping[str, Iterable[date]],
    symbols: Sequence[str],
    start: date,
    end: date,
) -> tuple[Dict[str, List[date]], Dict[str, List[date]]]:
    """Feed dates plus published dates in ``[start, end]`` that the feed does not yet cover.

    Returns the merged table and, separately, the published dates that were
    added, so the journal can show where each step-aside came from.
    """
    merged: Dict[str, List[date]] = {symbol: sorted(set(feed.get(symbol, []))) for symbol in symbols}
    added: Dict[str, List[date]] = {}
    for symbol in symbols:
        feed_dates = merged[symbol]
        for day in published.get(symbol, []):
            if not start <= day <= end:
                continue
            window = timedelta(days=SAME_DISTRIBUTION_DAYS)
            if any(abs(other - day) <= window for other in feed_dates):
                continue  # the feed lists this distribution: its date is the one used
            added.setdefault(symbol, []).append(day)
        if symbol in added:
            merged[symbol] = sorted(set(feed_dates) | set(added[symbol]))
    return merged, added

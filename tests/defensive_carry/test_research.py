"""The script that produces every backtest table in the documentation."""

from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd
import pytest

from src.strategies.defensive_carry import research
from src.strategies.defensive_carry.market_data import Split

from .conftest import SLEEVE, make_prices


def research_prices(sessions=400, end="2026-11-25", reserve_from=None):
    """Sleeve + reserve + proxy + benchmark; the reserve can start late, as BOXX did."""
    frame = make_prices(symbols=SLEEVE + ("RSV", research.PROXY_SYMBOL, research.BENCHMARK), sessions=sessions, end=end)
    steps = np.full(sessions, 1.0 + 0.02 / 252)
    frame[research.PROXY_SYMBOL] = 90.0 * np.cumprod(steps)
    if reserve_from is not None:
        frame.loc[frame.index < frame.index[reserve_from], "RSV"] = np.nan
    return frame


def test_proxy_dividends_are_put_on_the_current_share_basis():
    dividends = [("BIL", date(2020, 1, 2), 0.30), ("BIL", date(2024, 1, 2), 0.20)]
    splits = [Split("BIL", date(2022, 6, 1), 1.0, 2.0)]                 # 2-for-1: old shares were worth double
    series = research.proxy_dividend_series(dividends, splits)
    assert series[pd.Timestamp("2020-01-02")] == pytest.approx(0.15)
    assert series[pd.Timestamp("2024-01-02")] == pytest.approx(0.20)
    assert research.proxy_dividend_series([], []).empty


def test_reserve_history_follows_the_proxy_total_return_until_the_reserve_exists():
    closes = research_prices(sessions=60, reserve_from=30)
    first_real = closes.index[30]
    dividend_day = closes.index[10]
    dividends = pd.Series({dividend_day: 0.45})
    extended = research.with_proxy_reserve(closes, "RSV", dividends)

    returns = extended["RSV"].pct_change()
    proxy = closes[research.PROXY_SYMBOL]
    proxy_return = proxy.pct_change()
    # Before the reserve exists, and on its very first close, the proxy's return is used.
    assert returns.loc[closes.index[5]] == pytest.approx(proxy_return.loc[closes.index[5]])
    assert returns.loc[first_real] == pytest.approx(proxy_return.loc[first_real])
    assert returns.loc[first_real] != 0.0
    # A dividend is added back on its ex-date: total return, not price return.
    expected = (proxy.loc[dividend_day] + 0.45) / proxy.shift(1).loc[dividend_day] - 1.0
    assert returns.loc[dividend_day] == pytest.approx(expected)
    # After that, the reserve's own price.
    real_return = closes["RSV"].pct_change()
    assert returns.loc[closes.index[45]] == pytest.approx(real_return.loc[closes.index[45]])
    assert extended["RSV"].notna().all() and extended["RSV"].iloc[0] == pytest.approx(100.0)
    assert closes["RSV"].isna().any()                                    # the input is not modified


def test_describe_matches_hand_computed_figures():
    index = pd.bdate_range("2024-01-01", periods=253)
    steady = pd.Series(np.cumprod(np.r_[1.0, np.full(252, 1.0004)]), index=index)
    row = research.describe("steady", steady)
    assert row["Variant"] == "steady"
    assert row["CAGR"] == f"{1.0004 ** 252 - 1:.2%}"
    assert row["Max DD"] == "0.00%" and row["30d gain"] == "100%" and row["30d DD worst"] == "0.00%"
    assert row["Sharpe vs reserve"] == ""
    assert row["Sortino"] == "n/a"                       # no losing day: the ratio is undefined, not a crash

    rng = np.random.default_rng(3)
    noisy = pd.Series(np.cumprod(np.r_[1.0, 1.0 + rng.normal(0.0006, 0.004, 252)]), index=index)
    against = research.describe("noisy", noisy, reserve=steady, extra="note")
    excess = (noisy.pct_change() - steady.pct_change()).dropna()
    assert against["Sharpe vs reserve"] == f"{excess.mean() / excess.std(ddof=1) * np.sqrt(252):.2f}"
    assert against["Notes"] == "note"
    assert research.describe("same", steady, reserve=steady)["Sharpe vs reserve"] == ""


def test_ablations_each_change_what_their_label_says(default_config):
    config = default_config
    assert list(research.variants(config, ablations=False)) == [research.HEADLINE]
    table = research.variants(config, ablations=True)
    assert table[research.HEADLINE] is config

    def changed(label):
        variant = table[label]
        return {
            field for field in config.__dataclass_fields__ if getattr(variant, field) != getattr(config, field)
        }

    first = "2% vol target, 25% cap, 0.25% band (the first setting)"
    assert changed(first) == {"target_vol", "max_sleeve", "rebalance_band"}
    assert changed("1% vol target, 0.25% band (traded on 2026-11-30)") == {"target_vol", "rebalance_band"}
    assert changed("1% vol target only (band unchanged)") == {"target_vol"}
    assert changed("0.5% vol target, 0.125% band (traded 2026-12-01 to 12-11)") == {"target_vol", "rebalance_band"}
    assert changed("no ex-dividend step-aside") == {"skip_ex_dividend"}
    assert changed("no drawdown governor") == {"dd_soft", "dd_hard"}
    assert changed("no trend filter (hold all sectors)") == {"use_trend_filter"}
    assert changed("sleeve alone (cash reserve)") == {"reserve_symbol"}


def test_run_period_tabulates_every_variant_against_reserve_and_benchmark(config):
    closes = research_prices()
    start = closes.index[150].date()
    period = research.run_period("title", "slug", config, closes, {}, start, ablations=True)
    labels = [row["Variant"] for row in period.rows]
    assert labels[0] == research.HEADLINE and labels[-2:] == [research.RESERVE_ALONE, "SPY, price only"]
    assert len(labels) == 11 and list(period.curves.columns) == labels
    assert period.curves.index[0] == closes.index[149]                    # the session before the start
    assert (period.curves.iloc[0] == 1.0).all()
    assert period.rows[-2]["Sharpe vs reserve"] == ""
    table = research.to_markdown(period.rows)
    assert table.splitlines()[0].startswith("| Variant | CAGR |") and len(table.splitlines()) == 13


@pytest.fixture(scope="module")
def long_data():
    """Synthetic prices over the two reported periods, with the reserve starting late."""
    sessions = len(pd.bdate_range("2016-01-04", "2026-11-25"))
    closes = research_prices(sessions=sessions)
    first_real = int(closes.index.searchsorted(pd.Timestamp("2022-12-28")))
    closes.loc[closes.index < closes.index[first_real], "RSV"] = np.nan
    dividends = pd.Series({pd.Timestamp("2019-03-01"): 0.1})
    return research.ResearchData(closes=closes, ex_dates={}, proxy_dividends=dividends)


def test_research_reports_both_periods_and_writes_checkable_evidence(config, long_data, tmp_path):
    report, periods = research.run_research(config, long_data, date(2026, 11, 25), ablations=False)
    assert [p.slug for p in periods] == ["real_reserve", "proxy_reserve"]
    assert report.startswith(f"Config {config.fingerprint()[:12]}, ")
    assert "(real RSV)" in report and "BIL total return as the reserve" in report
    assert periods[1].curves.index[-1] <= pd.Timestamp(research.PROXY_PERIOD_END)
    assert periods[0].curves.index[0] < pd.Timestamp(research.REAL_PERIOD_START)

    written = research.write_evidence(tmp_path / "out", report, periods)
    assert [p.name for p in written] == [
        "tables.md", "equity_real_reserve.csv", "equity_proxy_reserve.csv", "equity_curves.png",
    ]
    assert (tmp_path / "out" / "tables.md").read_text() == report
    saved = pd.read_csv(written[1], index_col="date", parse_dates=True)
    pd.testing.assert_frame_equal(saved, periods[0].curves.round(6), check_freq=False)
    assert written[3].stat().st_size > 10_000
    # The table can be recomputed from the saved curve alone.
    again = research.describe(research.HEADLINE, saved[research.HEADLINE].dropna())
    assert again["CAGR"] == periods[0].rows[0]["CAGR"] and again["Max DD"] == periods[0].rows[0]["Max DD"]


def test_research_needs_a_reserve(config, long_data):
    from .conftest import replace

    with pytest.raises(ValueError, match="reserve"):
        research.run_research(replace(config, reserve_symbol=None), long_data, date(2026, 11, 25), False)


def test_cli_prints_and_writes(config, long_data, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(research, "load_config", lambda path: config)
    monkeypatch.setattr(research, "load_research_data", lambda cfg, start, end: long_data)
    assert research.main(["--output-dir", str(tmp_path / "evidence")]) == 0
    out = capsys.readouterr().out
    assert research.HEADLINE in out and "wrote" in out
    assert (tmp_path / "evidence" / "equity_curves.png").exists()

    from .conftest import replace

    monkeypatch.setattr(research, "load_config", lambda path: replace(config, reserve_symbol=None))
    with pytest.raises(SystemExit, match="reserve"):
        research.main([])


def test_loading_data_needs_keys_and_uses_the_public_client_calls(config, monkeypatch):
    for name in ("APCA_API_KEY_ID", "APCA_API_KEY", "APCA_API_SECRET_KEY", "APCA_API_SECRET"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(SystemExit, match="APCA_API_KEY_ID"):
        research.load_research_data(config, date(2016, 1, 1), date(2026, 11, 25))

    closes = research_prices(sessions=80)

    class FakeClient:
        def __init__(self, key, secret, feed):
            assert (key, secret, feed) == ("k", "s", "sip")

        def fetch_raw_closes(self, symbols, start, end):
            return closes[list(symbols)]

        def fetch_splits(self, symbols, start, end):
            return []

        def fetch_ex_dividend_dates(self, symbols, start, end):
            return {symbol: [] for symbol in symbols}

        def fetch_cash_dividends(self, symbols, start, end):
            assert list(symbols) == [research.PROXY_SYMBOL]
            return [(research.PROXY_SYMBOL, date(2026, 9, 1), 0.3)]

    monkeypatch.setenv("APCA_API_KEY_ID", "k")
    monkeypatch.setenv("APCA_API_SECRET_KEY", "s")
    monkeypatch.setattr(research, "AlpacaDataClient", FakeClient)
    data = research.load_research_data(config, date(2016, 1, 1), date(2026, 11, 25))
    assert list(data.closes.columns) == list(config.all_symbols) + [research.PROXY_SYMBOL, research.BENCHMARK]
    assert data.proxy_dividends[pd.Timestamp("2026-09-01")] == pytest.approx(0.3)

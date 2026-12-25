import pandas as pd
import pytest
from data_ltf import load_ltf
from engine import run
from strategies import trend
from strategies_4h15m import h4, signals

W = ("2024-01-01", "2026-12-24")


@pytest.mark.parametrize("sym", ["BTCUSDT", "ETHUSDT"])
def test_kontrol_sama_dengan_strategi_4h(sym):
    d = load_ltf(sym, "15m")
    h = h4(d)
    h["funding"] = d.funding.resample("4h").sum()
    e4, t4 = run(h, trend(h), *W)
    e, t = run(d, signals(d), *W)
    assert len(t) == len(t4)
    assert t.masuk.tolist() == t4.masuk.tolist()
    assert t.pnl.values == pytest.approx(t4.pnl.values, rel=1e-6)


@pytest.mark.parametrize("sym", ["BTCUSDT", "ETHUSDT"])
@pytest.mark.parametrize("mode", ["langsung", "pullback", "diskon", "konfirmasi"])
def test_tanpa_lookahead(sym, mode):
    d = load_ltf(sym, "15m")
    full = signals(d, mode, fallback=True)
    assert full.long.sum() > 10
    for n in (20001, 45007, 70010, 100003):
        pd.testing.assert_frame_equal(signals(d.iloc[:n], mode, fallback=True), full.iloc[:n], check_freq=False)

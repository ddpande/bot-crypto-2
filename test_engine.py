import numpy as np
import pandas as pd
import pytest
from data import load
from engine import Config, run
from strategies import STRATEGIES

FREE = Config(fee=0, slip=0)


def mk(rows, **sigs):
    idx = pd.date_range("2024-01-01", periods=len(rows), freq="4h", tz="UTC")
    d = pd.DataFrame(rows, columns=["open", "high", "low", "close"], index=idx, dtype=float)
    d["funding"] = 0.0
    s = pd.DataFrame({k: [i in sigs.get(k, ()) for i in range(len(rows))] for k in ("long", "short", "xlong", "xshort")}, idx)
    s["atr"] = 5.0
    s.attrs = {"stop": 2.0, "trail": False}
    return d, s


def go(d, s, cfg=FREE):
    return run(d, s, "2024-01-01", "2025-01-01", cfg)


def test_long_dihitung_manual():
    d, s = mk([(100, 101, 99, 100), (100, 111, 99, 110), (110, 121, 109, 120), (120, 121, 119, 120)], long=[0], xlong=[2])
    e, t = go(d, s)  # stop 10, risiko $10 -> qty 1; masuk 100, keluar 120
    assert t.qty[0] == 1 and t.pnl[0] == 20 and e.iloc[-1] == 1020


def test_short_stop_rugi_satu_persen():
    d, s = mk([(100, 101, 99, 100), (100, 105, 99, 104), (104, 115, 103, 112)], short=[0])
    e, t = go(d, s)
    assert t.harga_keluar[0] == 110 and e.iloc[-1] == 990


def test_gap_melewati_stop_diisi_di_open():
    d, s = mk([(100, 101, 99, 100), (100, 101, 99, 100), (80, 85, 78, 82)], long=[0])
    assert go(d, s)[1].harga_keluar[0] == 80


def test_fee_dan_funding():
    d, s = mk([(100, 101, 99, 100), (100, 101, 99, 100), (100, 101, 99, 100), (100, 101, 99, 100)], long=[0], xlong=[2])
    d.iloc[1:3, 4] = 0.01  # funding candle 1 terjadi sebelum masuk, jadi hanya candle 2 yang dibayar
    e, t = go(d, s, Config(fee=0.001, slip=0))
    assert t.pnl[0] == pytest.approx(-0.2 - 1.0) and e.iloc[-1] == pytest.approx(998.8)


@pytest.mark.parametrize("sym", ["BTCUSDT", "ETHUSDT"])
@pytest.mark.parametrize("name", STRATEGIES)
def test_tanpa_lookahead_dan_pembukuan_cocok(sym, name):
    d = load(sym, "4h")
    full = STRATEGIES[name](d)
    for n in (1500, 3000, 5001, 7000):  # sinyal tidak boleh berubah bila masa depan dihapus
        pd.testing.assert_frame_equal(STRATEGIES[name](d.iloc[:n]), full.iloc[:n])
    e, t = run(d, full, "2024-01-01", "2027-01-01")
    assert len(t) > 10
    assert e.iloc[-1] - 1000 == pytest.approx(t.pnl.sum())

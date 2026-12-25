import pandas as pd
import pytest
from data_ltf import load_ltf
from engine import run
from strategies_mtf import MTF, hourly, to_ltf, trendlines
from test_engine import go, mk


def test_target_dan_stop_didahulukan():
    d, s = mk([(100, 101, 99, 100), (100, 105, 99, 104), (104, 125, 103, 122)], long=[0])
    s.attrs["tp"] = 2.0
    assert go(d, s)[1][["harga_keluar", "alasan"]].values.tolist() == [[120.0, "target"]]
    d, s = mk([(100, 101, 99, 100), (100, 125, 85, 104)], long=[0])
    s.attrs["tp"] = 2.0
    assert go(d, s)[1].alasan[0] == "stop"


def test_nilai_1h_baru_muncul_setelah_tutup():
    d = load_ltf("BTCUSDT", "5m").iloc[:600]
    h = hourly(d)
    x = to_ltf(h[["close"]], d).close
    t = pd.Timestamp("2023-09-01 05:00", tz="UTC")
    assert x[t + pd.Timedelta("50min")] == h.close[t - pd.Timedelta("1h")]
    assert x[t + pd.Timedelta("55min")] == h.close[t] == d.close[t + pd.Timedelta("55min")]


def test_garis_melewati_kedua_swing():
    low = [20, 19, 18, 17, 16, 10, 16, 17, 18, 19, 20, 19, 18, 17, 16, 15, 17, 18, 19, 20, 21, 22]
    h = pd.DataFrame({"low": low, "high": [v + 1 for v in low]}, dtype=float)
    sup, _ = trendlines(h)
    assert sup[:20].isna().all() and sup[20] == pytest.approx(17.5)  # swing di 5 (10) dan 15 (15), kemiringan 0,5


@pytest.mark.parametrize("sym", ["BTCUSDT", "ETHUSDT"])
@pytest.mark.parametrize("tf", ["5m", "15m"])
@pytest.mark.parametrize("name", MTF)
@pytest.mark.parametrize("htf", ["1h", "4h"])
def test_tanpa_lookahead(sym, tf, name, htf):
    d = load_ltf(sym, tf).iloc[:60000]
    full = MTF[name](d, htf=htf)
    for n in (9001, 20005, 33338, 50011):
        pd.testing.assert_frame_equal(MTF[name](d.iloc[:n], htf=htf), full.iloc[:n])
    e, t = run(d, full, "2024-01-01", "2027-01-01")
    assert len(t) > 10 and e.iloc[-1] - 1000 == pytest.approx(t.pnl.sum())

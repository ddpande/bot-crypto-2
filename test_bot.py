import json
import re
from urllib.parse import parse_qs, urlparse
import pandas as pd
import pytest
import requests
import brokers
from bot_core import H4, equity, new_state, step
from brokers import ApiError, PaperBroker, TestnetBroker
from data_ltf import load_ltf
from engine import run
from strategies import trend
from strategies_4h15m import h4

F = {"X": {"step": "0.001", "tick": "0.1", "min_notional": 5.0}}
SIG = {"long": False, "short": False, "xlong": False, "xshort": False, "atr": 10.0}


@pytest.mark.parametrize("sym", ["BTCUSDT", "ETHUSDT"])
def test_bot_sama_dengan_backtest(sym):
    """Bot diberi candle satu per satu; tiap trade harus sama dengan backtest 4h."""
    d = load_ltf(sym, "15m").loc[:"2026-12-23"]
    h = h4(d)
    h["funding"] = d.funding.resample("4h").sum()
    s = trend(h)
    _, want = run(h, s, "2024-01-01", "2027-01-01")
    ms = lambda i: (i.astype("int64") // 10**6).tolist()
    sigs = {t + H4: r for t, r in zip(ms(s.index.as_unit("ns")), s.to_dict("records"))}
    x = d.loc["2024-01-01":]
    st, got = new_state(1000.0, 0), []
    b = PaperBroker({sym: {"step": "0.000000000001", "tick": "0.1", "min_notional": 0.0}})
    for t, o, hi, l, c, f in zip(ms(x.index.as_unit("ns")), x.open, x.high, x.low, x.close, x.funding):
        e = t + 900_000
        step(sym, st, (t, e, o, hi, l, c), f, sigs[e] if e % H4 == 0 else None, True, b, on_trade=got.append)
    got = pd.DataFrame(got)
    want = want[want.alasan != "akhir"]
    assert len(got) == len(want) > 100
    assert got.pnl.values == pytest.approx(want.pnl.values, rel=1e-6, abs=1e-6)
    assert got.harga_masuk.values == pytest.approx(want.harga_masuk.values)


def bar(i, o=100, h=101, l=99, c=100, n=60_000):
    return (i * n, (i + 1) * n, o, h, l, c)


def test_setelah_mati_tidak_masuk_terlambat_tapi_stop_tetap_jalan():
    st, msgs, tr = new_state(1000.0, 0), [], []
    st["pending"] = {**SIG, "long": True, "t": 0}
    step("X", st, bar(20), 0, None, True, PaperBroker(F), log=msgs.append)  # 20 menit setelah sinyal
    assert st["pos"] == 0 and "terlambat" in msgs[0]
    st["pending"] = {**SIG, "long": True, "t": 21 * 60_000}
    step("X", st, bar(21), 0, None, True, PaperBroker(F))
    assert st["pos"] == 1
    step("X", st, bar(239, h=150), 0, None, False, PaperBroker(F))          # penutupan 4h terlewat
    assert st["sync"] and st["stop"] == pytest.approx(70.02)               # stop lama, belum digeser
    step("X", st, bar(300, l=60), 0, None, False, PaperBroker(F), on_trade=tr.append)
    assert tr[0]["alasan"] == "stop"


def test_entry_ditahan():
    st = new_state(1000.0, 0)
    st["pending"] = {**SIG, "long": True, "t": 0}
    step("X", st, bar(0), 0, None, True, PaperBroker(F), allow_entry=False)
    assert st["pos"] == 0


class Fake:
    """Tiruan testnet: menyimpan posisi dan stop, bisa disuruh gagal."""
    def __init__(self):
        self.amt, self.px, self.orders, self.algo, self.trades, self.calls = 0.0, 100.0, {}, {}, [], []
        self.fail, self.n = {}, 0

    def request(self, method, url, headers=None, timeout=None):
        u = urlparse(url)
        assert u.netloc == "testnet.binancefuture.com"
        p, path = {k: v[0] for k, v in parse_qs(u.query).items()}, u.path[6:]
        self.calls.append((method, path))
        f = self.fail.get((method, path))
        if f and f[0] > 0:
            f[0] -= 1
            if f[1] == "timeout_setelah_terisi":
                self.handle(method, path, p)
                raise requests.Timeout()
            return self.reply(400, {"code": f[1], "msg": "x"})
        return self.reply(*self.handle(method, path, p))

    def reply(self, code, body):
        r = requests.Response()
        r.status_code, r._content = code, json.dumps(body).encode()
        return r

    def fill(self, side, q):
        self.n += 1
        self.amt += q if side == "BUY" else -q
        self.trades.append({"side": side, "time": 10**15, "orderId": self.n, "price": str(self.px), "qty": str(q)})

    def handle(self, m, path, p):
        if (m, path) == ("POST", "v1/order"):
            q = float(p["quantity"])
            if p.get("reduceOnly") and not self.amt:
                return 400, {"code": -2022, "msg": "ReduceOnly rejected"}
            self.fill(p["side"], q)
            self.orders[p["newClientOrderId"]] = o = {"status": "FILLED", "avgPrice": str(self.px), "executedQty": str(q)}
            return 200, o
        if (m, path) == ("GET", "v1/order"):
            return 200, self.orders[p["origClientOrderId"]]
        if (m, path) == ("POST", "v1/algoOrder"):
            assert re.fullmatch(r"[.A-Z:/a-z0-9_-]{1,36}", p["clientAlgoId"]) and p["algoType"] == "CONDITIONAL" and p["reduceOnly"] == "true"
            self.n += 1
            self.algo[self.n] = p
            return 200, {"algoId": self.n}
        if (m, path) == ("DELETE", "v1/algoOrder"):
            del self.algo[int(p["algoId"])]
            return 200, {}
        if (m, path) == ("DELETE", "v1/algoOpenOrders"):
            self.algo.clear()
            return 200, {}
        if path == "v3/positionRisk":
            return 200, [{"symbol": "X", "positionAmt": str(self.amt)}] if self.amt else []
        if path == "v1/userTrades":
            return 200, self.trades
        raise AssertionError((m, path))


@pytest.fixture
def tn(monkeypatch):
    monkeypatch.setattr(brokers.time, "sleep", lambda s: None)
    x = Fake()
    b = TestnetBroker(F, "k", "s", http=x, log=lambda m: None)
    st, tr = new_state(1000.0, 0), []
    st["pending"] = {**SIG, "long": True, "t": 0}

    def go(i, sig=None, **k):
        b.refresh()
        step("X", st, bar(i, **k), 0, sig, True, b, on_trade=tr.append)
    return x, st, tr, go


def test_testnet_masuk_geser_stop_lalu_kena_stop(tn):
    x, st, tr, go = tn
    go(0)
    assert x.amt == pytest.approx(0.333) and [a["triggerPrice"] for a in x.algo.values()] == ["70.0"]
    go(239, sig=SIG, h=130)
    assert [a["triggerPrice"] for a in x.algo.values()] == ["100.0"]  # hanya satu stop tersisa, sudah naik
    x.px = 99.0
    x.fill("SELL", 0.333)                                             # stop dieksekusi bursa
    go(240)
    assert st["pos"] == 0 and tr[0]["harga_keluar"] == pytest.approx(99.0) and tr[0]["alasan"] == "stop" and not x.algo


def test_testnet_stop_ditolak_maka_posisi_ditutup(tn):
    x, st, tr, go = tn
    x.fail[("POST", "v1/algoOrder")] = [1, -1111]
    go(0)
    assert x.amt == 0 and st["pos"] == 0 and tr[0]["alasan"] == "stop gagal"


def test_testnet_koneksi_putus_tidak_order_dua_kali(tn):
    x, st, tr, go = tn
    x.fail[("POST", "v1/order")] = [1, "timeout_setelah_terisi"]
    go(0)
    assert x.amt == pytest.approx(0.333) and x.calls.count(("POST", "v1/order")) == 1 and st["pos"] == 1


def test_testnet_posisi_asing_tidak_disentuh(tn):
    x, st, tr, go = tn
    x.amt = 5.0
    with pytest.raises(ApiError):
        go(0)
    assert x.amt == 5.0 and st["pos"] == 0


def test_testnet_keluar_karena_sinyal(tn):
    x, st, tr, go = tn
    go(0)
    go(239, sig={**SIG, "xlong": True})
    go(240)
    assert x.amt == 0 and not x.algo and tr[0]["alasan"] == "sinyal" and equity(st) == pytest.approx(1000 + tr[0]["pnl"])


# --- strategi EMA 4h + entry 5m ---
import numpy as np
from bot import ema5m_signal
from bot_core import EMA5M
from strategies_mtf import ema_bias, hourly, mtf_ema


@pytest.mark.parametrize("sym", ["BTCUSDT", "XRPUSDT"])
def test_ema5m_sama_dengan_backtest(sym):
    d = load_ltf(sym, "5m").loc[:"2026-12-23"]
    s = mtf_ema(d, stop=2.5, tp=3.0, htf="4h")
    _, want = run(d, s, "2024-01-01", "2027-01-01")
    want = want[want.alasan != "akhir"]
    k = d.index.searchsorted(pd.Timestamp("2024-01-01", tz="UTC"))
    x, t = d.iloc[k:], (d.index[k:].as_unit("ms").astype("int64")).tolist()
    st, got = new_state(1000.0, 0), []
    b = PaperBroker({sym: {"step": "0.000000000001", "tick": "0.1", "min_notional": 0.0}})
    for t0, o, h, l, c, f, sig in zip(t, x.open, x.high, x.low, x.close, x.funding, s.iloc[k:].to_dict("records")):
        step(sym, st, (t0, t0 + 300_000, o, h, l, c), f, sig, True, b, EMA5M, on_trade=got.append)
    got = pd.DataFrame(got)
    assert len(got) == len(want) > 100 and set(got.alasan) == {"stop", "target", "sinyal"}
    assert got.alasan.tolist() == want.alasan.tolist()
    assert got.pnl.values == pytest.approx(want.pnl.values, rel=1e-6, abs=1e-6)


def test_sinyal_live_ema5m_sama_dengan_backtest():
    """Bot hanya mengambil 1500 candle 4h dan 500 candle 5m; sinyalnya harus sama dengan perhitungan seluruh riwayat."""
    d = load_ltf("BTCUSDT", "5m")
    full, h = mtf_ema(d, stop=2.5, tp=3.0, htf="4h"), hourly(d, "4h")
    rng, lo = np.random.default_rng(1), 1600 * 48
    act = np.flatnonzero((full.long | full.short).values)
    pick = np.r_[rng.choice(act[act > lo], 80, replace=False), rng.integers(lo, len(d) - 1, 80), np.arange(100 * 960 - 2, 100 * 960 + 2)]
    for i in pick:
        end = d.index[i] + pd.Timedelta("5min")
        n = h.index.searchsorted(end.floor("4h"))  # candle 4h yang sudah tutup
        got = ema5m_signal(ema_bias(h.iloc[n - 1500:n]).iloc[-1], d.iloc[i - 499:i + 1])
        w = full.iloc[i]
        assert all(got[c] == w[c] for c in ("long", "short", "xlong", "xshort")), d.index[i]
        assert got["atr"] == pytest.approx(w.atr, rel=1e-6)


@pytest.mark.parametrize("cash,atr,qty", [(100.0, 1000.0, 0.001), (100.0, 2000.0, 0), (10.0, 100.0, 0)])
def test_order_kecil_dinaikkan_dengan_batas(cash, atr, qty):
    """Harga 50.000, minimum 50 USDT. Stop 3 ATR: risiko 3% diterima, 6% ditolak; leverage 5x ditolak."""
    b = PaperBroker({"X": {"step": "0.001", "tick": "0.1", "min_notional": 50.0}}, slip=0)
    st = new_state(cash, 0)
    st["pending"] = {**SIG, "long": True, "atr": atr, "t": 0}
    step("X", st, bar(0, o=50000, h=50001, l=49999, c=50000), 0, None, True, b)
    assert st["qty"] == qty

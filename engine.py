"""Mesin backtest: sinyal di penutupan candle, eksekusi di pembukaan candle berikutnya."""
from dataclasses import dataclass
import numpy as np
import pandas as pd


@dataclass
class Config:
    capital: float = 1000.0
    risk: float = 0.01        # risiko per trade (fraksi modal) sampai stop
    max_lev: float = 3.0      # batas nilai posisi / modal
    fee: float = 0.0005       # taker, per sisi
    slip: float = 0.0002      # slippage, per sisi


def run(d, sig, start, end, cfg=Config()):
    """Return (equity per candle, daftar trade) untuk start <= waktu < end."""
    i0, i1 = d.index.searchsorted(pd.Timestamp(start, tz="UTC")), d.index.searchsorted(pd.Timestamp(end, tz="UTC"))
    o, h, l, c, fr = (d[k].tolist() for k in ("open", "high", "low", "close", "funding"))
    L, S, XL, XS, A = (sig[k].tolist() for k in ("long", "short", "xlong", "xshort", "atr"))
    sm, trail, tp = sig.attrs["stop"], sig.attrs["trail"], sig.attrs.get("tp")
    init = sig.attrs.get("init", sm)          # stop awal boleh beda dari jarak trailing
    TU = sig["trail_ok"].tolist() if "trail_ok" in sig else None  # kapan trailing stop boleh digeser
    cash, pos, qty, entry, stop, best, t0, cost, fund = cfg.capital, 0, 0.0, 0.0, 0.0, 0.0, 0, 0.0, 0.0
    eq, trades = [], []

    def close(i, px, why):
        nonlocal cash, pos, cost
        px *= 1 - pos * cfg.slip
        fee = qty * px * cfg.fee
        gross = pos * qty * (px - entry)
        cash += gross - fee
        trades.append((d.index[t0], d.index[i], pos, entry, px, qty, gross - fee - cost + fund, cost + fee, fund, why))
        pos = 0

    for i in range(i0, i1):
        p = i - 1
        if pos and fr[i]:                      # funding dibayar pemegang posisi saat candle dibuka
            x = -pos * qty * o[i] * fr[i]
            cash += x; fund += x
        if pos and ((pos > 0 and XL[p]) or (pos < 0 and XS[p])):
            close(i, o[i], "sinyal")
        if not pos and p >= i0 and L[p] != S[p] and A[p] == A[p] and cash > 0:
            side = 1 if L[p] else -1
            entry = o[i] * (1 + side * cfg.slip)
            dist = init * A[p]
            qty = min(cash * cfg.risk / dist, cash * cfg.max_lev / entry)
            pos, stop, best, t0, fund = side, entry - side * dist, entry, i, 0.0
            cost = qty * entry * cfg.fee
            cash -= cost
        if pos > 0 and l[i] <= stop:           # bila gap melewati stop, isi di harga open yang lebih buruk
            close(i, min(o[i], stop), "stop")
        elif pos < 0 and h[i] >= stop:
            close(i, max(o[i], stop), "stop")
        elif pos and tp:                       # stop & target di candle yang sama dihitung sebagai stop
            goal = entry + pos * tp * dist
            if pos > 0 and h[i] >= goal:
                close(i, max(o[i], goal), "target")
            elif pos < 0 and l[i] <= goal:
                close(i, min(o[i], goal), "target")
        if pos and trail:                      # stop baru berlaku mulai candle berikutnya
            best = max(best, h[i]) if pos > 0 else min(best, l[i])
            if TU is None or TU[i]:
                ns = best - pos * sm * A[i]
                stop = max(stop, ns) if pos > 0 else min(stop, ns)
        if pos and i == i1 - 1:
            close(i, c[i], "akhir")
        eq.append(cash + (pos * qty * (c[i] - entry) if pos else 0.0))
    cols = ["masuk", "keluar", "arah", "harga_masuk", "harga_keluar", "qty", "pnl", "biaya", "funding", "alasan"]
    return pd.Series(eq, d.index[i0:i1]), pd.DataFrame(trades, columns=cols)


def metrics(eq, tr, capital=1000.0):
    daily = eq.resample("1D").last()
    r = daily.pct_change()
    r.iloc[0] = daily.iloc[0] / capital - 1
    full = np.r_[capital, eq.values]
    dd = (full / np.maximum.accumulate(full) - 1).min()
    yrs = len(daily) / 365
    win, loss = tr.pnl[tr.pnl > 0].sum(), -tr.pnl[tr.pnl <= 0].sum()
    return {"return%": 100 * (eq.iloc[-1] / capital - 1), "CAGR%": 100 * ((eq.iloc[-1] / capital) ** (1 / yrs) - 1),
            "maxDD%": 100 * dd, "sharpe": r.mean() / r.std() * 365 ** .5 if r.std() > 0 else 0.0,
            "trade": len(tr), "win%": 100 * (tr.pnl > 0).mean() if len(tr) else 0.0,
            "PF": win / loss if loss > 0 else float("nan"),
            "biaya": tr.biaya.sum(), "funding": tr.funding.sum()}

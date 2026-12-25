"""Multi-timeframe: arah dari 1h atau 4h (htf), entry di 5m/15m. Hanya candle besar yang SUDAH TUTUP yang dipakai."""
import numpy as np
import pandas as pd
from strategies import adx, atr, rsi


def hourly(d, htf="1h"):
    return d.resample(htf).agg({"open": "first", "high": "max", "low": "min", "close": "last"}).dropna()


def to_ltf(h_cols, d, htf="1h"):
    """Tempelkan nilai 1h ke candle kecil; baru tersedia saat candle 1h itu tutup."""
    step = d.index[1] - d.index[0]
    x = h_cols.copy()
    x.index = x.index + pd.Timedelta(htf)
    return x.reindex(d.index + step, method="ffill").set_axis(d.index)


def trendlines(h, k=5):
    """Garis dari dua swing terakhir. Swing baru diakui k candle setelah terjadi (tanpa repaint).
    Return harga garis support naik / resistance turun pada tiap candle; NaN bila tidak ada."""
    n = len(h)
    lo, hi = h.low.values, h.high.values
    pl = (h.low == h.low.rolling(2 * k + 1).min().shift(-k).fillna(-1)).values
    ph = (h.high == h.high.rolling(2 * k + 1).max().shift(-k).fillna(-1)).values
    sup, res, L, H = np.full(n, np.nan), np.full(n, np.nan), [], []
    for i in range(n):
        j = i - k
        if j >= k and pl[j]:
            L = (L + [j])[-2:]
        if j >= k and ph[j]:
            H = (H + [j])[-2:]
        if len(L) == 2 and lo[L[1]] > lo[L[0]]:
            sup[i] = lo[L[1]] + (lo[L[1]] - lo[L[0]]) / (L[1] - L[0]) * (i - L[1])
        if len(H) == 2 and hi[H[1]] < hi[H[0]]:
            res[i] = hi[H[1]] + (hi[H[1]] - hi[H[0]]) / (H[1] - H[0]) * (i - H[1])
    return pd.Series(sup, h.index), pd.Series(res, h.index)


def _signals(d, up, dn, dip, rally, a, stop, tp, trail):
    """Pemicu entry: setelah pullback, candle kecil tutup kembali melewati EMA20-nya."""
    e = d.close.ewm(span=20, adjust=False, min_periods=20).mean()
    above = d.close > e
    lo = up & dip & above & ~above.shift(fill_value=True)
    sh = dn & rally & ~above & above.shift(fill_value=False)
    out = pd.DataFrame({"long": lo, "short": sh, "xlong": dn, "xshort": up}).fillna(False).astype(bool)
    out["atr"] = a
    out.attrs = {"stop": stop, "trail": trail, "tp": tp}
    return out


def _window(d, htf="1h"):
    return int(2 * pd.Timedelta(htf) / (d.index[1] - d.index[0]))  # pullback harus terjadi dalam 2 candle besar terakhir


def mtf_ema(d, stop=1.5, tp=2.0, trail=False, htf="1h"):
    """Tren 1h: EMA50 vs EMA200 + ADX>20. Pullback: RSI kecil < 35 (long) / > 65 (short)."""
    return ema_entry(d, to_ltf(ema_bias(hourly(d, htf)), d, htf), stop, tp, trail, htf)


def ema_bias(h):
    f, s = (h.close.ewm(span=n, adjust=False, min_periods=n).mean() for n in (50, 200))
    ok = adx(h) > 20
    return pd.DataFrame({"up": ((f > s) & ok).astype(float), "dn": ((f < s) & ok).astype(float), "atr": atr(h)})


def ema_entry(d, x, stop, tp, trail, htf):
    r, w = rsi(d.close), _window(d, htf)
    return _signals(d, x.up == 1, x.dn == 1, r.rolling(w).min() < 35, r.rolling(w).max() > 65, x.atr, stop, tp, trail)


def mtf_line(d, stop=1.5, tp=2.0, trail=False, near=0.5, htf="1h"):
    """Trendline 1h: pantulan. Harga menyentuh garis (jarak <= near x ATR 1h) dan penutupan 1h belum menembusnya."""
    h = hourly(d, htf)
    sup, res = trendlines(h)
    a = atr(h)
    x = to_ltf(pd.DataFrame({"sup": sup.where(h.close > sup), "res": res.where(h.close < res), "atr": a}), d, htf)
    w = _window(d, htf)
    dip = ((d.low - x["sup"]) <= near * x.atr).rolling(w).max() == 1
    rally = ((x["res"] - d.high) <= near * x.atr).rolling(w).max() == 1
    up, dn = x["sup"].notna() & (d.close > x["sup"]), x["res"].notna() & (d.close < x["res"])
    out = _signals(d, up, dn, dip, rally, x.atr, stop, tp, trail)
    brk = to_ltf(pd.DataFrame({"l": (h.close < sup).astype(float), "s": (h.close > res).astype(float)}), d, htf)
    out["xlong"], out["xshort"] = brk.l == 1, brk.s == 1  # keluar bila 1h tutup menembus garis
    return out


MTF = {"ema": mtf_ema, "trendline": mtf_line}
GRID = [dict(stop=s, tp=t, trail=r) for s in (1.0, 1.5, 2.5) for t, r in ((2.0, False), (3.0, False), (None, True))]

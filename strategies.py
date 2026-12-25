"""Tiga strategi futures. Semua sinyal hanya memakai data sampai candle yang sudah tutup."""
import numpy as np
import pandas as pd


def atr(d, n=14):
    pc = d.close.shift()
    tr = pd.concat([d.high - d.low, (d.high - pc).abs(), (d.low - pc).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False, min_periods=n).mean()


def adx(d, n=14):
    up, dn = d.high.diff(), -d.low.diff()
    pdm = pd.Series(np.where((up > dn) & (up > 0), up, 0.0), d.index)
    mdm = pd.Series(np.where((dn > up) & (dn > 0), dn, 0.0), d.index)
    e = dict(alpha=1 / n, adjust=False, min_periods=n)
    a = atr(d, n)
    p, m = 100 * pdm.ewm(**e).mean() / a, 100 * mdm.ewm(**e).mean() / a
    return (100 * (p - m).abs() / (p + m)).ewm(**e).mean()


def rsi(c, n=14):
    x = c.diff()
    e = dict(alpha=1 / n, adjust=False, min_periods=n)
    return 100 - 100 / (1 + x.clip(lower=0).ewm(**e).mean() / (-x.clip(upper=0)).ewm(**e).mean())


def _pack(d, long, short, xlong, xshort, stop, trail):
    out = pd.DataFrame({"long": long, "short": short, "xlong": xlong, "xshort": xshort}).fillna(False).astype(bool)
    out["atr"] = atr(d)
    out.attrs = {"stop": stop, "trail": trail}
    return out


def trend(d, fast=50, slow=200, stop=3.0, adx_min=20):
    """EMA cross. Masuk searah EMA saat ADX mengonfirmasi tren; trailing stop ATR; keluar saat EMA berbalik."""
    f = d.close.ewm(span=fast, adjust=False, min_periods=fast).mean()
    s = d.close.ewm(span=slow, adjust=False, min_periods=slow).mean()
    up, dn = (f > s) & (d.close > f), (f < s) & (d.close < f)
    strong = adx(d) > adx_min
    lo, sh = up & strong, dn & strong
    # hanya saat kondisi baru menjadi benar, agar tidak langsung masuk lagi setelah kena stop
    return _pack(d, lo & ~lo.shift(fill_value=False), sh & ~sh.shift(fill_value=False), f < s, f > s, stop, True)


def breakout(d, entry=55, exit=20, stop=2.0):
    """Donchian ala Turtle. Masuk saat tutup menembus high/low N candle; keluar di channel yang lebih pendek."""
    hi, lo = d.high.rolling(entry).max().shift(), d.low.rolling(entry).min().shift()
    xl, xs = d.low.rolling(exit).min().shift(), d.high.rolling(exit).max().shift()
    return _pack(d, d.close > hi, d.close < lo, d.close < xl, d.close > xs, stop, False)


def meanrev(d, n=20, k=2.0, stop=2.0, adx_max=25):
    """Bollinger + RSI. Melawan harga ekstrem saat pasar sideways (ADX rendah); keluar di garis tengah."""
    mid, sd = d.close.rolling(n).mean(), d.close.rolling(n).std()
    r, calm = rsi(d.close), adx(d) < adx_max
    return _pack(d, (d.close < mid - k * sd) & (r < 35) & calm, (d.close > mid + k * sd) & (r > 65) & calm,
                 d.close >= mid, d.close <= mid, stop, False)


STRATEGIES = {"trend": trend, "breakout": breakout, "meanrev": meanrev}
GRID = {
    "trend": [dict(fast=f, slow=s, stop=x) for f, s in ((20, 100), (50, 200), (30, 150)) for x in (2.0, 3.0, 4.0)],
    "breakout": [dict(entry=e, exit=x, stop=s) for e, x in ((20, 10), (55, 20), (100, 50)) for s in (2.0, 3.0, 4.0)],
    "meanrev": [dict(n=n, k=k, stop=s) for n, k in ((20, 2.0), (20, 2.5), (50, 2.0)) for s in (2.0, 3.0, 4.0)],
}

"""Trend 4h (aturan strategies.trend, tidak diubah) dengan waktu masuk yang dicari di 15m."""
import numpy as np
import pandas as pd
from strategies import rsi, trend

FOUR = pd.Timedelta("4h")


def h4(d):
    g = d.resample("4h")
    x = g.agg({"open": "first", "high": "max", "low": "min", "close": "last"})
    return x[g.close.size() == FOUR / pd.Timedelta("15min")]  # hanya candle 4h yang lengkap


def signals(d, mode="langsung", hours=24, fallback=False, init=3.0):
    """mode:
      langsung  - masuk begitu sinyal 4h muncul (kontrol, setara strategi 4h asli)
      pullback  - tunggu RSI 15m < 35, lalu tutup kembali di atas EMA20 15m (short: kebalikannya)
      diskon    - tunggu harga lebih murah 0,5 ATR 4h dari harga sinyal
      konfirmasi- tunggu 15m tutup melewati high candle sinyal 4h
    hours = batas tunggu; fallback = tetap masuk di akhir batas tunggu bila pemicu tidak muncul."""
    h = h4(d)
    s = trend(h)
    close_bar = s.index + FOUR - pd.Timedelta("15min")  # candle 15m yang menutup candle 4h
    m = s[["xlong", "xshort", "atr"]].astype(float).set_axis(close_bar).reindex(d.index, method="ffill")
    out = pd.DataFrame({"long": False, "short": False, "xlong": m.xlong == 1, "xshort": m.xshort == 1, "atr": m.atr}, d.index)
    out["trail_ok"] = d.index.isin(close_bar)
    out.attrs = {"stop": 3.0, "trail": True, "init": init}
    c, r = d.close.values, rsi(d.close).values
    e = d.close.ewm(span=20, adjust=False, min_periods=20).mean().values
    ent = {1: np.zeros(len(d), bool), -1: np.zeros(len(d), bool)}
    flip = {1: out.xlong.values, -1: out.xshort.values}
    at = d.index.get_indexer(close_bar)
    for side, col, ext in ((1, "long", "high"), (-1, "short", "low")):
        for q in np.flatnonzero(s[col].values):
            j = at[q]
            if mode == "langsung":
                ent[side][j] = True
                continue
            seen, last = False, j + hours * 4
            for i in range(j + 1, min(last, len(d) - 1) + 1):
                if flip[side][i]:
                    break                                    # tren 4h sudah berbalik, batalkan
                if mode == "pullback":
                    seen = seen or (r[i] < 35 if side > 0 else r[i] > 65)
                    hit = seen and side * (c[i] - e[i]) > 0
                elif mode == "diskon":
                    hit = side * (c[i] - c[j]) <= -0.5 * s.atr.values[q]
                else:
                    hit = side * (c[i] - h[ext].values[q]) > 0
                if hit or (fallback and i == last):
                    ent[side][i] = True
                    break
    out["long"], out["short"] = ent[1], ent[-1]
    return out


GRID = [dict(mode="langsung", init=x) for x in (3.0, 1.5)] + [
    dict(mode=m, hours=w, fallback=f, init=x)
    for m in ("pullback", "diskon", "konfirmasi") for w in (12, 24, 48) for f in (False, True) for x in (3.0, 1.5)]

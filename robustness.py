"""Uji ketahanan untuk trend 4h: stres biaya, long vs short, konsentrasi profit, bootstrap, harga eksekusi."""
import numpy as np
from backtest import END, START, portfolio
from data import SYMBOLS, load
from engine import Config, metrics

for m in (1, 2, 3):
    e, t, *_ = portfolio("trend", "4h", {}, START, END, Config(fee=.0005 * m, slip=.0002 * m))
    x = metrics(e, t); print(f"biaya x{m}: return {x['return%']:.1f}% DD {x['maxDD%']:.1f}% sharpe {x['sharpe']:.2f}")
e, t, *_ = portfolio("trend", "4h", {}, START, END)
print("PnL per arah ($, dari total modal 2000):", t.groupby("arah").pnl.agg(["sum", "size"]).round(1).to_dict())
p = t.pnl.sort_values(ascending=False)
print(f"total {p.sum():.0f}, tanpa 5 trade terbaik {p.iloc[5:].sum():.0f}, tanpa 10 terbaik {p.iloc[10:].sum():.0f}")
r = e.resample("1D").last().pct_change().dropna().values
rng, B, n = np.random.default_rng(0), 20, len(r)
idx = (rng.integers(0, n - B, (5000, n // B + 1))[..., None] + np.arange(B)).reshape(5000, -1)[:, :n]
tot = 100 * (np.prod(1 + r[idx], axis=1) - 1)
print("bootstrap blok 20 hari, return total p5/p50/p95:", np.percentile(tot, [5, 50, 95]).round(1), "peluang rugi", (tot < 0).mean())
bad = 0
for s in SYMBOLS:
    d = load(s, "4h"); q = t[t.simbol == s]
    raw_in = q.harga_masuk / (1 + q.arah * .0002); raw_out = q.harga_keluar / (1 - q.arah * .0002)
    k = d.loc[q.keluar]
    bad += (abs(raw_in.values / d.open.loc[q.masuk].values - 1) > 1e-9).sum()
    bad += ((raw_out.values > k.high.values * (1 + 1e-9)) | (raw_out.values < k.low.values * (1 - 1e-9))).sum()
print("eksekusi di luar rentang candle:", bad, "| leverage maks saat masuk ~", round((t.qty * t.harga_masuk).max() / 1000, 2), "x modal awal")

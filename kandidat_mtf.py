"""Cek ketahanan EMA 4h, entry 5m, stop 2,5 ATR, target 3R."""
from concurrent.futures import ProcessPoolExecutor
import pandas as pd
from backtest_5koin_mtf import COINS, END, START
from data_ltf import load_ltf
from engine import Config, run
from strategies_mtf import mtf_ema


def job(c):
    d = load_ltf(c, "5m")
    s = mtf_ema(d, stop=2.5, tp=3.0, htf="4h")
    return c, {m: run(d, s, START, END, Config(fee=.0005 * m, slip=.0002 * m)) for m in (1, 2, 3)}


if __name__ == "__main__":
    with ProcessPoolExecutor(3) as ex:
        R = dict(ex.map(job, COINS))
    for m in (1, 2, 3):
        print(f"biaya x{m}:", {c[:-4]: round(R[c][m][0].iloc[-1] - 1000) for c in COINS}, "total", round(sum(R[c][m][0].iloc[-1] for c in COINS) - 5000))
    e = sum(R[c][1][0] for c in COINS); y = e.groupby(e.index.year).last()
    print("per tahun $", (y - y.shift(fill_value=5000.)).round().to_dict())
    t = pd.concat([R[c][1][1] for c in COINS]); p = t.pnl.sort_values(ascending=False)
    print("tanpa 10 terbaik", round(p.iloc[10:].sum()), "tanpa 20", round(p.iloc[20:].sum()), "win%", round(100 * (p > 0).mean()), t.groupby("arah").pnl.sum().round().to_dict())

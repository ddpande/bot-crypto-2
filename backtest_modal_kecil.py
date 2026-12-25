"""Backtest memakai logika bot yang sebenarnya, termasuk order minimum dan pembulatan bursa.
Jalankan: python backtest_modal_kecil.py [modal per strategi]"""
import sys
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
import pandas as pd
import bot
from bot_core import EMA5M, TREND, equity, new_state, step
from brokers import PaperBroker
from data import load
from data_ltf import load_ltf
from strategies import trend
from strategies_mtf import mtf_ema


def job(a):
    strat, sym, cash, f = a
    d = load(sym, "4h") if strat == "trend" else load_ltf(sym, "5m")
    s = trend(d) if strat == "trend" else mtf_ema(d, stop=2.5, tp=3.0, htf="4h")
    m = (d.index >= "2024-01-01") & (d.index < "2026-12-24")
    x, s = d[m], s[m].to_dict("records")
    t = x.index.as_unit("ms").astype("int64").tolist()
    cfg0, out = TREND if strat == "trend" else EMA5M, {}
    for name, mr in (("lewati order kecil", 0.0), ("naikkan ke minimum", cfg0.max_risk)):
        st, tr, eq, skip, cfg = new_state(cash, 0), [], [], [], replace(cfg0, max_risk=mr)
        b = PaperBroker({sym: f})
        for t0, o, h, l, c, fr, sig in zip(t, x.open, x.high, x.low, x.close, x.funding, s):
            step(sym, st, (t0, t0 + cfg.bar, o, h, l, c), fr, sig, True, b, cfg, on_trade=tr.append, log=lambda z: skip.append("dilewati" in z))
            eq.append(equity(st))
        out[name] = (pd.Series(eq, x.index), tr, sum(skip))
    return strat, sym, out


if __name__ == "__main__":
    total = float(sys.argv[1]) if len(sys.argv) > 1 else 500.0
    F = bot.filters(bot.LIVE)
    with ProcessPoolExecutor(3) as ex:
        R = list(ex.map(job, [(s, c, total / 5, F[c]) for s in ("ema5m", "trend") for c in bot.SYMBOLS]))
    for strat in ("trend", "ema5m"):
        for name in ("lewati order kecil", "naikkan ke minimum"):
            q = {c: o[name] for s, c, o in R if s == strat}
            e = sum(x[0] for x in q.values())
            y = e.groupby(e.index.year).last()
            print(f"\n{strat} | {name}: profit {e.iloc[-1] - total:+.1f} USDT ({100 * (e.iloc[-1] / total - 1):+.1f}%), maks turun {100 * (1 - e / e.cummax().clip(lower=total)).max():.1f}%",
                  "| per tahun", (y - y.shift(fill_value=total)).round(1).to_dict())
            print("  ", {c[:-4]: f"{x[0].iloc[-1] - total / 5:+.1f} ({len(x[1])} trade, {x[2]} dilewati, turun {100 * (1 - x[0] / x[0].cummax().clip(lower=total / 5)).max():.0f}%)" for c, x in q.items()})

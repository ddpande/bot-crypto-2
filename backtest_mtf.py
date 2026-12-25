"""Jalankan: python backtest_mtf.py  (tren 1h, entry 5m/15m)"""
from concurrent.futures import ProcessPoolExecutor
import pandas as pd
from backtest import END, OUT, SPLIT, START
from data import SYMBOLS
from data_ltf import load_ltf
from engine import Config, metrics, run
from strategies_mtf import GRID, MTF

SHOW = ["return%", "CAGR%", "maxDD%", "sharpe", "trade", "win%", "PF", "biaya", "funding"]
COSTS = {"tanpa biaya": Config(fee=0, slip=0), "maker 0,02%": Config(fee=.0002, slip=0), "taker": Config()}


def job(a):
    name, tf = a
    ds = [load_ltf(s, tf) for s in SYMBOLS]

    def port(sigs, x, z, cfg=Config()):
        r = [run(d, s, x, z, cfg) for d, s in zip(ds, sigs)]
        return sum(e for e, _ in r) / 2, pd.concat([t.assign(simbol=s) for s, (_, t) in zip(SYMBOLS, r)]), r

    sigs = [MTF[name](d) for d in ds]
    eq, tr, each = port(sigs, START, END)
    y = eq.groupby(eq.index.year).last()
    out = {"key": a, "full": metrics(eq, tr), "tr": tr, "year": (100 * (y / y.shift(fill_value=1000.0) - 1)).to_dict(),
           "cost": {k: metrics(*port(sigs, START, END, c)[:2])["return%"] for k, c in COSTS.items()},
           "sym": {s: metrics(e, t)["return%"] for s, (e, t) in zip(SYMBOLS, each)}, "grid": []}
    out["stopjarak%"] = 100 * float(pd.concat([1.5 * s.atr / d.close for s, d in zip(sigs, ds)]).median())
    for p in GRID:
        g = [MTF[name](d, **p) for d in ds]
        i, o = (metrics(*port(g, x, z)[:2]) for x, z in ((START, SPLIT), (SPLIT, END)))
        z0 = metrics(*port(g, START, END, COSTS["tanpa biaya"])[:2])
        out["grid"].append({"bias": name, "tf": tf, **p, "IS_ret%": i["return%"], "IS_sharpe": i["sharpe"], "OOS_ret%": o["return%"],
                            "OOS_sharpe": o["sharpe"], "OOS_maxDD%": o["maxDD%"], "OOS_trade": o["trade"], "tanpa_biaya_ret%": z0["return%"]})
    return out


def main():
    pd.set_option("display.width", 220, "display.max_columns", 30, "display.float_format", "{:.2f}".format)
    with ProcessPoolExecutor(4) as ex:
        R = {r["key"]: r for r in ex.map(job, [(n, tf) for n in MTF for tf in ("5m", "15m")])}
    full = pd.DataFrame({k: r["full"] for k, r in R.items()}).T[SHOW]
    print("\n== Default: stop 1,5 ATR 1h, target 2R, BTC+ETH ==\n", full)
    for title, key in (("Return % per tahun", "year"), ("Return % per simbol", "sym"), ("Return % menurut biaya", "cost")):
        print(f"\n== {title} ==\n", pd.DataFrame({k: r[key] for k, r in R.items()}).T)
    print("\nJarak stop median %:", {k: round(r["stopjarak%"], 2) for k, r in R.items()})
    g = pd.DataFrame([x for r in R.values() for x in r["grid"]])
    print("\n== Semua kombinasi ==\n", g.to_string(index=False))
    print("\n== Terbaik di 2024-2025, diuji di 2026 ==\n", g.loc[g.groupby(["bias", "tf"])["IS_sharpe"].idxmax()].to_string(index=False))
    full.to_csv(OUT / "ringkasan_mtf.csv"); g.to_csv(OUT / "grid_mtf.csv", index=False)
    pd.concat([r["tr"].assign(bias=k[0], tf=k[1]) for k, r in R.items()]).to_csv(OUT / "trades_mtf.csv", index=False)


if __name__ == "__main__":
    main()

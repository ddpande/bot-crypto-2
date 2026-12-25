"""Jalankan: python backtest_4h15m.py  (arah trend 4h, entry 15m)"""
import numpy as np
import pandas as pd
from concurrent.futures import ProcessPoolExecutor
from backtest import END, OUT, SPLIT, START
from data import SYMBOLS
from data_ltf import load_ltf
from engine import metrics, run
from strategies_4h15m import GRID, signals

DEFAULT = dict(mode="pullback", hours=24, fallback=False, init=3.0)  # ditetapkan sebelum melihat hasil


def port(ds, sigs, a, b):
    r = [run(d, s, a, b) for d, s in zip(ds, sigs)]
    return sum(e for e, _ in r) / 2, pd.concat([t.assign(simbol=s) for s, (_, t) in zip(SYMBOLS, r)], ignore_index=True)


def job(params):
    ds = [load_ltf(s, "15m") for s in SYMBOLS]
    rows = []
    for p in params:
        g = [signals(d, **p) for d in ds]
        eq, tr = port(ds, g, START, END)
        f, i, o = metrics(eq, tr), metrics(*port(ds, g, START, SPLIT)), metrics(*port(ds, g, SPLIT, END))
        rows.append((p, {"ret%": f["return%"], "maxDD%": f["maxDD%"], "sharpe": f["sharpe"], "trade": f["trade"], "win%": f["win%"], "PF": f["PF"],
                         "IS_ret%": i["return%"], "IS_sharpe": i["sharpe"], "OOS_ret%": o["return%"], "OOS_sharpe": o["sharpe"]},
                     eq.resample("1D").last(), tr))
    return rows


def compare(base, var, hours):
    """Pasangkan tiap trade kontrol dengan trade versi 15m dari sinyal yang sama."""
    got, miss = [], []
    for _, b in base.iterrows():
        q = var[(var.simbol == b.simbol) & (var.arah == b.arah) & (var.masuk >= b.masuk) & (var.masuk <= b.masuk + pd.Timedelta(hours=hours, minutes=15))]
        if len(q):
            got.append((-b.arah * (q.harga_masuk.iloc[0] / b.harga_masuk - 1) * 100, b.pnl, q.pnl.iloc[0]))
        else:
            miss.append(b.pnl)
    g = np.array(got)
    return {"terisi": len(g), "harga lebih baik % (rata2)": g[:, 0].mean(), "pnl kontrol $": g[:, 1].sum(), "pnl 15m $": g[:, 2].sum(),
            "terlewat": len(miss), "pnl kontrol yg terlewat $": sum(miss)}


def main():
    pd.set_option("display.width", 230, "display.max_columns", 30, "display.float_format", "{:.2f}".format)
    with ProcessPoolExecutor(4) as ex:
        R = [x for y in ex.map(job, [GRID[i::4] for i in range(4)]) for x in y]
    R.sort(key=lambda x: GRID.index(x[0]))
    g = pd.DataFrame([{**p, **m} for p, m, *_ in R])
    print(g.to_string(index=False))
    g.to_csv(OUT / "grid_4h15m.csv", index=False)
    base = R[0]
    best = max(R, key=lambda x: x[1]["IS_sharpe"])
    dflt = next(x for x in R if x[0] == DEFAULT)
    b = base[2].pct_change().dropna().values
    rng, B, n = np.random.default_rng(0), 20, len(b)
    idx = (rng.integers(0, n - B, (5000, n // B + 1))[..., None] + np.arange(B)).reshape(5000, -1)[:, :n]
    for title, x in (("DEFAULT", dflt), ("TERBAIK di 2024-2025", best)):
        v = x[2].pct_change().dropna().values
        diff = 100 * (np.exp(np.log1p(v)[idx].sum(1)) - np.exp(np.log1p(b)[idx].sum(1)))
        print(f"\n{title} {x[0]}\n selisih return vs kontrol p5/p50/p95: {np.percentile(diff, [5, 50, 95]).round(1)}, peluang lebih baik {(diff > 0).mean():.2f}")
        y = x[2].groupby(x[2].index.year).last()
        print(" per tahun", (100 * (y / y.shift(fill_value=1000.0) - 1)).round(1).to_dict())
    print("\n== Kenapa? (jendela 24 jam, stop 3 ATR) ==")
    print(pd.DataFrame({(p["mode"], p["fallback"]): compare(base[3], t, 24) for p, _, _, t in R
                        if p.get("hours") == 24 and p["init"] == 3.0}).T)
    pd.concat([t.assign(param=str(p)) for p, _, _, t in (base, dflt, best)]).to_csv(OUT / "trades_4h15m.csv", index=False)


if __name__ == "__main__":
    main()

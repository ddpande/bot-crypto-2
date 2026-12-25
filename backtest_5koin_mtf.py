"""Jalankan: python backtest_5koin_mtf.py  (5 koin, entry 5m/15m, arah 1h/4h; modal 1.000 USDT per koin)"""
from concurrent.futures import ProcessPoolExecutor
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd
from backtest import OUT, SPLIT, START
from data import load
from data_ltf import load_ltf
from engine import Config, metrics, run
from strategies import trend
from strategies_mtf import GRID, MTF

COINS = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT"]
END = "2026-12-24"
DEF = dict(stop=1.5, tp=2.0, trail=False)  # sama dengan uji MTF sebelumnya, tidak dicocokkan ulang
FREE = Config(fee=0, slip=0)
KEYS = [(n, h, l) for n in ("trendline", "ema") for h in ("1h", "4h") for l in ("5m", "15m")]


def job(sym):
    """Satu koin, semua kombinasi. Sinyal dihitung sekali; variasi hanya mengubah stop/target."""
    out = {}
    for l in ("5m", "15m"):
        d = load_ltf(sym, l)
        for n, h in {(k[0], k[1]) for k in KEYS}:
            s = MTF[n](d, htf=h)
            for i, p in enumerate(GRID):
                s.attrs = dict(p)
                e, t = run(d, s, START, END)
                r = {"eq": e.resample("1D").last(), "tr": t, "is": run(d, s, START, SPLIT), "oos": run(d, s, SPLIT, END)}
                r["is"], r["oos"] = [(a.resample("1D").last(), b) for a, b in (r["is"], r["oos"])]
                if p == DEF:
                    r["dd"], r["free"] = metrics(e, t)["maxDD%"], run(d, s, START, END, FREE)[0].iloc[-1] - 1000
                out[(n, h, l), i] = r
    d = load(sym, "4h")
    e, t = run(d, trend(d), START, END)
    out["ref"] = {"eq": e.resample("1D").last(), "tr": t, "free": run(d, trend(d), START, END, FREE)[0].iloc[-1] - 1000}
    return sym, out


def main():
    pd.set_option("display.width", 220, "display.max_columns", 30, "display.float_format", "{:.2f}".format)
    with ProcessPoolExecutor(3) as ex:
        R = dict(ex.map(job, COINS))
    di = GRID.index(DEF)
    name = lambda k: f"{'Trendline' if k[0] == 'trendline' else 'EMA'} {k[1]}, entry {k[2]}"

    def total(k, f=lambda r: (r["eq"], r["tr"])):
        x = [f(R[c][k]) for c in COINS]
        return metrics(sum(e for e, _ in x), pd.concat([t for _, t in x]), 5000.0)

    rows, coin, year = {}, {}, {}
    for k in [((a), di) for a in KEYS] + ["ref"]:
        lab = "Trend 4h (acuan)" if k == "ref" else name(k[0])
        m, eq = total(k), sum(R[c][k]["eq"] for c in COINS)
        y = eq.groupby(eq.index.year).last()
        rows[lab] = {"profit $": eq.iloc[-1] - 5000, "return%": m["return%"], "maxDD%": m["maxDD%"], "sharpe": m["sharpe"], "trade": m["trade"], "win%": m["win%"],
                     "PF": m["PF"], "biaya $": m["biaya"], "profit tanpa biaya $": sum(R[c][k]["free"] for c in COINS)}
        coin[lab] = {c[:-4]: R[c][k]["eq"].iloc[-1] - 1000 for c in COINS}
        year[lab] = (y - y.shift(fill_value=5000.0)).to_dict()
    rows, coin, year = (pd.DataFrame(x).T for x in (rows, coin, year))
    print("\n== Total 5 koin, modal 5.000 ==\n", rows, "\n\n== Profit $ per koin (modal 1.000) ==\n", coin, "\n\n== Profit $ per tahun ==\n", year)
    g = []
    for k in KEYS:
        for i, p in enumerate(GRID):
            a, b, f = total((k, i), lambda r: r["is"]), total((k, i), lambda r: r["oos"]), total((k, i))
            g.append({"kombinasi": name(k), **p, "2024-25 $": 50 * a["return%"], "sharpe IS": a["sharpe"], "2026 $": 50 * b["return%"], "sharpe OOS": b["sharpe"],
                      "total $": 50 * f["return%"], "maxDD%": f["maxDD%"], "sharpe": f["sharpe"], "trade": f["trade"]})
    g = pd.DataFrame(g)
    print("\n== Variasi stop/target: terbaik di 2024-25 per kombinasi, lalu 2026 ==\n", g.loc[g.groupby("kombinasi", sort=False)["sharpe IS"].idxmax()].to_string(index=False))
    print("\n== 6 total tertinggi dari 72 ==\n", g.nlargest(6, "total $").to_string(index=False))
    print("untung total:", (g["total $"] > 0).sum(), "dari", len(g), "| untung di kedua periode:", ((g["2024-25 $"] > 0) & (g["2026 $"] > 0)).sum())
    rows.join(coin).join(year).to_csv(OUT / "ringkasan_5koin_mtf.csv"); g.to_csv(OUT / "grid_5koin_mtf.csv", index=False)
    pd.concat([R[c][k, di]["tr"].assign(simbol=c, kombinasi=name(k)) for c in COINS for k in KEYS]).to_csv(OUT / "trades_5koin_mtf.csv", index=False)

    ink, mut = "#191919", "#666666"
    v = rows["profit $"].sort_values()
    fig, ax = plt.subplots(figsize=(10, 5.2), layout="constrained")
    ax.barh(v.index, v, height=0.62, color=["#a8a8a8" if "acuan" in i else "#257de0" for i in v.index])
    pad = (v.max() - v.min()) * 0.01
    for i, x in enumerate(v):
        ax.text(x + (pad if x >= 0 else -pad), i, f"{x:+,.0f}".replace(",", "."), va="center", ha="left" if x >= 0 else "right", color=ink)
    ax.axvline(0, color=mut, lw=0.8); ax.margins(x=0.12)
    ax.spines[:].set_visible(False); ax.tick_params(length=0, colors=mut); ax.set_xticks([])
    ax.set_title("Profit/rugi 5 koin, Jan 2024 – 23 Des 2026 (USDT, modal awal 5.000)\nSetelah fee, slippage, dan funding. Abu-abu: strategi trend 4h sebagai acuan", loc="left", color=ink, fontsize=12)
    fig.savefig(OUT / "profit_5koin_mtf.png", dpi=130)


if __name__ == "__main__":
    main()

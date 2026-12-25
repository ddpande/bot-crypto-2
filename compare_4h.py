"""Jalankan: python compare_4h.py  (trend 4h acuan vs EMA 4h + entry 5m/15m)"""
from concurrent.futures import ProcessPoolExecutor
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from backtest_5koin_mtf import COINS, END, OUT, START
from data import load
from data_ltf import load_ltf
from engine import metrics, run
from strategies import trend
from strategies_mtf import mtf_ema

REF = "Trend 4h (acuan)"
V = {"standar": dict(stop=1.5, tp=2.0, trail=False), "stop lebar": dict(stop=2.5, tp=3.0, trail=False)}


def job(c):
    d = load(c, "4h")
    out = {REF: run(d, trend(d), START, END)}
    for l in ("5m", "15m"):
        d = load_ltf(c, l)
        s = mtf_ema(d, htf="4h")
        for v, p in V.items():
            s.attrs = dict(p)
            out[f"Entry {l}, {v}"] = run(d, s, START, END)
    return c, out


def main():
    pd.set_option("display.width", 220, "display.max_columns", 30, "display.float_format", "{:.2f}".format)
    with ProcessPoolExecutor(3) as ex:
        R = dict(ex.map(job, COINS))
    names = [REF] + [f"Entry {l}, {v}" for v in V for l in ("5m", "15m")]
    E, rows, coin, year = {}, {}, {}, {}
    for n in names:
        eq = sum(R[c][n][0] for c in COINS)
        t = pd.concat([R[c][n][1].assign(simbol=c) for c in COINS])
        m = metrics(eq, t, 5000.0)
        E[n] = eq.resample("1D").last()
        win, los = t.pnl[t.pnl > 0], t.pnl[t.pnl <= 0]
        top = t.pnl.sort_values(ascending=False)
        full = np.r_[5000.0, E[n].values]
        under = pd.Series(full < np.maximum.accumulate(full))
        rows[n] = {"profit $": eq.iloc[-1] - 5000, "return%": m["return%"], "CAGR%": m["CAGR%"], "maxDD%": m["maxDD%"], "sharpe": m["sharpe"], "trade": len(t),
                   "win%": m["win%"], "PF": m["PF"], "menang $": win.mean(), "kalah $": los.mean(), "biaya $": t.biaya.sum(),
                   "tahan jam (median)": ((t.keluar - t.masuk).dt.total_seconds() / 3600).median(), "tanpa top10 $": top.iloc[10:].sum(),
                   "hari di bawah puncak": int(under.groupby((~under).cumsum()).sum().max())}
        coin[n] = {c[:-4]: R[c][n][0].iloc[-1] - 1000 for c in COINS}
        y = E[n].groupby(E[n].index.year).last()
        year[n] = (y - y.shift(fill_value=5000.0)).to_dict()
    rows, coin, year = (pd.DataFrame(x).T for x in (rows, coin, year))
    print(rows.T, "\n\n", coin, "\n\n", year)
    print("\nBulan untung:", {n: f"{(e.resample('ME').last().diff().fillna(e.resample('ME').last().iloc[0] - 5000) > 0).sum()}/36" for n, e in E.items()})
    D = pd.DataFrame({n: np.log(e).diff() for n, e in E.items()}).dropna()
    print("\nKorelasi harian dengan acuan:", D.corr()[REF].round(2).to_dict())
    B, n = 20, len(D)
    i = (np.random.default_rng(0).integers(0, n - B, (5000, n // B + 1))[..., None] + np.arange(B)).reshape(5000, -1)[:, :n]
    for k in names[1:]:
        x = (D[REF] - D[k]).values[i].sum(1)
        print(f"peluang acuan lebih untung dari {k}: {(x > 0).mean():.2f}")
    mix = (E[REF] + E["Entry 5m, stop lebar"]) / 2
    print("Campuran 50/50 acuan + 5m stop lebar:", {k: round(v, 2) for k, v in metrics(mix, pd.DataFrame({"pnl": [0.0], "biaya": 0.0, "funding": 0.0}), 5000.0).items() if k in ("return%", "maxDD%", "sharpe")})
    rows.join(coin).join(year).to_csv(OUT / "compare_4h.csv")

    ink, mut = "#191919", "#666666"
    fig, axs = plt.subplots(1, 2, figsize=(13, 5.2), sharey=True, layout="constrained")
    for ax, (v, p) in zip(axs, V.items()):
        for n, c in ((REF, "#257de0"), (f"Entry 5m, {v}", "#f47230"), (f"Entry 15m, {v}", "#00b894")):
            pr = E[n].iloc[-1] - 5000
            ax.plot(E[n].index, E[n] - 5000, color=c, lw=2, label=f"{n.split(',')[0]}: {pr:+,.0f} USDT".replace(",", "."))
        ax.axhline(0, color=mut, lw=0.8)
        ax.set_title(f"EMA 4h versi {v}: stop {str(p['stop']).replace('.', ',')}×ATR, target {p['tp']:.0f}R", loc="left", color=ink, fontsize=11)
        ax.grid(axis="y", color="#e6e6e6", lw=0.7); ax.set_axisbelow(True)
        ax.spines[:].set_visible(False); ax.tick_params(colors=mut, length=0)
        ax.legend(frameon=False, loc="upper left", labelcolor=ink)
    axs[0].set_ylabel("Profit kumulatif (USDT)", color=mut)
    lo, hi = axs[0].get_ylim(); axs[0].set_ylim(lo, hi + 0.22 * (hi - lo))
    fig.suptitle("Trend 4h (acuan) vs EMA 4h dengan entry 5m/15m: 5 koin, modal 5.000 USDT, setelah biaya", x=0.01, ha="left", color=ink)
    fig.savefig(OUT / "compare_4h.png", dpi=130)


if __name__ == "__main__":
    main()

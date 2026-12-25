"""Jalankan: python backtest.py  -> tabel di layar + folder results/"""
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd
from data import SYMBOLS, TIMEFRAMES, load
from engine import Config, metrics, run
from strategies import GRID, STRATEGIES

START, SPLIT, END = "2024-01-01", "2026-01-01", "2027-01-01"
OUT = Path(__file__).parent / "results"
SHOW = ["return%", "CAGR%", "maxDD%", "sharpe", "trade", "win%", "PF", "biaya", "funding"]


def portfolio(name, tf, params, start, end, cfg=Config()):
    """Modal dibagi rata BTC & ETH, masing-masing berjalan sendiri."""
    eqs, trs = [], []
    for s in SYMBOLS:
        d = load(s, tf)
        e, t = run(d, STRATEGIES[name](d, **params), start, end, cfg)
        eqs.append(e); trs.append(t.assign(simbol=s))
    return sum(eqs) / len(eqs), pd.concat(trs, ignore_index=True), eqs, trs


def job(a):
    name, tf = a
    res = {"key": a}
    eq, tr, eqs, trs = portfolio(name, tf, {}, START, END)
    res["eq"], res["tr"], res["full"] = eq, tr, metrics(eq, tr)
    res["sym"] = {s: metrics(e, t) for s, e, t in zip(SYMBOLS, eqs, trs)}
    e0, t0, *_ = portfolio(name, tf, {}, START, END, Config(fee=0, slip=0))
    res["free"] = metrics(e0, t0)["return%"]
    y = eq.groupby(eq.index.year).last()
    res["year"] = (100 * (y / y.shift(fill_value=1000.0) - 1)).to_dict()
    res["grid"] = []
    for p in GRID[name]:
        a_, b_ = (metrics(*portfolio(name, tf, p, x, z)[:2]) for x, z in ((START, SPLIT), (SPLIT, END)))
        res["grid"].append({"strategi": name, "tf": tf, "param": str(p), "IS_ret%": a_["return%"], "IS_sharpe": a_["sharpe"],
                            "OOS_ret%": b_["return%"], "OOS_sharpe": b_["sharpe"], "OOS_maxDD%": b_["maxDD%"], "OOS_trade": b_["trade"]})
    return res


def main():
    OUT.mkdir(exist_ok=True)
    pd.set_option("display.width", 220, "display.max_columns", 30, "display.float_format", "{:.2f}".format)
    with ProcessPoolExecutor(3) as ex:
        R = {r["key"]: r for r in ex.map(job, [(n, tf) for n in STRATEGIES for tf in TIMEFRAMES])}
    full = pd.DataFrame({k: r["full"] for k, r in R.items()}).T[SHOW]
    full["return% tanpa fee/slip"] = [r["free"] for r in R.values()]
    print("\n== Parameter standar, BTC+ETH, 2024-2026 ==\n", full)
    print("\n== Return % per tahun ==\n", pd.DataFrame({k: r["year"] for k, r in R.items()}).T)
    print("\n== Per simbol ==\n", pd.DataFrame({(*k, s): m for k, r in R.items() for s, m in r["sym"].items()}).T[SHOW])
    g = pd.DataFrame([x for r in R.values() for x in r["grid"]])
    best = g.loc[g.groupby(["strategi", "tf"])["IS_sharpe"].idxmax()]
    print("\n== Terbaik di 2024-2025 (IS), diuji di 2026 (OOS) ==\n", best.to_string(index=False))
    print("\n== Semua kombinasi parameter ==\n", g.groupby(["strategi", "tf"]).agg(
        n=("param", "size"), IS_untung=("IS_ret%", lambda x: (x > 0).sum()), OOS_untung=("OOS_ret%", lambda x: (x > 0).sum()),
        IS_median=("IS_ret%", "median"), OOS_median=("OOS_ret%", "median")))
    ds = [load(s, "4h").loc[START:] for s in SYMBOLS]
    bh = sum(1000 * d.close / d.open.iloc[0] for d in ds) / len(ds)
    y = bh.groupby(bh.index.year).last()
    print("\n== Beli & tahan 50/50 (tanpa leverage/biaya) == return%% %.1f maxDD%% %.1f" % (
        bh.iloc[-1] / 10 - 100, 100 * (bh / bh.cummax() - 1).min()), (100 * (y / y.shift(fill_value=1000.0) - 1)).round(1).to_dict())
    full.to_csv(OUT / "ringkasan.csv"); g.to_csv(OUT / "grid.csv", index=False)
    pd.concat([r["tr"].assign(strategi=k[0], tf=k[1]) for k, r in R.items()]).to_csv(OUT / "trades.csv", index=False)

    ink, muted = "#191919", "#666666"
    colors = {"trend": "#257de0", "breakout": "#f47230", "meanrev": "#00b894"}
    fig, axs = plt.subplots(1, 2, figsize=(13, 5.2), sharey=True, layout="constrained")
    for ax, tf in zip(axs, TIMEFRAMES):
        b = bh.resample("1D").last()
        ax.plot(b.index, b, color="#a8a8a8", lw=1.3, label="beli & tahan")
        for n, col in colors.items():
            e = R[n, tf]["eq"].resample("1D").last()
            ax.plot(e.index, e, color=col, lw=2, label=f"{n} ({e.iloc[-1] / 10 - 100:+.1f}%)")
        ax.axvline(pd.Timestamp(SPLIT, tz="UTC"), color=muted, lw=0.8, ls=":")
        ax.set_title(f"Timeframe {tf}", loc="left", color=ink)
        ax.grid(axis="y", color="#e6e6e6", lw=0.7); ax.set_axisbelow(True)
        ax.spines[["top", "right", "left"]].set_visible(False); ax.tick_params(colors=muted, length=0)
        ax.legend(frameon=False, loc="upper left", labelcolor=ink)
    axs[0].set_ylabel("Ekuitas ($, modal awal 1.000)", color=muted)
    fig.suptitle("Ekuitas BTC+ETH, parameter standar, setelah fee, slippage, dan funding", x=0.01, ha="left", color=ink)
    fig.savefig(OUT / "ekuitas.png", dpi=130)


if __name__ == "__main__":
    main()

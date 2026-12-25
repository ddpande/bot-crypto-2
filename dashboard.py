"""Dashboard bot. Jalankan: python dashboard.py  lalu buka http://localhost:8765
Hanya membaca catatan bot, tidak bisa membuka atau menutup posisi, dan hanya bisa diakses dari komputer ini."""
import argparse
import csv
import json
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from bot import DIR, NAMES
from bot_core import EMA5M, TREND, equity

HERE = Path(__file__).parent
LIMIT = {"trend": TREND.halt_dd, "ema5m": EMA5M.halt_dd}


def rows(f):
    try:
        with open(f, encoding="utf-8", newline="") as h:
            return list(csv.reader(h))
    except FileNotFoundError:
        return []


def tail(f, n=40):
    try:
        with open(f, "rb") as h:
            h.seek(0, 2)
            h.seek(max(0, h.tell() - 20_000))
            return h.read().decode("utf-8", "replace").splitlines()[-n:]
    except FileNotFoundError:
        return []


def snapshot(folder, mode):
    out = {"now": int(time.time() * 1000), "mode": mode, "strategies": [], "log": tail(folder / f"{mode}.log")}
    for key, name in NAMES.items():
        base = mode if key == "trend" else f"{mode}_{key}"
        try:
            s = json.loads((folder / f"{base}.json").read_text())
        except FileNotFoundError:
            continue
        coins = []
        for sym, c in s["coins"].items():
            coins.append({"sym": sym, "equity": equity(c), "start": c["start"], "price": c["price"], "pos": c["pos"], "qty": c["qty"], "entry": c["entry"],
                          "stop": c["stop"], "goal": c.get("goal") or None, "t_in": c["t_in"], "arah": s.get("arah", {}).get(sym),
                          "upnl": c["pos"] * c["qty"] * (c["price"] - c["entry"]) - c["cost"] + c["funding"] if c["pos"] else 0.0})
        r = rows(folder / f"{base}_trades.csv")
        trades = [dict(zip(r[0], x)) for x in r[1:] if len(x) == len(r[0])] if r else []
        eq = [(int(x[0]) * 1000, float(x[1])) for x in rows(folder / f"{base}_equity.csv") if len(x) == 2 and x[1]]
        k = max(1, len(eq) // 800)
        eq = eq[::k] + (eq[-1:] if k > 1 and (len(eq) - 1) % k else [])
        pnl = [float(t["pnl"]) for t in trades]
        now = sum(c["equity"] for c in coins)
        out["strategies"].append({"key": key, "name": name, "equity": now, "start": sum(c["start"] for c in coins), "peak": max(s["peak"], now), "limit": LIMIT[key],
                                  "halt": s["halt"], "last": min(c["last"] for c in s["coins"].values()), "coins": coins, "curve": eq,
                                  "closed": len(pnl), "wins": sum(p > 0 for p in pnl), "realized": sum(pnl), "trades": trades[-50:][::-1]})
    return out


def handler(folder, mode, port):
    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.headers.get("Host") not in (f"localhost:{port}", f"127.0.0.1:{port}"):  # tolak akses lewat nama domain lain
                return self.reply(403, "text/plain", b"ditolak")
            path = self.path.split("?")[0]
            if path == "/":
                return self.reply(200, "text/html; charset=utf-8", (HERE / "dashboard.html").read_bytes())
            if path == "/api":
                for i in range(3):
                    try:
                        return self.reply(200, "application/json", json.dumps(snapshot(folder, mode)).encode())
                    except (OSError, ValueError):  # file sedang ditulis bot
                        time.sleep(0.1)
                return self.reply(503, "text/plain", b"sibuk")
            self.reply(404, "text/plain", b"tidak ada")

        def reply(self, code, kind, body):
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass
    return H


if __name__ == "__main__":
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument("--mode", choices=["paper", "testnet"], default="paper")
    a.add_argument("--port", type=int, default=8765)
    a.add_argument("--folder", type=Path, default=DIR)
    a = a.parse_args()
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), handler(a.folder, a.mode, a.port))
    print(f"Dashboard: http://localhost:{a.port}  (Ctrl+C untuk berhenti)", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass

"""Tempat order dieksekusi: PaperBroker (simulasi lokal) atau TestnetBroker (Binance Futures TESTNET).
Tidak ada jalur ke akun uang nyata: alamat testnet dikunci di bawah."""
import hashlib
import hmac
import time
from decimal import ROUND_CEILING, ROUND_DOWN, Decimal
from urllib.parse import urlencode
import requests

TESTNET = "https://testnet.binancefuture.com"


class ApiError(Exception):
    def __init__(self, code, msg):
        super().__init__(f"{code} {msg}")
        self.code = code


def floor_to(x, step):
    s = Decimal(str(step))
    return (Decimal(str(x)) / s).to_integral_value(ROUND_DOWN) * s


class PaperBroker:
    def __init__(self, filters, slip=0.0002, save=lambda: None):
        self.f, self.slip = filters, slip

    def estimate(self, sym, side, ref):
        return ref * (1 + side * self.slip)

    def round_qty(self, sym, qty, px):
        q = float(floor_to(qty, self.f[sym]["step"]))
        return q if q * px >= self.f[sym]["min_notional"] else 0.0

    def min_qty(self, sym, px):
        step = Decimal(str(self.f[sym]["step"]))
        need = Decimal(str(self.f[sym]["min_notional"])) / Decimal(str(px))
        return float(max((need / step).to_integral_value(ROUND_CEILING), 1) * step)

    def open(self, sym, side, qty, ref):
        return self.estimate(sym, side, ref), qty

    def close(self, sym, st, ref):
        return ref * (1 - st["pos"] * self.slip)

    def set_stop(self, sym, st):
        return None

    def stop_hit(self, sym, st, c):
        o, h, l = c[2:5]
        if st["pos"] > 0 and l <= st["stop"]:
            return min(o, st["stop"]) * (1 - self.slip)
        if st["pos"] < 0 and h >= st["stop"]:
            return max(o, st["stop"]) * (1 + self.slip)
        return None

    def target_hit(self, st, c):
        o, h, l = c[2:5]
        if st["pos"] > 0 and h >= st["goal"]:
            return max(o, st["goal"]) * (1 - self.slip)
        if st["pos"] < 0 and l <= st["goal"]:
            return min(o, st["goal"]) * (1 + self.slip)
        return None

    def refresh(self):
        pass


class TestnetBroker(PaperBroker):
    __test__ = False  # bukan kelas tes pytest

    def __init__(self, filters, key, secret, save=lambda: None, log=print, http=None):
        super().__init__(filters)
        self.key, self.secret, self.save, self.log = key, secret.encode(), save, log
        self.http = http or requests.Session()
        self.amt, self.offset = {}, 0

    # --- komunikasi ---
    def _send(self, method, path, **p):
        p = {**p, "recvWindow": 5000, "timestamp": int(time.time() * 1000) + self.offset}
        q = urlencode(p)
        q += "&signature=" + hmac.new(self.secret, q.encode(), hashlib.sha256).hexdigest()
        r = self.http.request(method, f"{TESTNET}/fapi/{path}?{q}", headers={"X-MBX-APIKEY": self.key}, timeout=10)
        try:
            b = r.json()
        except ValueError:
            raise ApiError(r.status_code, "jawaban bukan JSON")
        if r.status_code >= 400:
            raise ApiError(b.get("code", r.status_code), b.get("msg", ""))
        return b

    def _get(self, path, **p):
        for i in range(3):
            try:
                return self._send("GET", path, **p)
            except requests.RequestException:
                if i == 2:
                    raise
                time.sleep(1 + i)

    def _market(self, sym, side, qty, reduce):
        """Order market yang aman bila koneksi putus: status dicek dulu, tidak pernah dikirim dua kali."""
        cid = f"t4h-{sym}-{int(time.time() * 1000)}"
        p = {"symbol": sym, "side": "BUY" if side > 0 else "SELL", "type": "MARKET", "quantity": str(floor_to(qty, self.f[sym]["step"])),
             "newClientOrderId": cid, "newOrderRespType": "RESULT"}
        if reduce:
            p["reduceOnly"] = "true"
        try:
            r = self._send("POST", "v1/order", **p)
        except requests.RequestException:
            time.sleep(2)
            r = self._get("v1/order", symbol=sym, origClientOrderId=cid)
        for _ in range(5):
            if r.get("status") == "FILLED":
                break
            time.sleep(1)
            r = self._get("v1/order", symbol=sym, origClientOrderId=cid)
        done = float(r["executedQty"])
        if not done:
            raise ApiError("order", f"{sym} tidak terisi ({r.get('status')})")
        return float(r["avgPrice"]), done

    # --- persiapan & sinkronisasi ---
    def setup(self, symbols, lev):
        self.offset = int(self.http.request("GET", f"{TESTNET}/fapi/v1/time", timeout=10).json()["serverTime"] - time.time() * 1000)
        bal = next((float(b["availableBalance"]) for b in self._get("v3/balance") if b["asset"] == "USDT"), 0.0)
        for path, ok, p in [("v1/positionSide/dual", -4059, {"dualSidePosition": "false"})] + \
                           [("v1/marginType", -4046, {"symbol": s, "marginType": "ISOLATED"}) for s in symbols] + \
                           [("v1/leverage", None, {"symbol": s, "leverage": int(lev)}) for s in symbols]:
            try:
                self._send("POST", path, **p)
            except ApiError as e:
                if e.code != ok:  # kode "ok" berarti setelan sudah sesuai
                    self.log(f"PERINGATAN setelan {p}: {e}")
        self.refresh()
        return bal

    def refresh(self):
        self.amt = {}
        for p in self._get("v3/positionRisk"):
            self.amt[p["symbol"]] = self.amt.get(p["symbol"], 0.0) + float(p["positionAmt"])

    # --- aksi ---
    def open(self, sym, side, qty, ref):
        if self.amt.get(sym):
            raise ApiError("posisi", f"{sym} sudah punya posisi di testnet yang bukan milik bot")
        px, done = self._market(sym, side, qty, False)
        self.amt[sym] = side * done
        return px, done

    def close(self, sym, st, ref):
        try:
            px, done = self._market(sym, -st["pos"], st["qty"], True)
        except ApiError as e:
            if e.code != -2022:  # -2022: tidak ada posisi untuk dikurangi
                raise
            self.refresh()
            if self.amt.get(sym):
                raise
            px = self._stop_price(sym, st)
        self.amt[sym] = 0.0
        self._cancel_all(sym)
        return px

    def _cancel_all(self, sym):
        try:
            self._send("DELETE", "v1/algoOpenOrders", symbol=sym)
        except (ApiError, requests.RequestException) as e:
            self.log(f"PERINGATAN {sym}: gagal membatalkan sisa stop: {e}")

    def _place(self, sym, st):
        # MARK_PRICE dipakai karena harga transaksi testnet sering loncat akibat likuiditas tipis
        return self._send("POST", "v1/algoOrder", algoType="CONDITIONAL", symbol=sym, side="SELL" if st["pos"] > 0 else "BUY", type="STOP_MARKET",
                          quantity=str(floor_to(st["qty"], self.f[sym]["step"])), triggerPrice=str(floor_to(st["stop"], self.f[sym]["tick"])),
                          workingType="MARK_PRICE", reduceOnly="true", clientAlgoId=f"t4h-{sym}-{int(time.time() * 1000)}")["algoId"]

    def set_stop(self, sym, st):
        """Pasang stop baru dulu, baru batalkan yang lama, agar posisi tidak pernah tanpa stop.
        Return harga keluar bila posisi terpaksa ditutup."""
        self.save()
        old = st["stop_id"]
        try:
            new = self._place(sym, st)
        except (ApiError, requests.RequestException) as e:
            self.log(f"PERINGATAN {sym}: stop ditolak ({e})")
            if getattr(e, "code", None) == -2021 or not old:  # harga sudah melewati stop, atau posisi tanpa pelindung
                return self.close(sym, st, None)
            try:                                              # stop ganda ditolak: ganti yang lama
                self._send("DELETE", "v1/algoOrder", algoId=old)
                st["stop_id"] = None
                new = self._place(sym, st)
            except (ApiError, requests.RequestException) as e2:
                self.log(f"PERINGATAN {sym}: penggantian stop gagal ({e2}), posisi ditutup")
                return self.close(sym, st, None)
            old = None
        st["stop_id"] = new
        self.save()
        if old:
            try:
                self._send("DELETE", "v1/algoOrder", algoId=old)
            except (ApiError, requests.RequestException) as e:
                self.log(f"PERINGATAN {sym}: stop lama belum terhapus: {e}")
        return None

    def _stop_price(self, sym, st):
        side = "SELL" if st["pos"] > 0 else "BUY"
        tr = [x for x in self._get("v1/userTrades", symbol=sym, limit=100) if x["side"] == side and x["time"] >= st["t_in"]]
        if not tr:
            return st["stop"]
        last = [x for x in tr if x["orderId"] == tr[-1]["orderId"]]
        return sum(float(x["price"]) * float(x["qty"]) for x in last) / sum(float(x["qty"]) for x in last)

    def stop_hit(self, sym, st, c):
        a = self.amt.get(sym, 0.0)
        if a == 0:
            px = self._stop_price(sym, st)
            self._cancel_all(sym)
            return px
        if abs(a - st["pos"] * st["qty"]) > float(self.f[sym]["step"]) / 2:
            raise ApiError("posisi", f"{sym}: posisi testnet {a} beda dari catatan bot {st['pos'] * st['qty']}; bot tidak menyentuhnya")
        if not st["stop_id"]:
            return self.set_stop(sym, st)
        return None
